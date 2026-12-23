"""
The month a page shows (FF-51), in one place.

    month = months.selected(request)        # date: the first of the month

`?month=2026-11` in a link wins and is remembered in the session, so the next page opens on the same month. With no
`?month=` the page uses the remembered month, or the current one. A bad month (2026-13, "abc") falls back to the current
month and isn't remembered. A new login starts on the current month.
"""
import re
from calendar import monthrange
from datetime import date

from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver

SESSION_KEY = "selected_month"
_PATTERN = re.compile(r"^(\d{4})-(\d{1,2})$")


def this_month():
    from django.utils import timezone
    return timezone.localdate().replace(day=1)


def parse(text):
    """'2026-11' -> date(2026, 11, 1); None for anything else."""
    match = _PATTERN.match((text or "").strip())
    if not match:
        return None
    year, month = int(match.group(1)), int(match.group(2))
    if not (1 <= month <= 12 and 1900 <= year <= 2999):
        return None
    return date(year, month, 1)


def selected(request, remember=True):
    """The month this page shows. remember=False reads it without changing what other pages open on."""
    given = request.POST.get("month") if request.method == "POST" and "month" in request.POST else None
    if given is None:
        given = request.GET.get("month")
    if given is not None and given.strip():
        month = parse(given)
        if month is None:
            return this_month()
        if remember and hasattr(request, "session"):
            request.session[SESSION_KEY] = month.strftime("%Y-%m")
        return month
    if hasattr(request, "session"):
        month = parse(request.session.get(SESSION_KEY))
        if month:
            return month
    return this_month()


def last_day(month):
    return date(month.year, month.month, monthrange(month.year, month.month)[1])


def shift(month, by):
    """The first of the month `by` months away (by can be negative)."""
    index = month.year * 12 + month.month - 1 + by
    return date(index // 12, index % 12 + 1, 1)


@receiver(user_logged_in)
def start_on_this_month(sender, request, **kwargs):
    if request is not None and hasattr(request, "session"):
        request.session.pop(SESSION_KEY, None)
