"""Read a screenshot of a bank or credit-card ledger with the Claude API (FF-38).

The screenshot goes to Anthropic and comes back as a list of rows (date, description,
money out, money in, balance, pending). Nothing is saved on the server. The rows then go
through the same review step as a CSV import.
"""
import base64
import io
import json
import logging
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

MAX_LONG_EDGE = 2400            # px; bigger screenshots are shrunk before sending
MAX_IMAGE_BYTES = 4 * 1024 * 1024  # the API takes up to 5 MB per image
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_SCREENSHOTS = 10            # per import


class ScreenshotReadError(Exception):
    """Something went wrong; the message is safe to show on the page."""


def is_enabled():
    return bool(getattr(settings, "ANTHROPIC_API_KEY", ""))


# ---------------------------------------------------------------------------
# Image preparation
# ---------------------------------------------------------------------------

def prepare_image(raw_bytes):
    """Check the upload is an image, shrink it if large. Returns (bytes, media_type)."""
    from PIL import Image, UnidentifiedImageError

    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ScreenshotReadError("That image is too large (over 20 MB). Take a smaller screenshot.")
    try:
        img = Image.open(io.BytesIO(raw_bytes))
        img.load()
    except (UnidentifiedImageError, OSError):
        raise ScreenshotReadError("Couldn't read that file as an image. Use a PNG or JPG screenshot.")

    if img.mode not in ("RGB", "L"):
        background = Image.new("RGB", img.size, "white")
        rgba = img.convert("RGBA")
        background.paste(rgba, mask=rgba.split()[-1])
        img = background
    if max(img.size) > MAX_LONG_EDGE:
        img.thumbnail((MAX_LONG_EDGE, MAX_LONG_EDGE))

    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    if out.tell() <= MAX_IMAGE_BYTES:
        return out.getvalue(), "image/png"
    out = io.BytesIO()
    img.convert("RGB").save(out, format="JPEG", quality=85)
    if out.tell() <= MAX_IMAGE_BYTES:
        return out.getvalue(), "image/jpeg"
    raise ScreenshotReadError("That image is too large to send. Take a smaller screenshot.")


# ---------------------------------------------------------------------------
# The API call
# ---------------------------------------------------------------------------

ROW_SCHEMA = {
    "type": "object",
    "properties": {
        "date": {"type": "string", "description": "YYYY-MM-DD"},
        "description": {"type": "string"},
        "money_out": {"type": "string", "description": "Digits and a decimal point only, or empty"},
        "money_in": {"type": "string", "description": "Digits and a decimal point only, or empty"},
        "balance": {"type": "string", "description": "Digits, decimal point and minus sign only, or empty"},
        "pending": {"type": "boolean"},
    },
    "required": ["date", "description", "money_out", "money_in", "balance", "pending"],
    "additionalProperties": False,
}

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "is_ledger": {"type": "boolean"},
        "transactions": {"type": "array", "items": ROW_SCHEMA},
    },
    "required": ["is_ledger", "transactions"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You read screenshots of online banking pages and copy the transaction rows out exactly.

Copy every transaction row in the order shown, top to bottom, including rows under a "Pending" heading.
- date: YYYY-MM-DD. If a row shows no year, use the latest year that puts the date on or before today.
- description: the transaction description exactly as shown.
- money_out: the amount in the Debit / Withdrawals column (charges, purchases, money leaving). Digits and a decimal point only: no $, no commas. Empty string if that column is blank.
- money_in: the amount in the Credit / Deposits column (payments to a card, refunds, money arriving). Same format. Empty string if blank.
- If the page has a single Amount column, use its sign and the heading to decide money_out or money_in.
- balance: the Balance column for that row, same format (a leading minus is allowed). Empty string if not shown.
- pending: true for rows in a Pending section, otherwise false.

Leave out column headings, Total or summary lines, and any row cut off at the top or bottom edge of the image so that its date, description or amount is not fully visible.
Read the digits carefully; amounts must match the image exactly.
Set is_ledger to false and return no rows if the image is not a list of bank or card transactions."""


def _call_api(image_bytes, media_type):
    import anthropic

    # Keep the whole request well inside the web server's timeout (see the FF-38 deploy notes).
    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY, timeout=45.0, max_retries=1)
    today = timezone.localdate()
    try:
        response = client.messages.create(
            model=settings.SCREENSHOT_IMPORT_MODEL,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
            },
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": base64.standard_b64encode(image_bytes).decode("ascii"),
                        },
                    },
                    {"type": "text", "text": f"Today is {today:%Y-%m-%d}. Copy out the transactions."},
                ],
            }],
        )
    except anthropic.AuthenticationError:
        raise ScreenshotReadError("The server's Anthropic API key was refused. Check ANTHROPIC_API_KEY in .env.")
    except anthropic.PermissionDeniedError:
        raise ScreenshotReadError("The server's Anthropic API key isn't allowed to do this. Check it in the Anthropic Console.")
    except anthropic.RateLimitError:
        raise ScreenshotReadError("The AI service is busy or the monthly spend limit was reached. Try again in a minute.")
    except anthropic.BadRequestError as e:
        logger.warning("Screenshot import: API rejected the request: %s", e)
        if "credit" in str(e).lower():
            raise ScreenshotReadError("Out of API credit. Add credit in the Anthropic Console, then try again.")
        raise ScreenshotReadError("The AI service couldn't use that image. Try a different screenshot.")
    except anthropic.APIStatusError as e:
        logger.warning("Screenshot import: API error %s: %s", e.status_code, e)
        raise ScreenshotReadError("The AI service is busy, try again in a minute.")
    except anthropic.APIConnectionError:
        raise ScreenshotReadError("Couldn't reach the AI service. Check the internet connection and try again.")

    usage = getattr(response, "usage", None)
    if usage is not None:
        logger.info("Screenshot import: %s input / %s output tokens",
                    getattr(usage, "input_tokens", "?"), getattr(usage, "output_tokens", "?"))

    if response.stop_reason == "refusal":
        raise ScreenshotReadError("The AI service declined to read that image. Try a different screenshot.")
    if response.stop_reason == "max_tokens":
        raise ScreenshotReadError("That screenshot has too many rows to read in one go. Import it in two parts.")

    text = next((b.text for b in response.content if b.type == "text"), "")
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        raise ScreenshotReadError("The AI service sent back something unexpected. Try again.")


# ---------------------------------------------------------------------------
# Checking the answer
# ---------------------------------------------------------------------------

def _money(value):
    """'1,234.50' / '$1,234.50' -> Decimal('1234.50'); empty or unreadable -> None."""
    if value is None:
        return None
    s = str(value).replace("$", "").replace(",", "").replace(" ", "").strip()
    if not s:
        return None
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    return d.quantize(Decimal("0.01"))


def clean_rows(data, today=None):
    """Validate the API's answer. Returns (rows, notes) where notes are warnings to show."""
    today = today or timezone.localdate()
    if not isinstance(data, dict):
        raise ScreenshotReadError("The AI service sent back something unexpected. Try again.")
    raw_rows = data.get("transactions") or []
    if not data.get("is_ledger", True) and not raw_rows:
        raise ScreenshotReadError("That doesn't look like a list of bank or card transactions.")

    rows, unreadable, future = [], 0, 0
    for r in raw_rows:
        if not isinstance(r, dict):
            unreadable += 1
            continue
        try:
            d = datetime.strptime(str(r.get("date", "")).strip(), "%Y-%m-%d").date()
        except ValueError:
            unreadable += 1
            continue
        out_amt, in_amt = _money(r.get("money_out")), _money(r.get("money_in"))
        # A single signed amount column can come back negative; treat the sign as direction.
        if out_amt is not None and out_amt < 0:
            out_amt, in_amt = None, -out_amt
        if in_amt is not None and in_amt < 0:
            out_amt, in_amt = -in_amt, None
        if not out_amt and not in_amt:
            unreadable += 1
            continue
        if d > today:
            future += 1
            continue
        rows.append({
            "date": d,
            "description": (str(r.get("description") or "")).strip()[:255],
            "money_out": out_amt if out_amt else None,
            "money_in": in_amt if (in_amt and not out_amt) else None,
            "balance": _money(r.get("balance")),
            "pending": bool(r.get("pending")),
            "check_amount": False,
        })

    notes = []
    if unreadable:
        notes.append(f"{unreadable} row(s) couldn't be read properly and were left out. Check them against the screenshot.")
    if future:
        notes.append(f"{future} row(s) dated in the future were left out.")
    flagged = flag_balance_mismatches(rows)
    if flagged:
        notes.append(f"{flagged} row(s) are marked \"check this amount\": the running balance doesn't add up next to them.")
    return rows, notes


def flag_balance_mismatches(rows):
    """Use the running balance to catch misread amounts.

    On posted rows that show a balance, each balance should differ from the one before it
    (in date order) by that row's amount. Banks list newest first or oldest first, and a
    credit card's balance goes up with a charge while a bank account's goes down, so all
    four combinations are tried and the one that fits best is used. Rows that don't fit
    are flagged. Returns the number flagged.
    """
    posted = [r for r in rows if not r["pending"] and r["balance"] is not None]
    if len(posted) < 3:
        return 0

    def net(r):
        return (r["money_in"] or Decimal("0")) - (r["money_out"] or Decimal("0"))

    best = None
    for ordered in (posted, list(reversed(posted))):
        for sign in (1, -1):
            fails = [cur for prev, cur in zip(ordered, ordered[1:])
                     if cur["balance"] - prev["balance"] != sign * net(cur)]
            if best is None or len(fails) < len(best):
                best = fails
    pairs = len(posted) - 1
    if len(best) * 2 > pairs:
        return 0  # no convention fits most rows; don't guess
    for r in best:
        r["check_amount"] = True
    return len(best)


def read_screenshot(raw_bytes):
    """Image bytes in, (rows, notes) out. Raises ScreenshotReadError with a plain message."""
    if not is_enabled():
        raise ScreenshotReadError("Screenshot import isn't set up: there's no ANTHROPIC_API_KEY on the server.")
    image_bytes, media_type = prepare_image(raw_bytes)
    data = _call_api(image_bytes, media_type)
    return clean_rows(data)


def read_screenshots(images):
    """Read several screenshots at once, so the wait is about as long as for one.

    Returns one result per image, in order: (rows, notes), or the ScreenshotReadError for
    an image that couldn't be read (the others still count).
    """
    from concurrent.futures import ThreadPoolExecutor

    def one(raw_bytes):
        try:
            return read_screenshot(raw_bytes)
        except ScreenshotReadError as e:
            return e
        except Exception:  # an unexpected failure on one image shouldn't lose the others
            logger.exception("Screenshot import: unexpected error")
            return ScreenshotReadError("Something went wrong reading this screenshot. Try it again.")

    if len(images) <= 1:
        return [one(raw) for raw in images]
    with ThreadPoolExecutor(max_workers=len(images)) as pool:
        return list(pool.map(one, images))
