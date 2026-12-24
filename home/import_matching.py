"""Mark import rows that are already in the books (FF-38).

A row counts as already entered when the same account has an entry for the same amount,
in the same direction, dated within MATCH_DAYS days. Pending card transactions often post
a day or two later under a different name ("AMZN Mktp CA" becomes "Amazon.ca*5483P3ET1"),
so the description only decides between several candidates; it isn't required to match.

Each existing entry can match only one row, so three identical $1,000 rows against one
existing entry give one "already entered" and two "new". Exact dates are matched first,
then 1 day apart, and so on.

The save step runs the same rule again (FF-19, `entered_since_review`), so a row is never
saved twice by a double-click, but a row you brought back with "Import anyway" is kept.
"""
from collections import defaultdict
import re
from datetime import timedelta
from difflib import SequenceMatcher

from .models import Expense, Income, Transfer

MATCH_DAYS = 3


def _norm(text):
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def _similarity(a, b):
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _existing_entries(bank_account, start, end):
    """Existing entries on this account as (direction, date, amount, description, label)."""
    out = []
    for e in Expense.objects.filter(bank_account=bank_account, date__range=(start, end)):
        if e.amount is None:
            continue
        direction = "out" if e.amount >= 0 else "in"
        out.append((direction, e.date, abs(e.amount), e.vendor_name, f"expense \"{e.vendor_name}\""))
    for i in Income.objects.filter(bank_account=bank_account, date__range=(start, end)):
        out.append(("in", i.date, i.amount, i.notes or i.category, f"income \"{i.category}\""))
    transfers = Transfer.objects.filter(date__range=(start, end), parent_transfer__isnull=True)
    for t in transfers.filter(from_account=bank_account):
        out.append(("out", t.date, t.amount, t.description, f"transfer \"{t.description or 'transfer'}\""))
    for t in transfers.filter(to_account=bank_account):
        out.append(("in", t.date, t.amount, t.description, f"transfer \"{t.description or 'transfer'}\""))
    return out


def _candidates_for(bank_account, rows):
    start = min(r["date"] for r in rows) - timedelta(days=MATCH_DAYS)
    end = max(r["date"] for r in rows) + timedelta(days=MATCH_DAYS)
    return _existing_entries(bank_account, start, end)


def _match(rows, candidates, used):
    """Pair rows with unused candidates, closest date first. Returns {id(row): label}."""
    found = {}
    for gap in range(MATCH_DAYS + 1):
        for row in rows:
            if id(row) in found:
                continue
            best, best_score = None, -1.0
            for idx, (direction, d, amount, desc, label) in enumerate(candidates):
                if idx in used or direction != row["direction"] or amount != row["amount"]:
                    continue
                if abs((d - row["date"]).days) != gap:
                    continue
                score = _similarity(desc, row.get("vendor_name"))
                if score > best_score:
                    best, best_score = idx, score
            if best is not None:
                used.add(best)
                _, d, _, _, label = candidates[best]
                found[id(row)] = f"{label} on {d:%b} {d.day}"
    return found


def _usable(rows):
    return [r for r in rows if r.get("date") and r.get("amount") is not None and r.get("direction")]


def mark_already_entered(rows, bank_account):
    """Set already_entered / already_entered_as / skip on rows that match existing entries.

    Each row needs: date, amount, vendor_name and direction ("out" or "in").
    Returns the number of rows marked.
    """
    if not bank_account or not rows:
        return 0
    dated = [r for r in _usable(rows) if not r.get("already_entered")]
    if not dated:
        return 0
    found = _match(dated, _candidates_for(bank_account, dated), set())
    for row in dated:
        if id(row) in found:
            row["already_entered"] = True
            row["already_entered_as"] = found[id(row)]
            row["skip"] = True
    return len(found)


def entered_since_review(rows):
    """The rows about to be saved that are already in the books, though the review didn't say so (FF-19).

    That happens when the same import is saved twice (a double-click, or a second tab). Each row needs:
    account, date, amount, vendor_name, direction, and already_entered (the review marked it). Rows the
    review marked claim their matches first, whether you skipped them or clicked "Import anyway", so a
    new row isn't blamed for an entry the review already paired with another row.
    Returns [(row, "matches ...")] for the unmarked rows that match.
    """
    by_account = defaultdict(list)
    for row in _usable(rows):
        if row.get("account"):
            by_account[row["account"]].append(row)
    out = []
    for account, account_rows in by_account.items():
        candidates, used = _candidates_for(account, account_rows), set()
        _match([r for r in account_rows if r.get("already_entered")], candidates, used)
        fresh = [r for r in account_rows if not r.get("already_entered")]
        found = _match(fresh, candidates, used)
        out.extend((r, found[id(r)]) for r in fresh if id(r) in found)
    return out


# ---------------------------------------------------------------------------
# Several screenshots in one import
# ---------------------------------------------------------------------------

def _overlap_key(row):
    """Rows that are the same line seen in two screenshots of one account.

    Posted rows carry the running balance, which tells real repeats apart (three $1,000
    transfers on one day each leave a different balance). Pending rows have no balance.
    """
    return (
        row["date"], _norm(row.get("description")), row.get("money_out"), row.get("money_in"),
        None if row.get("pending") else row.get("balance"), bool(row.get("pending")),
    )


def csv_overlap_key(row):
    """The same line in two CSV files of one account (FF-19). TD's files carry the running balance."""
    return (row["date"], _norm(row.get("description")), row.get("withdrawal"), row.get("deposit"), row.get("balance"))


def merge_overlapping(screens, key_of=_overlap_key):
    """Combine the rows of several screenshots (or CSV files) of the same account, dropping the overlap.

    A line that appears in two screenshots is kept once; a line that appears twice in one
    screenshot is kept twice. Returns (rows, number_dropped).
    """
    kept_counts = {}
    merged, dropped = [], 0
    for rows in screens:
        seen_here = {}
        for row in rows:
            key = key_of(row)
            seen_here[key] = seen_here.get(key, 0) + 1
            if seen_here[key] <= kept_counts.get(key, 0):
                dropped += 1
                continue
            merged.append(row)
        for key, count in seen_here.items():
            kept_counts[key] = max(kept_counts.get(key, 0), count)
    return merged, dropped


# Descriptions that look like money moving between your own accounts. Interac e-transfers
# go to other people, so they never count.
TRANSFER_WORDS = ("TFR-TO", "TFR-FR", "TFR TO", "TFR FR", "TRANSFER", "PAYMENT - THANK YOU",
                  "PAYMENT THANK YOU", "PAYMENT-THANK YOU", "WS INVESTMENTS", "WEALTHSIMPLE")
NOT_TRANSFER_WORDS = ("E-TFR", "E-TRANSFER", "INTERAC")


def looks_like_transfer(description):
    text = (description or "").upper()
    if any(word in text for word in NOT_TRANSFER_WORDS):
        return False
    return any(word in text for word in TRANSFER_WORDS)


def pair_transfers(rows, account_names):
    """Turn the two sides of a transfer between two screenshotted accounts into one transfer.

    The money-out row becomes a transfer to the other account; the money-in row is skipped.
    Both descriptions must look like a transfer, the amounts must match and the dates be
    within MATCH_DAYS days. Rows already entered are left alone. Returns the number of pairs.
    """
    def candidates(direction):
        return [r for r in rows if r.get("direction") == direction and not r.get("skip")
                and r.get("bank_account") and looks_like_transfer(r.get("vendor_name"))]

    outs, ins = candidates("out"), candidates("in")
    paired_in = set()
    pairs = 0
    for gap in range(MATCH_DAYS + 1):
        for out_row in outs:
            if out_row.get("paired_to"):
                continue
            for idx, in_row in enumerate(ins):
                if idx in paired_in or in_row["bank_account"] == out_row["bank_account"]:
                    continue
                if in_row["amount"] != out_row["amount"] or abs((in_row["date"] - out_row["date"]).days) != gap:
                    continue
                paired_in.add(idx)
                out_row.update({
                    "entry_type": "transfer",
                    "from_account": out_row["bank_account"],
                    "to_account": in_row["bank_account"],
                    "expense_category": None,
                    "income_source": None,
                    "expense_rental_unit": None,
                    "income_rental_unit": None,
                    "paired_to": account_names.get(in_row["bank_account"], "the other account"),
                })
                in_row.update({
                    "skip": True,
                    "paired_with": account_names.get(out_row["bank_account"], "the other account"),
                })
                pairs += 1
                break
    return pairs
