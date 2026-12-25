"""One theme for every graph (FF-57): one pinned Chart.js, set up only in js/finch-charts.js."""
import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings

from home.tests.factories import PLAIN_STORAGES, log_in, make_category

TEMPLATES = Path(settings.BASE_DIR) / "home" / "templates"
GRAPH_PAGES = ["net_worth_tracker.html", "rental_property_detail.html", "category_expense_list.html",
               "income_category_income_list.html"]


class ChartTemplateTests(TestCase):
    def test_no_template_sets_up_its_own_graph(self):
        for path in TEMPLATES.rglob("*.html"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("new Chart(", text, path.name)
            self.assertNotRegex(text, r"cdn\.jsdelivr\.net/npm/chart\.js", path.name)
            self.assertNotRegex(text, r"(borderColor|backgroundColor)\s*:", path.name)

    def test_graph_pages_load_the_theme(self):
        for name in GRAPH_PAGES:
            self.assertIn('{% include "parts/charts.html" %}', (TEMPLATES / name).read_text(encoding="utf-8"), name)

    def test_one_pinned_chart_js(self):
        part = (TEMPLATES / "parts" / "charts.html").read_text(encoding="utf-8")
        versions = re.findall(r"chart-(\d+\.\d+\.\d+)\.umd\.min\.js", part)
        self.assertEqual(len(versions), 1)
        vendor = Path(settings.BASE_DIR) / "home" / "static" / "js" / "vendor" / f"chart-{versions[0]}.umd.min.js"
        self.assertIn(f"Chart.js v{versions[0]}", vendor.read_text(encoding="utf-8")[:200])


@override_settings(STORAGES=PLAIN_STORAGES)
class ChartPageTests(TestCase):
    def setUp(self):
        log_in(self.client)

    def test_pages_render_with_the_theme(self):
        make_category("Test Groceries")
        for url in ("/net-worth/", "/category-expenses/Test%20Groceries/"):
            html = self.client.get(url).content.decode()
            self.assertIn("js/vendor/chart-4.4.7.umd.min.js", html, url)
            self.assertIn("js/finch-charts.js", html, url)
