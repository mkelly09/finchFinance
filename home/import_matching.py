"""Mark import rows that are already in the books (FF-38).

A row counts as already entered when the same account has an entry for the same amount,
in the same direction, dated within MATCH_DAYS days. Pending card transactions often post
a day or two later under a different name ("AMZN Mktp CA" becomes "Amazon.ca*5483P3ET1"),
so the description only decides between several candidates; it isn't required to match.

Each existing entry can match only one row, so three identical $1,000 rows against one
existing entry give one "already entered" and two "new". Exact dates are matched first,
then 1 day apart, and so on.
"""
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


def mark_already_entered(rows, bank_account):
    """Set already_entered / already_entered_as / skip on rows that match existing entries.

    Each row needs: date, amount, vendor_name and direction ("out" or "in").
    Returns the number of rows marked.
    """
    if not bank_account or not rows:
        return 0
    dated = [r for r in rows if r.get("date") and r.get("amount") is not None and r.get("direction")]
    if not dated:
        return 0
    start = min(r["date"] for r in dated) - timedelta(days=MATCH_DAYS)
    end = max(r["date"] for r in dated) + timedelta(days=MATCH_DAYS)
    candidates = _existing_entries(bank_account, start, end)
    used = set()
    marked = 0

    for gap in range(MATCH_DAYS + 1):
        for row in dated:
            if row.get("already_entered"):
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
                row["already_entered"] = True
                row["already_entered_as"] = f"{label} on {d:%b} {d.day}"
                row["skip"] = True
                marked += 1
    return marked
