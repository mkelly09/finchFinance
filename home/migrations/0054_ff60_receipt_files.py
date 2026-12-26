# FF-60: receipt files get their own table, so one file (a yearly statement) can be the receipt for several expenses.
# Every existing attachment becomes a link to a ReceiptFile holding the same stored file name, so no file moves and
# every receipt keeps its web address.
from django.db import migrations, models
import django.db.models.deletion

import home.models


def to_receipt_files(apps, schema_editor):
    ExpenseAttachment = apps.get_model("home", "ExpenseAttachment")
    ReceiptFile = apps.get_model("home", "ReceiptFile")
    for att in ExpenseAttachment.objects.all().order_by("pk"):
        receipt = ReceiptFile.objects.create(file=att.file.name, original_name=att.original_name)
        ReceiptFile.objects.filter(pk=receipt.pk).update(uploaded_at=att.uploaded_at)
        att.receipt = receipt
        att.save(update_fields=["receipt"])


def back_to_attachments(apps, schema_editor):
    ExpenseAttachment = apps.get_model("home", "ExpenseAttachment")
    for att in ExpenseAttachment.objects.select_related("receipt"):
        att.file = att.receipt.file.name
        att.original_name = att.receipt.original_name
        att.save(update_fields=["file", "original_name"])


class Migration(migrations.Migration):

    dependencies = [
        ("home", "0053_ff61_one_time_cost"),
    ]

    operations = [
        migrations.CreateModel(
            name="ReceiptFile",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("file", models.FileField(max_length=255, upload_to=home.models.receipt_upload_to)),
                ("original_name", models.CharField(blank=True, default="", max_length=255)),
                ("label", models.CharField(blank=True, default="", max_length=150,
                                           help_text="For a file that covers several bills: who sent it, e.g. Mortgage interest, CIBC.")),
                ("covers_year", models.PositiveIntegerField(blank=True, null=True)),
                ("covers_count", models.PositiveIntegerField(blank=True, null=True)),
                ("uploaded_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"ordering": ["-uploaded_at", "-id"]},
        ),
        migrations.AddField(
            model_name="expenseattachment",
            name="receipt",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="links",
                                    to="home.receiptfile"),
        ),
        migrations.RunPython(to_receipt_files, back_to_attachments),
        # A default, so going back can add the column again before back_to_attachments fills it in
        migrations.AlterField(
            model_name="expenseattachment",
            name="file",
            field=models.FileField(default="", upload_to=home.models.expense_attachment_upload_to),
        ),
        migrations.RemoveField(model_name="expenseattachment", name="file"),
        migrations.RemoveField(model_name="expenseattachment", name="original_name"),
        migrations.AlterField(
            model_name="expenseattachment",
            name="receipt",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="links",
                                    to="home.receiptfile"),
        ),
        migrations.AddConstraint(
            model_name="expenseattachment",
            constraint=models.UniqueConstraint(fields=("expense", "receipt"), name="one_link_per_expense_and_file"),
        ),
    ]
