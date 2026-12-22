from django.core.management.base import BaseCommand, CommandError

from home import offsite_backup


class Command(BaseCommand):
    help = "Download an off-server backup from R2, decrypt it and unpack it into a folder (see BACKUPS.md)."

    def add_arguments(self, parser):
        parser.add_argument("folder", nargs="?", help="Where to unpack it (created if missing).")
        parser.add_argument("--key", help="Which backup; the newest if left out. --list shows them.")
        parser.add_argument("--list", action="store_true", dest="list_only",
                            help="List the backups in the bucket and stop.")

    def handle(self, *args, folder=None, key=None, list_only=False, **options):
        if not list_only and not folder:
            raise CommandError("Give a folder to unpack into, e.g. restore_offsite C:/finch-restore")
        try:
            if list_only:
                offsite_backup.check_settings()
                client = offsite_backup.r2_client()
                for name in offsite_backup._plain_r2_errors(offsite_backup.backup_keys, client):
                    self.stdout.write(name)
                return
            key = offsite_backup.restore(folder, key=key)
        except offsite_backup.BackupError as exc:
            raise CommandError(str(exc))
        self.stdout.write(self.style.SUCCESS(f"Unpacked {key} into {folder} (db.sqlite3, media/, README.txt)."))
