"""
The shared month picker (FF-51): {% load month_picker %}{% month_picker selected_month %}
(a date, or "2026-12" as the views put it in selected_month)

Arrows either side of "December 2026" go to the month before and after. A click on the name opens a year of months,
with a check on closed ones and a "This month" link. Every choice is a plain link to the same page with ?month=, so it
changes at once and the month is remembered (home/months.py). Other ?query values on the page, like range, are kept.

{% year_picker year year_options %} is the same look for a year (rental tax page).
"""
from datetime import date

from django import template

from home import months
from home.month_lock import locked_months
from home.templatetags.finance_filters import MONTHS

register = template.Library()


def _href(request, **values):
    """This page with these values set, keeping its other ?query values (a picked month replaces From/To dates)."""
    query = request.GET.copy()
    for key in ("start_date", "end_date"):
        query.pop(key, None)
    for key, value in values.items():
        query[key] = value
    return "?" + query.urlencode()


@register.inclusion_tag("parts/month_picker.html", takes_context=True)
def month_picker(context, month, label=None):
    request = context["request"]
    if isinstance(month, str):
        month = months.parse(month) or months.this_month()
    today = months.this_month()
    closed = locked_months()
    first_year = min([m.year for m in closed] + [month.year, today.year - 1])
    last_year = max(month.year, today.year) + 1
    years = []
    for year in range(first_year, last_year + 1):
        years.append({
            "year": year,
            "shown": year == month.year,
            "months": [{
                "name": MONTHS[number - 1][:3],
                "full": f"{MONTHS[number - 1]} {year}",
                "href": _href(request, month=f"{year}-{number:02d}"),
                "closed": date(year, number, 1) in closed,
                "selected": (year, number) == (month.year, month.month),
            } for number in range(1, 13)],
        })
    prev, nxt = months.shift(month, -1), months.shift(month, 1)
    return {
        "label": label or "Month",
        "name": f"{MONTHS[month.month - 1]} {month.year}",
        "prev_href": _href(request, month=prev.strftime("%Y-%m")),
        "prev_name": f"{MONTHS[prev.month - 1]} {prev.year}",
        "next_href": _href(request, month=nxt.strftime("%Y-%m")),
        "next_name": f"{MONTHS[nxt.month - 1]} {nxt.year}",
        "this_month_href": _href(request, month=today.strftime("%Y-%m")),
        "years": years,
        "picker_id": f"ui-month-{month:%Y%m}",
    }


@register.inclusion_tag("parts/year_picker.html", takes_context=True)
def year_picker(context, year, year_options):
    request = context["request"]
    options = sorted(set(year_options) | {year})
    index = options.index(year)
    return {
        "name": str(year),
        "prev_href": _href(request, year=options[index - 1]) if index > 0 else None,
        "next_href": _href(request, year=options[index + 1]) if index < len(options) - 1 else None,
        "years": [{"year": y, "href": _href(request, year=y), "selected": y == year} for y in options],
    }
