from django import forms
from django.utils import timezone

from .split_form import SplitMixin
from .models import (
    Expense,
    ExpenseAttachment,
    Income,
    Category,
    IncomeCategory,
    BankAccount,
    WithholdingCategory,
    RentalUnit,
    CRARentalExpenseCategory,
    Transfer,
    BalanceAdjustment,
)




class MultipleFileInput(forms.FileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """A file box that takes several files; cleans to a list (empty when none were chosen)."""
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        if isinstance(data, (list, tuple)):
            files = [super(MultipleFileField, self).clean(d, initial) for d in data if d]
        else:
            files = [super().clean(data, initial)] if data else []
        if self.required and not files:
            raise forms.ValidationError(self.error_messages["required"], code="required")
        return files





class CSVUploadForm(forms.Form):
    """
    Upload one or more CSV files from the bank and pick the bank account they belong to.
    Several files (e.g. one per month) are read as one import (FF-19).
    """
    csv_file = MultipleFileField(label="Bank CSV file(s)", widget=MultipleFileInput(attrs={"accept": ".csv,text/csv"}))
    bank_account = forms.ModelChoiceField(
        queryset=BankAccount.objects.all(),
        label="Bank account",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

class TransactionImportForm(forms.Form):
    """
    Represents ONE row from the CSV during the review step.

    - entry_type: income or expense
    - For income: choose one of the 4 Income sources
    - For expense: choose a Category (FK)
    - skip: internal flag so a row can be 'deleted' in the UI and ignored on save
    - split_group_id: ID so multiple rows can represent parts of one original transaction
    - is_split_child: marker to indicate a row was created by splitting

    Buckets:
    - apply_to_withholding: an expense row was paid from a bucket (the expense is tagged with it)
    - withholding_category: which bucket; on a transfer row, the bucket the transfer moves money into or out of
    """
    ENTRY_TYPE_CHOICES = [
        ("expense", "E"),
        ("income", "I"),
        ("transfer", "T"),
    ]

    # Hidden flag used when you click "Skip" in the UI (wired in the template)
    skip = forms.BooleanField(required=False, widget=forms.HiddenInput())
    # The review marked this row "Already entered" (FF-19). If it isn't skipped when saved, you clicked
    # "Import anyway", so the save step keeps it even though it matches an entry in the books.
    already_entered = forms.BooleanField(required=False, widget=forms.HiddenInput())

    # Hidden split metadata (used by JS & potentially the backend later)
    split_group_id = forms.CharField(required=False, widget=forms.HiddenInput())
    is_split_child = forms.BooleanField(required=False, widget=forms.HiddenInput())

    entry_type = forms.ChoiceField(
        choices=ENTRY_TYPE_CHOICES,
        widget=forms.Select(attrs={
            "class": "form-select",
            # single-letter labels (E/I/T) so the type box can stay narrow
            "style": "min-width: 4rem;",
        }),
    )

    date = forms.DateField(
        widget=forms.DateInput(attrs={
            "type": "date",
            "class": "form-control",
            # keep just enough room for the value + native calendar icon
            "style": "max-width: 8.5rem;",
        })
    )

    vendor_name = forms.CharField(
        max_length=255,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            # widen so the full payee/description is readable
            "style": "min-width: 18rem;",
        }),
        help_text="Description / payee as shown on the bank statement.",
    )

    amount = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(attrs={
            "class": "form-control",
            "style": "min-width: 7rem;",
        }),
        help_text="Use positive numbers; we'll treat income vs expense based on entry type.",
    )

    # Expense side: FK to Category
    expense_category = forms.ModelChoiceField(
        queryset=Category.objects.all(),
        required=False,
        empty_label="(Select expense category)",
        widget=forms.Select(attrs={"class": "form-select"}),
    )


    income_source = forms.ModelChoiceField(
        queryset=IncomeCategory.objects.all().order_by("name"),
        required=False,
        empty_label="(Select income category)",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    income_rental_unit = forms.ModelChoiceField(
        queryset=RentalUnit.objects.select_related("property").order_by("property__name", "name"),
        required=False,
        empty_label="(Auto from income source)",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    expense_rental_unit = forms.ModelChoiceField(
        queryset=RentalUnit.objects.select_related("property").order_by("property__name", "name"),
        required=False,
        empty_label="(None)",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    from_account = forms.ModelChoiceField(
        queryset=BankAccount.objects.all().order_by("institution", "name"),
        required=False,
        empty_label="(From account)",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    to_account = forms.ModelChoiceField(
        queryset=BankAccount.objects.all().order_by("institution", "name"),
        required=False,
        empty_label="(To account)",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    location = forms.CharField(
        max_length=100,
        required=False,
        initial="Ottawa",
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )

    # The account this row belongs to. Empty means the import's account (CSV imports);
    # a screenshot import can cover several accounts, so each row carries its own.
    bank_account = forms.ModelChoiceField(
        queryset=BankAccount.objects.all().order_by("institution", "name"),
        required=False,
        empty_label="(Account)",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    bank_account.label_from_instance = lambda account: account.name  # short: the column is narrow

    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            "rows": 1,
            "class": "form-control",
        }),
    )

    # Bucket fields
    apply_to_withholding = forms.BooleanField(
        required=False,
        label="Paid from bucket",
        help_text="This expense was paid with money set aside in a bucket.",
    )
    withholding_category = forms.ModelChoiceField(
        queryset=WithholdingCategory.objects.select_related("account")
        .all()
        .order_by("account__name", "name"),
        required=False,
        empty_label="(Choose withholding bucket)",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def clean(self):
        """
        Ensure that depending on entry_type, the right category/source is provided.

        If skip is True, we don't enforce any of these constraints because the row
        is going to be ignored by the view.
        """
        cleaned = super().clean()

        if cleaned.get("skip"):
            # Row is being skipped; don't validate category/source
            return cleaned

        entry_type = cleaned.get("entry_type")
        expense_category = cleaned.get("expense_category")
        income_source = cleaned.get("income_source")

        apply_to_withholding = cleaned.get("apply_to_withholding")
        withholding_category = cleaned.get("withholding_category")

        # Expense vs income validations
        if entry_type == "expense":
            if not expense_category:
                self.add_error("expense_category", "Please select an expense category.")
        elif entry_type == "income":
            if not income_source:
                self.add_error("income_source", "Please select an income source.")

            if apply_to_withholding:
                self.add_error(
                    "entry_type",
                    "Only an expense can be paid from a bucket.",
                )

        elif entry_type == "transfer":
            from_account = cleaned.get("from_account")
            to_account = cleaned.get("to_account")

            # At least one account required
            if not from_account and not to_account:
                self.add_error(None, "Transfer requires at least one account (from or to).")

            # Prevent same-account transfers
            if from_account and to_account and from_account == to_account:
                self.add_error(None, "From and To accounts cannot be the same.")

        if apply_to_withholding and not withholding_category:
            self.add_error(
                "withholding_category",
                "Choose the bucket this expense was paid from.",
            )

        return cleaned

class ExpenseEditForm(SplitMixin, forms.ModelForm):
    class Meta:
        model = Expense
        fields = [
            "date",
            "vendor_name",
            "category",
            "amount",
            "location",
            "notes",
            "bank_account",
            "rental_unit",
            "cra_category",
        ]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "vendor_name": forms.TextInput(attrs={"class": "form-control"}),
            "category": forms.Select(attrs={"class": "form-select"}),
            "amount": forms.NumberInput(attrs={"class": "form-control"}),
            "location": forms.TextInput(attrs={"class": "form-control"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "bank_account": forms.Select(attrs={"class": "form-select"}),
            "rental_unit": forms.Select(attrs={"class": "form-select"}),
            "cra_category": forms.Select(attrs={"class": "form-select"}),
        }

class IncomeEditForm(forms.ModelForm):
    class Meta:
        model = Income
        fields = [
            "date",
            "amount",
            "category",
            "income_category",
            "rental_unit",
            "taxable",
            "notes",
            "bank_account",
        ]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "amount": forms.NumberInput(attrs={"class": "form-control"}),
            "category": forms.Select(attrs={"class": "form-select"}),
            "income_category": forms.Select(attrs={"class": "form-select"}),
            "rental_unit": forms.Select(attrs={"class": "form-select"}),
            "taxable": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "bank_account": forms.Select(attrs={"class": "form-select"}),
        }

class TransferEditForm(forms.ModelForm):
    class Meta:
        model = Transfer
        fields = [
            "date",
            "amount",
            "description",
            "notes",
            "from_account",
            "to_account",
            "withholding_category",
        ]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "amount": forms.NumberInput(attrs={"class": "form-control"}),
            "description": forms.TextInput(attrs={"class": "form-control"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "from_account": forms.Select(attrs={"class": "form-select"}),
            "to_account": forms.Select(attrs={"class": "form-select"}),
            "withholding_category": forms.Select(attrs={"class": "form-select"}),
        }


class BalanceAdjustmentEditForm(forms.ModelForm):
    class Meta:
        model = BalanceAdjustment
        fields = [
            "date",
            "amount",
            "reason",
            "notes",
            "bank_account",
        ]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "amount": forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
            "reason": forms.TextInput(attrs={"class": "form-control"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "bank_account": forms.Select(attrs={"class": "form-select"}),
        }


class ExpenseAttachmentUploadForm(forms.Form):
    files = forms.FileField(
        required=False,
        widget=MultipleFileInput(attrs={
            "multiple": True,
            "class": "form-control",
        }),
    )

class WithholdingPayoutForm(forms.Form):
    date = forms.DateField(
        initial=timezone.localdate,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
        label="Date",
    )

    withholding_category = forms.ModelChoiceField(
        queryset=WithholdingCategory.objects
            .select_related("account")
            .filter(is_archived=False)
            .order_by("account__name", "name"),
        label="Withholding bucket",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    amount = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=0.01,
        label="Payout amount",
        widget=forms.NumberInput(attrs={"class": "form-control"}),
        help_text="Enter a positive number. This will reduce the bucket balance.",
    )

    note = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
        label="Note",
    )
