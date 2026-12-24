"""
Three-way expense allocation (Jenna's business / personal / rental) for owned properties.

One engine, used by the tax summary, the CRA category drilldown, the ZIP/Excel export
and the properties overview, so all four report the same numbers.

Resolution order for a single expense:
    1. its own split, set by hand (FF-39)     (Expense.split_business_pct / split_rental_pct)
    2. rule keyed to its budget Category      (e.g. "Foxview Hydro")
    3. rule keyed to its CRA category         (e.g. "Insurance")
    4. the property's default rule            (cra + budget both blank)
    5. no rule at all -> 100% rental. This keeps properties without rules (Arnprior) unchanged.
"""
from decimal import Decimal

from .models import (
    AllocationPercentages,
    CRARentalExpenseCategory,
    Expense,
)

CENTS = Decimal("0.01")
ZERO = Decimal("0.00")


class FallbackAllocationRule(AllocationPercentages):
    """Stand-in rule for properties with no allocation rules configured: all of it is rental."""
    pk = None
    is_active = True
    is_property_default = False
    is_hand_split = False
    note = "No allocation rule: 100% rental."
    scope_label = "No rule (100% rental)"

    def __init__(self):
        self.jenna_business_pct = ZERO
        self.rental_pct_of_remainder = Decimal("100.00")

    def __str__(self):
        return self.scope_label


class HandSplit(AllocationPercentages):
    """
    One expense's own split, set by hand (FF-39). Its percentages are of the whole expense, not "of the remainder"
    like the rules, so it gives the three shares directly.
    """
    pk = None
    is_active = True
    is_property_default = False
    is_hand_split = True
    scope_label = "Set by hand"
    note = "Set on this expense; beats every rule."

    def __init__(self, business_pct, rental_pct):
        self.jenna_business_pct = Decimal(business_pct)
        self._rental = Decimal(rental_pct)
        remainder = Decimal("100") - self.jenna_business_pct
        self.rental_pct_of_remainder = (self._rental * Decimal("100") / remainder) if remainder else ZERO

    @property
    def rental_pct(self):
        return self._rental

    @property
    def personal_pct(self):
        return Decimal("100") - self.jenna_business_pct - self._rental

    def __str__(self):
        return f"Set by hand ({self.jenna_pct:.0f}/{self.personal_pct:.0f}/{self.rental_pct:.0f})"


def hand_split(expense):
    """The expense's own split, or None when it uses the rules."""
    if expense.split_business_pct is not None and expense.split_rental_pct is not None:
        return HandSplit(expense.split_business_pct, expense.split_rental_pct)
    return None


class RuleLookup:
    """Loads a property's active rules once, then resolves per expense."""

    def __init__(self, prop):
        rules = list(
            prop.allocation_rules
            .filter(is_active=True)
            .select_related("cra_category", "budget_category")
        )
        self.rules = rules
        self.by_budget = {r.budget_category_id: r for r in rules if r.budget_category_id}
        self.by_cra = {
            r.cra_category_id: r
            for r in rules
            if r.cra_category_id and not r.budget_category_id
        }
        self.default = next((r for r in rules if r.is_property_default), None)
        self.has_rules = bool(rules)
        self._fallback = FallbackAllocationRule()

    def rule_for(self, category_id, cra_category_id):
        """The rule an expense in these categories gets when it has no split of its own."""
        return (self.by_budget.get(category_id) or self.by_cra.get(cra_category_id) or self.default
                or self._fallback)

    def resolve(self, expense):
        own = hand_split(expense)
        if own:
            return own
        rule = self.by_budget.get(expense.category_id)
        if rule:
            return rule
        rule = self.by_cra.get(expense.cra_category_id)
        if rule:
            return rule
        if self.default:
            return self.default
        return self._fallback

    def for_cra_category(self, cra_category):
        """The rule that a CRA-category row displays when it has no sub-breakdown."""
        return (
            self.by_cra.get(cra_category.id)
            or self.default
            or self._fallback
        )

    def ordered_rules(self):
        """Property default first, then CRA-category rules, then budget-category rules."""
        default = [r for r in self.rules if r.is_property_default]
        cra = sorted(
            (r for r in self.rules if r.cra_category_id and not r.budget_category_id),
            key=lambda r: (r.cra_category.sort_order, r.cra_category.name),
        )
        budget = sorted(
            (r for r in self.rules if r.budget_category_id),
            key=lambda r: r.budget_category.name,
        )
        return default + cra + budget


def resolve_rule(expense, lookup):
    """Module-level convenience wrapper around RuleLookup.resolve."""
    return lookup.resolve(expense)


def allocate_amount(amount, rule):
    """
    Split `amount` into (jenna, personal, rental) using `rule`.

    Business and personal are rounded to cents; rental takes the rounding
    remainder so the three parts always add back up to `amount` exactly.
    """
    amount = Decimal(amount or 0)
    jenna = (amount * rule.jenna_pct / Decimal("100")).quantize(CENTS)
    personal = (amount * rule.personal_pct / Decimal("100")).quantize(CENTS)
    rental = amount - jenna - personal
    return jenna, personal, rental


def _rule_key(rule):
    """Identity for "did these expenses all use the same rule?" comparisons."""
    if getattr(rule, "is_hand_split", False):
        return ("hand", str(rule.jenna_pct), str(rule.rental_pct))
    return (rule.pk, str(rule.jenna_business_pct), str(rule.rental_pct_of_remainder))


def _blank_bucket():
    return {"raw": ZERO, "jenna": ZERO, "personal": ZERO, "rental": ZERO}


def _add(bucket, raw, jenna, personal, rental):
    bucket["raw"] += raw
    bucket["jenna"] += jenna
    bucket["personal"] += personal
    bucket["rental"] += rental


def compute_property_allocation(prop, date_start, date_end):
    """
    Allocate a property's CRA-categorized expenses over a date range.

    Returns:
        {
          "rows":       one per active CRA category (including $0 ones), each
                        {cat, total_raw, total_jenna, total_personal, total_rental,
                         rule, subrows},
          "totals":     {raw, jenna, personal, rental},
          "rules":      the property's active rules, ordered for display,
          "has_rules":  False for properties left on legacy 100%-rental behaviour,
          "shows_split": True when the business / personal columns mean something: the property has rules, or an
                        expense in the range has its own split,
          "lookup":     the RuleLookup, for callers that need per-expense splits,
        }

    Subrows break a CRA category out by budget category, but only when the
    expenses inside it don't all resolve to the same rule (i.e. only when the
    breakdown actually explains something — Utilities on Foxview). An expense with
    its own split gets a line of its own.
    """
    lookup = RuleLookup(prop)

    expenses = (
        Expense.objects
        .filter(
            rental_unit__property=prop,
            date__range=(date_start, date_end),
            cra_category__isnull=False,
        )
        .select_related("category", "cra_category")
    )

    buckets = {}
    any_hand = False
    for exp in expenses:
        rule = lookup.resolve(exp)
        jenna, personal, rental = allocate_amount(exp.amount, rule)

        bucket = buckets.setdefault(
            exp.cra_category_id,
            {**_blank_bucket(), "subs": {}, "rule_keys": set()},
        )
        _add(bucket, exp.amount, jenna, personal, rental)
        bucket["rule_keys"].add(_rule_key(rule))

        if getattr(rule, "is_hand_split", False):
            any_hand = True
            label = f"{exp.vendor_name or 'Expense'}, {exp.date:%b} {exp.date.day} (set by hand)"
            sub_key = ("hand", exp.pk)
        else:
            label = exp.category.name if exp.category else "No category"
            sub_key = exp.category_id
        sub = bucket["subs"].setdefault(
            sub_key,
            {**_blank_bucket(), "budget_category": exp.category, "rule": rule, "label": label},
        )
        _add(sub, exp.amount, jenna, personal, rental)

    cra_categories = list(
        CRARentalExpenseCategory.objects.filter(is_active=True).order_by("sort_order", "name")
    )

    rows = []
    totals = _blank_bucket()
    for cat in cra_categories:
        bucket = buckets.get(cat.id)
        if bucket is None:
            rows.append({
                "cat": cat,
                "total_raw": ZERO,
                "total_jenna": ZERO,
                "total_personal": ZERO,
                "total_rental": ZERO,
                "rule": lookup.for_cra_category(cat),
                "subrows": [],
            })
            continue

        _add(totals, bucket["raw"], bucket["jenna"], bucket["personal"], bucket["rental"])

        subrows = []
        if len(bucket["rule_keys"]) > 1:
            subrows = sorted(
                bucket["subs"].values(),
                key=lambda s: (getattr(s["rule"], "is_hand_split", False), s["label"]),
            )

        rows.append({
            "cat": cat,
            "total_raw": bucket["raw"],
            "total_jenna": bucket["jenna"],
            "total_personal": bucket["personal"],
            "total_rental": bucket["rental"],
            "rule": lookup.for_cra_category(cat),
            "subrows": subrows,
        })

    return {
        "rows": rows,
        "totals": totals,
        "rules": lookup.ordered_rules(),
        "has_rules": lookup.has_rules,
        "shows_split": lookup.has_rules or any_hand,
        "lookup": lookup,
    }


def allocate_queryset(qs, prop, lookup=None):
    """
    Attach jenna_portion / personal_portion / rental_portion / allocation_rule to
    each expense in `qs`. Returns a list (the annotations are Python-side).
    """
    lookup = lookup or RuleLookup(prop)
    expenses = list(qs)
    for exp in expenses:
        rule = lookup.resolve(exp)
        jenna, personal, rental = allocate_amount(exp.amount, rule)
        exp.jenna_portion = jenna
        exp.personal_portion = personal
        exp.rental_portion = rental
        exp.allocation_rule = rule
    return expenses
