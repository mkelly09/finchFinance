from django.urls import path
from . import edit_popup, views

urlpatterns = [
    path("", views.category_progress, name="category_progress"),
    path("activity/", views.dashboard, name="dashboard"),

    # Expense category drilldown (existing)
    path("category-expenses/<str:category_name>/", views.category_expense_list, name="category_expense_list"),

    # NEW: Income category drilldown
    path("income-category/<int:pk>/", views.income_category_income_list, name="income_category_income_list"),

    path("categories/", views.category_list, name="category_list"),
    path("more/", views.more, name="more"),  # FF-47: the phone's More tab
    path("categories/<str:kind>/<int:pk>/amount/", views.category_amount, name="category_amount"),  # FF-63
    path("bank-accounts/", views.bank_accounts, name="bank_accounts"),
    path("accounts/<int:account_id>/", views.bank_account_detail, name="bank_account_detail"),
    path("accounts/<int:account_id>/reconcile/", views.reconcile_account, name="reconcile_account"),
    path("accounts/<int:account_id>/start-tracking/", views.start_balance_tracking, name="start_balance_tracking"),
    path("vendors/", views.vendor_list, name="vendor_list"),
    path("activity/csv/", views.activity_csv, name="activity_csv"),
    path("activity/views/save/", views.saved_view_save, name="saved_view_save"),
    path("activity/views/<int:pk>/delete/", views.saved_view_delete, name="saved_view_delete"),
    path("edit/<str:kind>/<int:pk>/", edit_popup.edit_popup, name="edit_popup"),

    path("import-transactions/", views.import_transactions, name="import_transactions"),
    path("import-batch/<int:batch_id>/", views.import_batch_detail, name="import_batch_detail"),

    path("withholdings/", views.withholding_overview, name="withholding_overview"),
    path("withholdings/category/<int:pk>/", views.withholding_category_detail, name="withholding_category_detail"),
    path("withholdings/bucket-transfer/", views.withholding_bucket_transfer, name="withholding_bucket_transfer"),
    # Rental Properties
    path("rental-properties/", views.rental_properties, name="rental_properties"),
    path("rental-properties/<int:property_id>/", views.rental_property_detail, name="rental_property_detail"),
    path("rental-properties/<int:property_id>/tax-summary/", views.rental_tax_summary, name="rental_tax_summary"),
    path("rental-properties/<int:property_id>/tax-summary/export/", views.rental_tax_export, name="rental_tax_export"),
    path("rental-properties/<int:property_id>/receipts/", views.rental_receipts, name="rental_receipts"),  # FF-60
    path(
        "rental-properties/<int:property_id>/tax-summary/rules/",
        views.rental_tax_allocation_rules,
        name="rental_tax_allocation_rules",
    ),
    path(
        "rental-properties/<int:property_id>/tax-summary/<int:cra_category_id>/",
        views.rental_tax_category_detail,
        name="rental_tax_category_detail",
    ),
    path("expenses/<int:expense_id>/edit/", views.expense_edit, name="expense_edit"),
    path("income/<int:income_id>/edit/", views.income_edit, name="income_edit"),
    path("transfers/<int:transfer_id>/edit/", views.transfer_edit, name="transfer_edit"),
    path("balance-adjustments/<int:adjustment_id>/edit/", views.balance_adjustment_edit, name="balance_adjustment_edit"),
    path("unassigned-transactions/", views.unassigned_transactions, name="unassigned_transactions",),

    # Transfer API

    # Month-End Close Wizard
    path('month-end-close/', views.month_end_wizard, name='month_end_wizard'),
    path('month-end-close/reopen/', views.month_end_reopen, name='month_end_reopen'),

    # Month Forecast Worksheet
    path('month-forecast/save/', views.month_forecast_save, name='month_forecast_save'),
    path('month-forecast/', views.month_forecast_worksheet, name='month_forecast_worksheet'),

    # Net Worth Tracker
    path('net-worth/', views.net_worth_tracker, name='net_worth_tracker'),
    path('ui-parts/', views.ui_parts, name='ui_parts'),

    # User Profile
    path('profile/', views.profile, name='profile'),

    # WebAuthn / Passkey
    path('webauthn/register/begin/', views.webauthn_register_begin, name='webauthn_register_begin'),
    path('webauthn/register/complete/', views.webauthn_register_complete, name='webauthn_register_complete'),
    path('webauthn/auth/begin/', views.webauthn_auth_begin, name='webauthn_auth_begin'),
    path('webauthn/auth/complete/', views.webauthn_auth_complete, name='webauthn_auth_complete'),
    path('webauthn/delete/', views.webauthn_delete, name='webauthn_delete'),

    # Uploaded receipts (matches MEDIA_URL)
    path('receipts/<path:path>', views.serve_receipt, name='serve_receipt'),
]
