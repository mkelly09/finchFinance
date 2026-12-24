"""
The "CRA split" control (FF-39): use the property's allocation rule, or set one expense's business / personal / rental
split by hand. A form mixin for the edit pop-up (home/edit_popup.py), the add form and the full edit page (forms.py);
drawn by parts/split_control.html and run by static/js/split-control.js. The split itself: home/allocation.py.
"""
import json
from decimal import Decimal

from django import forms

from .models import PropertyExpenseAllocationRule, RentalUnit

HUNDRED = Decimal("100")


def _pct_field(label):
    return forms.DecimalField(required=False, min_value=0, max_value=100, decimal_places=2, label=label,
                              widget=forms.NumberInput(attrs={"step": "any", "inputmode": "decimal"}))


class SplitMixin(forms.Form):
    """
    The "CRA split" control (FF-39): use the property's rule, or set this expense's business / personal / rental
    split by hand, each a percent of the whole expense. Used by the edit pop-up, the add form and the full edit page;
    templates draw it with parts/split_control.html where the field list reaches "cra_category".
    """
    MODES = (("rule", "Use rule"), ("hand", "Set by hand"))
    split_mode = forms.ChoiceField(choices=MODES, required=False, widget=forms.RadioSelect, label="CRA split")
    split_business = _pct_field("Business")
    split_personal = _pct_field("Personal")
    split_rental = _pct_field("Rental")
    split_fields = ("split_mode", "split_business", "split_personal", "split_rental")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        expense = self.instance
        if expense.pk and expense.has_hand_split:
            business, rental = expense.split_business_pct, expense.split_rental_pct
            self.initial.update(split_mode="hand", split_business=business, split_rental=rental,
                                split_personal=HUNDRED - business - rental)
        else:
            self.initial.setdefault("split_mode", "rule")

    def clean(self):
        cleaned = super().clean()
        hand = (cleaned.get("split_mode") == "hand" and cleaned.get("rental_unit") is not None
                and cleaned.get("cra_category") is not None)
        if not hand:
            # Using the rule, or no longer a rental tax expense: the split has nothing to say.
            self.instance.split_business_pct = self.instance.split_rental_pct = None
            return cleaned
        parts = [cleaned.get(name) for name in ("split_business", "split_personal", "split_rental")]
        if any(part is None for part in parts):
            self.add_error("split_mode", "Fill in all three percentages, or choose Use rule.")
        elif sum(parts) != HUNDRED:
            self.add_error("split_mode", f"The three percentages add up to {sum(parts):g}%, not 100%.")
        else:
            self.instance.split_business_pct, self.instance.split_rental_pct = parts[0], parts[2]
        return cleaned

    def split_parts(self):
        return [(name, self[f"split_{name}"]) for name in ("business", "personal", "rental")]

    def split_rules(self):
        """Every property's rules and which property each unit is in, so the page can show "Use rule (0/50/50)"."""
        rules = {}
        for rule in PropertyExpenseAllocationRule.objects.filter(is_active=True):
            shares = [float(rule.jenna_pct), float(rule.personal_pct), float(rule.rental_pct)]
            prop = rules.setdefault(str(rule.property_id), {"default": None, "cra": {}, "budget": {}})
            if rule.budget_category_id:
                prop["budget"][str(rule.budget_category_id)] = shares
            elif rule.cra_category_id:
                prop["cra"][str(rule.cra_category_id)] = shares
            elif rule.is_property_default:
                prop["default"] = shares
        units = {str(pk): str(prop) for pk, prop in RentalUnit.objects.values_list("pk", "property_id")}
        return json.dumps({"rules": rules, "units": units})
