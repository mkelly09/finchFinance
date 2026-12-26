"""FF-65: every page uses the shared look (docs/ui/STYLE.md). Forecast goes with FF-18 and Unassigned Transactions
with its own item, so they are left out until then."""
import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase

TEMPLATES = Path(settings.BASE_DIR) / "home" / "templates"
NOT_YET = {"month_forecast_worksheet.html", "unassigned_transactions.html"}


def pages():
    for path in TEMPLATES.rglob("*.html"):
        if path.name not in NOT_YET:
            yield path, path.read_text(encoding="utf-8")


def visible(text):
    """The text a person can read: no comments, template tags or HTML tags."""
    text = re.sub(r"{%\s*comment\s*%}.*?{%\s*endcomment\s*%}|{#.*?#}|<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", text, flags=re.S)
    text = re.sub(r"{%.*?%}|{{.*?}}", "", text, flags=re.S)
    return re.sub(r"<[^>]+>", " ", text)


class LookTests(TestCase):
    def test_no_gradients_or_own_colours(self):
        for path, text in pages():
            self.assertNotIn("gradient", text, path.name)
            self.assertNotIn("<style", text, path.name)
            self.assertNotRegex(text, r'style="[^"]*(color|background)', path.name)

    def test_buckets_not_withholdings(self):
        for path, text in pages():
            self.assertNotIn("withholding", visible(text).lower(), path.name)

    def test_no_emoji_in_titles(self):
        for path, text in pages():
            for title in re.findall(r"<h[1-6][^>]*>(.*?)</h[1-6]>", text, flags=re.S):
                self.assertNotRegex(title, "[\U0001F300-\U0001FAFF\u2600-\u27BF]", path.name)

    def test_unused_templates_are_gone(self):
        for name in ("add_expense.html", "update_expense.html", "expenses.html", "pdf.html", "register.html",
                     "login.html", "expense_list.html"):
            self.assertFalse((TEMPLATES / name).exists(), name)
