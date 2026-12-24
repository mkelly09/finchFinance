"""
One name per vendor (FF-15).

Banks spell the same vendor many ways: "TIM HORTONS #8506", "Tim Hortons", "AMZN Mktp CA*162OR4Y93".
Each expense keeps the spelling it came with (`vendor_name`) and points at one `Vendor`.

`vendor_key()` boils a spelling down so the easy cases match on their own (case, store numbers,
order codes, ".com", "Inc."). The harder ones ("NOTION LABS" and "NOTION AWTTHJW8-0007") are joined
by merging two vendors on the Vendors page: every key of one becomes an alias of the other, so later
imports land on the merged vendor too.
"""
import re
from collections import Counter

from django.db import transaction

DROP_WORDS = {"INC", "LTD", "LLC", "CO", "CORP", "COM", "CA", "WWW", "THE"}  # "Amazon.ca" is "Amazon"


def _without_codes(name):
    """The spelling without order codes after "*", store numbers, or long numbers and codes."""
    text = (name or "").strip()
    head, star, tail = text.partition("*")
    if star and re.search(r"\d", tail):  # "AMZN Mktp CA*162OR4Y93": the part after * is an order code
        text = head
    text = re.sub(r"#\s*\d+", " ", text)  # store numbers
    words = [w for w in text.split() if len(re.findall(r"\d", w)) < 3]  # "1035", "AWTTHJW8-0007"
    return " ".join(words)


def vendor_key(name):
    """The spelling boiled down to what identifies the vendor, e.g. "TIM HORTONS #8506" -> "TIM HORTONS"."""
    text = re.sub(r"[^A-Z0-9&]+", " ", _without_codes(name).upper())  # punctuation, ".com", "/"
    return " ".join(w for w in text.split() if w not in DROP_WORDS)


def _tidy(key):
    return key.title() if key else ""


def vendor_for(name):
    """The Vendor for a spelling, made the first time a new key is seen. None for a blank name."""
    from .models import Vendor, VendorAlias

    key = vendor_key(name)
    if not key:
        return None
    alias = VendorAlias.objects.select_related("vendor").filter(key=key).first()
    if alias:
        return alias.vendor
    with transaction.atomic():
        vendor = Vendor.objects.create(name=_unique_name(_tidy(key)))
        VendorAlias.objects.create(key=key, vendor=vendor)
    return vendor


def _unique_name(name):
    from .models import Vendor

    candidate, n = name, 2
    while Vendor.objects.filter(name__iexact=candidate).exists():
        candidate, n = f"{name} ({n})", n + 1
    return candidate


def best_name(spellings):
    """A readable name from a vendor's spellings: the most used one that isn't all capitals."""
    counts = Counter(_without_codes(s) for s in spellings)
    counts.pop("", None)
    for spelling, _ in counts.most_common():
        if spelling != spelling.upper():
            return spelling
    return _tidy(vendor_key(counts.most_common(1)[0][0])) if counts else ""


def rename(vendor, name):
    """Give a vendor a new name. Returns an error message, or None when it worked."""
    from .models import Vendor

    name = " ".join((name or "").split())[:100]
    if not name:
        return "Enter a name."
    if Vendor.objects.filter(name__iexact=name).exclude(pk=vendor.pk).exists():
        return f"There's already a vendor called {name}. To join them, use Same as."
    vendor.name = name
    vendor.save(update_fields=["name"])
    return None


def overview():
    """Every vendor with its number of expenses, total spent and spellings, most used first."""
    from django.db.models import Count, Sum
    from .models import Expense, Vendor

    spellings = {}
    for vendor_id, spelling in (Expense.objects.filter(vendor__isnull=False)
                                .values_list("vendor_id", "vendor_name").distinct()):
        spellings.setdefault(vendor_id, set()).add(spelling)
    vendors = list(Vendor.objects.annotate(count=Count("expenses"), total=Sum("expenses__amount"))
                   .order_by("-count", "name"))
    for vendor in vendors:
        vendor.spellings = sorted(spellings.get(vendor.pk, ()), key=str.lower)
    return vendors


def merge(source, target):
    """Make `source` part of `target`: its spellings and expenses move over, and it goes away."""
    if source.pk == target.pk:
        return target
    with transaction.atomic():
        source.aliases.update(vendor=target)
        source.expenses.update(vendor=target)
        source.delete()
    return target
