# FF-62: accounts that only label transfers (Jenna's) are left off the Accounts page's groups and totals.

from django.db import migrations, models


def mark_external(apps, schema_editor):
    """Accounts named "(EXT)", such as Jenna's, only label transfers."""
    BankAccount = apps.get_model("home", "BankAccount")
    BankAccount.objects.filter(name__icontains="(EXT)").update(labels_only=True)


class Migration(migrations.Migration):

    dependencies = [
        ('home', '0047_account_last_matched'),
    ]

    operations = [
        migrations.AddField(
            model_name='bankaccount',
            name='labels_only',
            field=models.BooleanField(default=False, help_text="Only used to label transfers, e.g. someone else's account."),
        ),
        migrations.RunPython(mark_external, migrations.RunPython.noop),
    ]
