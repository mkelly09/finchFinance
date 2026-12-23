"""
Figures check (FF-64): write the main figures for every month to a text file, so the files from before and after a
change can be compared. A UI change must not move any of them unless its roadmap item says so.

    python manage.py figures_check                      # writes figures/figures-<date>-<time>.txt
    python manage.py figures_check --out figures/before.txt
    python manage.py figures_check --compare figures/before.txt figures/after.txt

It records what the pages hand to their templates: Home, Activity and Buckets for every month with transactions, each
account's page, net worth, each property's rental tax summary for every year, plus the month's totals
(home/month_totals.py), saved month-end closes with their snapshots, and account and bucket balances.

Read-only: everything runs inside a transaction that is always rolled back. The files hold real figures; `figures/` is
in .gitignore.
"""
import datetime
import difflib
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.messages.storage.cookie import CookieStorage
from django.contrib.sessions.backends.db import SessionStore
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.http import HttpResponse
from django.test import RequestFactory

from home import buckets as bucket_money
from home import month_totals
from home import views
from home.models import (
    BankAccount, Expense, Income, MonthEndClose, RentalProperty, Transfer, WithholdingCategory,
)

ROW_LABELS = ("name", "label", "month_display", "month", "display", "category", "account", "date")


def number(value):
    """The value as text if it's a figure, else None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:.4f}"
    return None


def row_label(row, index):
    for key in ROW_LABELS:
        if row.get(key) not in (None, ""):
            return str(row[key])
    return f"#{index}"


def figures_from(context, prefix):
    """Every figure in a page's context: top-level numbers, and the numbers in lists of rows (dicts)."""
    lines = []
    for key in sorted(context):
        value = context[key]
        text = number(value)
        if text is not None:
            lines.append(f"{prefix} | {key} | {text}")
        elif isinstance(value, dict):
            for sub in sorted(value, key=str):
                text = number(value[sub])
                if text is not None:
                    lines.append(f"{prefix} | {key}.{sub} | {text}")
        elif isinstance(value, (list, tuple)) and value and all(isinstance(v, dict) for v in value):
            for index, row in enumerate(value):
                label = row_label(row, index)
                for field in sorted(row):
                    text = number(row[field])
                    if text is not None:
                        lines.append(f"{prefix} | {key}[{label}].{field} | {text}")
    return lines


class Command(BaseCommand):
    help = "Write the main figures for every month to a file (read-only), or compare two such files."

    def add_arguments(self, parser):
        parser.add_argument("--out", help="File to write (default: figures/figures-<date>-<time>.txt).")
        parser.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"),
                            help="Compare two files written earlier instead.")

    def handle(self, *args, out=None, compare=None, **options):
        if compare:
            return self.compare(*compare)
        with transaction.atomic():
            lines = self.collect()
            transaction.set_rollback(True)  # read-only, whatever a page might do
        path = Path(out) if out else Path("figures") / f"figures-{datetime.datetime.now():%Y%m%d-%H%M%S}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.stdout.write(f"Wrote {len(lines)} figures to {path}")

    def compare(self, before, after):
        try:
            old = Path(before).read_text(encoding="utf-8").splitlines()
            new = Path(after).read_text(encoding="utf-8").splitlines()
        except OSError as error:
            raise CommandError(str(error))
        diff = list(difflib.unified_diff(old, new, before, after, n=0, lineterm=""))
        if not diff:
            self.stdout.write(self.style.SUCCESS(f"Same: all {len(old)} figures match."))
            return
        changed = [line for line in diff if line[:1] in "+-" and not line.startswith(("+++", "---"))]
        self.stdout.write("\n".join(changed))
        self.stdout.write(self.style.WARNING(f"\n{len(changed)} lines differ."))

    # ----- collecting -----

    def collect(self):
        self.user = get_user_model().objects.filter(is_superuser=True).first() or get_user_model().objects.first()
        if self.user is None:
            raise CommandError("There is no user to look at the pages as.")
        self.factory = RequestFactory()
        months = self.months()
        lines = [f"# figures check: {len(months)} months, run on {datetime.date.today():%Y-%m-%d}"]

        for month in months:
            key = f"{month:%Y-%m}"
            lines += self.page(f"home {key}", views.category_progress, month=key)
            lines += self.page(f"activity {key}", views.dashboard, month=key)
            lines += self.buckets_page(key)
            totals = month_totals.for_month(month)
            for field in ("income", "business_reimbursement", "jenna", "money_in", "spent", "business_expense",
                          "paid_from_buckets", "transfers", "net_savings", "transaction_count"):
                lines.append(f"month totals {key} | {field} | {number(getattr(totals, field))}")

        lines += self.closes()
        lines += self.accounts()
        lines += self.page("net worth", views.net_worth_tracker)
        for prop in RentalProperty.objects.order_by("id"):
            for year in sorted({m.year for m in months}):
                lines += self.page(f"rental tax {prop.name} {year}", views.rental_tax_summary,
                                   property_id=prop.id, year=year)
        return lines

    def months(self):
        dates = [model.objects.order_by(order).values_list("date", flat=True).first()
                 for model in (Income, Expense, Transfer) for order in ("date", "-date")]
        dates = [d for d in dates if d]
        if not dates:
            return []
        first, last = min(dates), max(dates)
        months, month = [], datetime.date(first.year, first.month, 1)
        while month <= last:
            months.append(month)
            month = datetime.date(month.year + month.month // 12, month.month % 12 + 1, 1)
        return months

    def request(self, **params):
        query = {k: v for k, v in params.items() if k in ("month", "year")}
        request = self.factory.get("/", query)
        request.user = self.user
        request.session = SessionStore()
        request._messages = CookieStorage(request)
        return request

    def render_context(self, view, **params):
        """Call a view and return the context it hands to its template (the page itself isn't drawn)."""
        captured = {}

        def fake_render(request, template, context=None, *args, **kwargs):
            captured.update(context or {})
            return HttpResponse()

        url_args = {k: v for k, v in params.items() if k not in ("month", "year")}
        with mock.patch("home.views.render", fake_render):
            view(self.request(**params), **url_args)
        return captured

    def page(self, prefix, view, **params):
        try:
            return figures_from(self.render_context(view, **params), prefix)
        except Exception as error:  # record it; the next run will show whether it went away
            return [f"{prefix} | ERROR | {type(error).__name__}: {error}"]

    def buckets_page(self, key):
        prefix = f"buckets {key}"
        try:
            context = self.render_context(views.withholding_overview, month=key)
        except Exception as error:
            return [f"{prefix} | ERROR | {type(error).__name__}: {error}"]
        lines = []
        # FF-44: the page shows rows (home/bucket_funding.py); the lines keep their old names so files compare.
        rows = sorted(context.get("with_goal", []) + context.get("without_goal", []),
                      key=lambda r: (r.bucket.account.name, r.bucket.name))
        accounts = {}
        for r in rows:
            accounts.setdefault(r.bucket.account.name, []).append(r)
        for name, account_rows in accounts.items():
            totals = {"total_bucket_balance": sum(r.balance for r in account_rows),
                      "total_month_contrib": sum(r.deposited for r in account_rows),
                      "total_month_payout": sum(r.paid_out for r in account_rows)}
            for field, value in totals.items():
                lines.append(f"{prefix} | {name}.{field} | {number(value)}")
            for r in account_rows:
                values = {"derived_balance": r.balance, "month_contrib": r.deposited, "month_payout": r.paid_out,
                          "month_net": r.deposited - r.paid_out,
                          "remaining_to_target": (r.goal - r.balance) if r.has_goal else None}
                for field, value in values.items():
                    lines.append(f"{prefix} | {name}/{r.bucket.name}.{field} | {number(value)}")
        lines.append(f"{prefix} | still to fund | {number(context.get('to_fund_total'))}")
        for r in context.get("to_fund", []):
            lines.append(f"{prefix} | still to fund/{r.bucket.name} | {number(r.to_fund)}")
        return lines

    def closes(self):
        lines = []
        for close in MonthEndClose.objects.order_by("month"):
            prefix = f"close {close.month:%Y-%m}"
            for field in close._meta.concrete_fields:
                text = number(getattr(close, field.attname))
                if text is not None and field.name != "id":
                    lines.append(f"{prefix} | {field.name} | {text}")
            for snap in close.account_snapshots.select_related("bank_account").order_by("bank_account__name"):
                lines.append(f"{prefix} | account {snap.bank_account.name} | {number(snap.balance)}")
            for snap in close.net_worth_snapshot.all():
                for field in snap._meta.concrete_fields:
                    text = number(getattr(snap, field.attname))
                    if text is not None and not field.name.endswith("id"):
                        lines.append(f"{prefix} | net worth.{field.name} | {text}")
            for related, name_field, fields in (
                    ("expense_snapshots", "category", ("monthly_limit", "actual_spent")),
                    ("withholding_snapshots", "withholding_category", ("monthly_target", "actual_contributed")),
                    ("income_snapshots", "income_category", ("monthly_target", "actual_received"))):
                for snap in getattr(close, related).select_related(name_field).order_by(f"{name_field}__name"):
                    for field in fields:
                        lines.append(f"{prefix} | {related} {getattr(snap, name_field).name}.{field} | "
                                     f"{number(getattr(snap, field))}")
        return lines

    def accounts(self):
        lines = []
        for account in BankAccount.objects.order_by("name"):
            lines.append(f"account {account.name} | current_balance | {number(account.current_balance)}")
            if account.is_withholding_account:
                lines.append(f"account {account.name} | in buckets | {number(account.withholding_total)}")
                lines.append(f"account {account.name} | unallocated | {number(account.unallocated_balance)}")
            lines += self.page(f"account page {account.name}", views.bank_account_detail, account_id=account.id)
        balances = bucket_money.balances()
        for bucket in WithholdingCategory.objects.select_related("account").order_by("name"):
            lines.append(f"bucket {bucket.name} | balance | {number(balances.get(bucket.id, Decimal('0')))}")
        return lines
