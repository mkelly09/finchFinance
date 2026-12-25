from functools import cached_property

from .offsite_backup import status


def offsite_backup(request):
    """Off-server backup status, for the warning banner in base.html (FF-09)."""
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated):
        return {}
    return {"offsite_backup": status()}


def nav(request):
    """The menu (FF-47): which tab is current, and the short lines under each More item."""
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated):
        return {}
    return {"nav": Nav(request)}


class Nav:
    """Worked out only when the page shows it (the More list reads the database)."""
    def __init__(self, request):
        self.request = request
        match = getattr(request, "resolver_match", None)
        self.url_name = match.url_name if match else ""

    @property
    def current(self):
        """'home', 'activity', 'buckets' or 'more'."""
        path = self.request.path
        if self.url_name == "category_progress":
            return "home"
        if self.url_name == "dashboard":
            return "activity"
        if "withholding" in path:
            return "buckets"
        return "more" if self.url_name else ""

    @cached_property
    def more(self):
        """(title, small line, url) for each More item, Log out excepted (a form)."""
        from datetime import date

        from django.urls import reverse

        from . import months
        from .models import BankAccount, MonthEndClose, NetWorthSnapshot
        from .templatetags.finance_filters import format_money

        latest = NetWorthSnapshot.objects.select_related("month_close").order_by("-month_close__month").first()
        worth = (f"{format_money(latest.total_net_worth, cents=False)} at the end of "
                 f"{latest.month_close.month:%B}" if latest else "Assets less what's owed")
        accounts = BankAccount.objects.filter(is_active=True, labels_only=False).count()
        last_month = months.shift(date.today().replace(day=1), -1)
        closed = MonthEndClose.objects.filter(month=last_month, is_locked=True).exists()
        close_url = reverse("month_end_wizard")
        if not closed:
            close_url += f"?step=check&month={last_month:%Y-%m}"
        return [
            ("Net worth", worth, reverse("net_worth_tracker")),
            ("Properties", "Rental, Home, tax summary", reverse("rental_properties")),
            ("Accounts", f"{accounts} account{'s' if accounts != 1 else ''}", reverse("bank_accounts")),
            ("Import", "Screenshot or CSV", reverse("import_transactions")),
            ("Close the month", f"{last_month:%B} is {'closed' if closed else 'not closed yet'}", close_url),
            ("Settings", "Categories, limits, profile", reverse("category_list")),
        ]
