"""
One way to write money and dates (FF-52). Use these in every template instead of floatformat + intcomma or a date format:

    {{ x|money }}        -$1,742.36 with a real minus sign before the $: lists and single transactions
    {{ x|money:"+" }}    +$2,500.00: money in, in a list (give it the green class in the template)
    {{ x|money0 }}       -$40,909, no cents: totals, cards and charts
    {{ d|day }}          Dec 16, or Nov 30, 2025 outside this year
    {{ d|month }}        December 2026

No value (None or "") shows blank; 0 stays $0.00 / $0. Leave form inputs, CSV and tax pack exports, data- attributes and
anything JavaScript reads as they are (2026-12-16, plain numbers). Views that send amounts or dates to JavaScript after an
edit use format_money / format_day so the page looks the same before and after.
"""
import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template
from django.utils import timezone

register = template.Library()

MINUS = "\u2212"  # the real minus sign, not a hyphen
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December")  # not strftime: the server's locale mustn't change the words


def _decimal(value):
    if value is None or value == "":
        return None
    if isinstance(value, float):
        value = repr(value)
    try:
        return Decimal(str(value).strip().replace(",", "").replace(MINUS, "-"))
    except (InvalidOperation, TypeError, ValueError):
        return None


def format_money(value, cents=True, plus=False):
    """The text the money filters show; for views that hand amounts to JavaScript."""
    amount = _decimal(value)
    if amount is None:
        return "" if value is None or value == "" else str(value)
    amount = amount.quantize(Decimal("0.01") if cents else Decimal("1"), rounding=ROUND_HALF_UP)
    text = "${:,.{}f}".format(abs(amount), 2 if cents else 0)
    if amount < 0:
        return MINUS + text
    if plus and amount > 0:
        return "+" + text
    return text


def _local_date(value):
    if isinstance(value, datetime.datetime):
        if timezone.is_aware(value):
            value = timezone.localtime(value)
        return value.date()
    if isinstance(value, datetime.date):
        return value
    return None


def format_day(value, today=None):
    """Dec 16 this year, Nov 30, 2025 any other year; for views that hand dates to JavaScript."""
    day = _local_date(value)
    if day is None:
        return "" if value is None or value == "" else str(value)
    today = today or timezone.localdate()
    text = f"{MONTHS[day.month - 1][:3]} {day.day}"
    return text if day.year == today.year else f"{text}, {day.year}"


@register.filter
def money(value, sign=""):
    """-$1,742.36 (real minus before the $); money:"+" adds a plus to amounts above zero. Blank for no value."""
    return format_money(value, cents=True, plus=(sign == "+"))


@register.filter
def money0(value, sign=""):
    """-$40,909: no cents, for totals, cards and charts. money0:"+" adds a plus to amounts above zero."""
    return format_money(value, cents=False, plus=(sign == "+"))


@register.filter
def day(value):
    return format_day(value)


@register.filter
def month(value):
    """December 2026."""
    day_value = _local_date(value)
    if day_value is None:
        return "" if value is None or value == "" else str(value)
    return f"{MONTHS[day_value.month - 1]} {day_value.year}"


@register.filter(name="abs")
def abs_filter(value):
    """Absolute value filter (so you can use `|abs` in templates)."""
    amount = _decimal(value)
    return value if amount is None else abs(amount)


@register.filter
def negate(value):
    """Multiply by -1, e.g. {{ refund|negate|money }} for money that goes out."""
    amount = _decimal(value)
    return value if amount is None else -amount
