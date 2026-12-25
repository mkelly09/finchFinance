"""The categories an import fills in by itself, and learning new ones from your edits (FF-16).

The rules live in the CategoryRule table (edit them in /admin/). For an expense, in this order:
1. an e-transfer of exactly $180.80 is Arnprior Snow Removal (in code: it's about the amount, not a name);
2. a "same vendor" rule: what you picked for that vendor last time you changed it on the import page;
3. any vet is Jazz Dog (in code: "VETERINAR" or "VET"/"VETS" as a word, which plain text can't say);
4. "contains" rules, lowest order first.
Deposits use the income rules: a word in the description, an amount band, maybe only early in the month.

The import page sends back what the rules suggested for each row. When you save a row with a different
category, `learn()` saves a "same vendor" rule for it, so the next import gets it right.
"""
import re
from decimal import Decimal

from .import_matching import looks_like_transfer
from .models import Category, CategoryRule
from .vendors import vendor_key

SNOW_REMOVAL_AMOUNT = Decimal("180.80")
SNOW_REMOVAL_CATEGORY = "Arnprior Snow Removal"

# Any vet is Jazz Dog: "VETERINAR..." anywhere (even run together, as in CARLETONVETERINARYSERV), or VET / VETS
# as a word of its own. Not "VET" inside other words, which would catch CORVETTE or VETERAN.
VET_PATTERN = re.compile(r"VETERINAR|\bVETS?\b")
VET_CATEGORY = "Jazz Dog"

EARLY_IN_MONTH_LAST_DAY = 12  # rent "around the 1st": the 1st to the 12th

# Money sent to people or between your own accounts: one name covers many payees, so nothing is learned from it.
# Hydro One bills both houses; the import splits them by amount in views.py, so a rule would only get in the way.
NOT_LEARNED_WORDS = ("E-TFR", "E-TRANSFER", "INTERAC", "HYDRO ONE")


def _in_band(rule, amount):
    if rule.amount_min is not None and amount < rule.amount_min:
        return False
    if rule.amount_max is not None and amount > rule.amount_max:
        return False
    return True


class Rules:
    """All the rules, read once per import. Category lookups for the in-code rules are cached too."""

    def __init__(self):
        rules = list(CategoryRule.objects.select_related("category", "income_category"))
        self.vendor = {r.text: r.category for r in rules
                       if r.match == CategoryRule.VENDOR and r.kind == CategoryRule.EXPENSE and r.category}
        self.contains_rules = [r for r in rules if r.match == CategoryRule.CONTAINS and r.kind == CategoryRule.EXPENSE
                         and r.category]
        self.income_rules = [r for r in rules if r.match == CategoryRule.CONTAINS and r.kind == CategoryRule.INCOME
                       and r.income_category]
        self._named = {}
        self.missing = set()

    def named(self, name):
        """A category by name, for the rules written in code; a missing one is noted for the page."""
        if name not in self._named:
            self._named[name] = Category.objects.filter(name=name).first()
            if self._named[name] is None:
                self.missing.add(name)
        return self._named[name]

    def expense(self, description, amount):
        text = (description or "").upper()
        if "E-TFR" in text and amount == SNOW_REMOVAL_AMOUNT:
            found = self.named(SNOW_REMOVAL_CATEGORY)
            if found:
                return found
        learned = self.vendor.get(vendor_key(description))
        if learned:
            return learned
        if VET_PATTERN.search(text):
            found = self.named(VET_CATEGORY)
            if found:
                return found
        for rule in self.contains_rules:
            if rule.text.upper() in text and _in_band(rule, amount):
                return rule.category
        return None

    def income(self, description, amount, day=None):
        text = (description or "").upper()
        for rule in self.income_rules:
            if rule.text.upper() not in text or not _in_band(rule, amount):
                continue
            if rule.early_in_month and day is not None and day.day > EARLY_IN_MONTH_LAST_DAY:
                continue
            return rule.income_category
        return None


def learnable(description):
    """The vendor key to learn under, or "" when the description names no single vendor."""
    text = (description or "").upper()
    if any(word in text for word in NOT_LEARNED_WORDS) or looks_like_transfer(text):
        return ""
    return vendor_key(description)


def learn(changes):
    """Save a "same vendor" rule for each (description, category) you picked over the suggestion.

    If one import has the same vendor with two different picks, nothing is learned for it: there is no
    single answer. Returns [(description, category)] for the rules saved.
    """
    picks = {}
    for description, category in changes:
        key = learnable(description)
        if key:
            picks.setdefault(key, []).append((description, category))
    saved = []
    for key, rows in picks.items():
        if len({c.pk for _, c in rows}) != 1:
            continue
        description, category = rows[0]
        CategoryRule.objects.update_or_create(
            match=CategoryRule.VENDOR, text=key, kind=CategoryRule.EXPENSE,
            defaults={"category": category, "order": 0})
        saved.append((description, category))
    return saved
