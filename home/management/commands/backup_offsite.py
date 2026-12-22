from django.core.management.base import BaseCommand, CommandError

from home import offsite_backup


class Command(BaseCommand):
    help = ("Encrypted backup of the database and receipts to Cloudflare R2, when one is due "
            "(every OFFSITE_BACKUP_EVERY_DAYS days). Run daily by the finchfinance-backup timer.")

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Back up now even if one isn't due.")

    def handle(self, *args, force=False, **options):
        try:
            offsite_backup.check_settings()
        except offsite_backup.BackupError as exc:
            raise CommandError(f"Off-server backup isn't set up. {exc}")
        if not force and not offsite_backup.is_due():
            last = offsite_backup.last_success()
            self.stdout.write(f"Not due: last backup {last.finished_at:%Y-%m-%d}. Use --force to back up anyway.")
            return
        try:
            run, pruned = offsite_backup.run_backup()
        except offsite_backup.BackupError as exc:
            raise CommandError(f"Backup failed: {exc}")
        self.stdout.write(self.style.SUCCESS(
            f"Uploaded {run.object_key} ({run.size_bytes / 1024 / 1024:.1f} MB)."
            + (f" Removed {len(pruned)} old backup(s)." if pruned else "")))
