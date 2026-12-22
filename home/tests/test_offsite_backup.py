"""Off-server backup to Cloudflare R2 (FF-09). R2 is replaced by a fake; encryption uses the real gpg."""
import io
import shutil
import sqlite3
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest import mock, skipUnless

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from home import offsite_backup
from home.models import OffsiteBackup
from home.tests.factories import PLAIN_STORAGES, log_in

HAS_GPG = shutil.which("gpg") is not None


class FakeR2:
    """Just enough of the boto3 S3 client: upload, download, list, delete."""

    def __init__(self, keys=(), size=3):
        self.objects = {k: b"o" * size for k in keys}

    def upload_file(self, path, bucket, key):
        self.objects[key] = Path(path).read_bytes()

    def download_file(self, bucket, key, path):
        Path(path).write_bytes(self.objects[key])

    def get_paginator(self, name):
        fake = self

        class Paginator:
            def paginate(self, Bucket, Prefix=""):
                yield {"Contents": [{"Key": k, "Size": len(v)} for k, v in sorted(fake.objects.items())
                                    if k.startswith(Prefix)]}
        return Paginator()

    def delete_objects(self, Bucket, Delete):
        for item in Delete["Objects"]:
            del self.objects[item["Key"]]


class BackupTestCase(TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        self.tmp = tmp
        db = tmp / "live.sqlite3"
        with sqlite3.connect(db) as conn:
            conn.execute("create table t (x)")
            conn.execute("insert into t values ('finch')")
        conn.close()
        (tmp / "media" / "receipts").mkdir(parents=True)
        (tmp / "media" / "receipts" / "r.pdf").write_bytes(b"receipt")
        databases = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(db)}}
        self.settings_patch = mock.patch.multiple(
            "django.conf.settings", BACKUP_PASSPHRASE="correct horse battery staple", R2_ACCOUNT_ID="acct",
            R2_ACCESS_KEY_ID="id", R2_SECRET_ACCESS_KEY="secret", R2_BUCKET="bucket", MEDIA_ROOT=str(tmp / "media"),
            OFFSITE_BACKUP_KEEP=3)
        self.settings_patch.start()
        self.addCleanup(self.settings_patch.stop)
        # make_archive copies the database named in settings; point only that lookup at the fake live database.
        real = offsite_backup.settings.DATABASES["default"]["NAME"]
        offsite_backup.settings.DATABASES["default"]["NAME"] = str(db)
        self.addCleanup(offsite_backup.settings.DATABASES["default"].__setitem__, "NAME", real)
        self.r2 = FakeR2()

    def backup(self, **kwargs):
        out = io.StringIO()
        with mock.patch.object(offsite_backup, "r2_client", return_value=self.r2):
            call_command("backup_offsite", stdout=out, **kwargs)
        return out.getvalue()


@skipUnless(HAS_GPG, "gpg is not installed")
class BackupAndRestoreTests(BackupTestCase):
    def test_backup_then_restore_gives_back_the_data(self):
        self.backup()
        run = OffsiteBackup.objects.get()
        self.assertTrue(run.ok, run.error)
        self.assertEqual(list(self.r2.objects), [run.object_key])
        self.assertTrue(run.object_key.startswith("finchfinance-") and run.object_key.endswith(".tar.gz.gpg"))
        self.assertNotIn(b"finch", self.r2.objects[run.object_key])  # encrypted

        target = self.tmp / "restored"
        with mock.patch.object(offsite_backup, "r2_client", return_value=self.r2):
            call_command("restore_offsite", str(target), stdout=io.StringIO())
        with sqlite3.connect(target / "db.sqlite3") as conn:
            self.assertEqual(conn.execute("select x from t").fetchall(), [("finch",)])
        conn.close()
        self.assertEqual((target / "media" / "receipts" / "r.pdf").read_bytes(), b"receipt")
        self.assertTrue((target / "README.txt").exists())

    def test_wrong_passphrase_cannot_open_it(self):
        self.backup()
        with mock.patch.object(offsite_backup.settings, "BACKUP_PASSPHRASE", "wrong"), \
                mock.patch.object(offsite_backup, "r2_client", return_value=self.r2), \
                self.assertRaises(CommandError) as caught:
            call_command("restore_offsite", str(self.tmp / "restored"), stdout=io.StringIO())
        self.assertIn("Wrong passphrase", str(caught.exception))

    def test_only_when_due(self):
        self.backup()
        self.assertIn("Not due", self.backup())
        self.assertEqual(OffsiteBackup.objects.count(), 1)
        OffsiteBackup.objects.update(finished_at=timezone.now() - timedelta(days=14))
        self.backup()
        self.assertEqual(OffsiteBackup.objects.filter(ok=True).count(), 2)

    def test_force(self):
        self.backup()
        self.backup(force=True)
        self.assertEqual(OffsiteBackup.objects.count(), 2)

    def test_keeps_only_the_newest(self):
        self.r2 = FakeR2([f"finchfinance-2025010{i}-033000.tar.gz.gpg" for i in range(1, 6)] + ["other-file"])
        self.backup()
        kept = sorted(self.r2.objects)
        self.assertEqual(kept, ["finchfinance-20250104-033000.tar.gz.gpg", "finchfinance-20250105-033000.tar.gz.gpg",
                                OffsiteBackup.objects.get().object_key, "other-file"])


class SizeCapTests(BackupTestCase):
    """The bucket never grows past OFFSITE_BACKUP_MAX_BYTES, so R2 stays free."""

    def setUp(self):
        super().setUp()
        # A stand-in for gpg that makes a 100-byte "backup".
        patch = mock.patch.object(offsite_backup, "encrypt", lambda src, dst, pw: Path(dst).write_bytes(b"x" * 100))
        patch.start()
        self.addCleanup(patch.stop)

    def old(self, n, size=100):
        return [f"finchfinance-2025010{i}-033000.tar.gz.gpg" for i in range(1, n + 1)], size

    def test_oldest_backups_make_room(self):
        keys, size = self.old(4)
        self.r2 = FakeR2(keys, size)
        with mock.patch.object(offsite_backup.settings, "OFFSITE_BACKUP_MAX_BYTES", 350):
            self.backup()
        self.assertEqual(sorted(self.r2.objects), keys[2:] + [OffsiteBackup.objects.get().object_key])
        self.assertLessEqual(sum(len(v) for v in self.r2.objects.values()), 350)

    def test_too_big_is_not_uploaded_and_warns(self):
        keys, size = self.old(2)
        self.r2 = FakeR2(keys, size)
        self.r2.objects["someone-elses-file"] = b"y" * 300
        with mock.patch.object(offsite_backup.settings, "OFFSITE_BACKUP_MAX_BYTES", 350), \
                self.assertRaises(CommandError):
            self.backup()
        self.assertEqual(sorted(self.r2.objects), sorted(keys + ["someone-elses-file"]))  # nothing deleted
        run = OffsiteBackup.objects.get()
        self.assertFalse(run.ok)
        self.assertIn("cap", offsite_backup.status()["problem"])

    def test_cap_default_is_8_gb(self):
        from django.conf import settings
        self.assertEqual(settings.OFFSITE_BACKUP_MAX_BYTES, 8 * 1024 ** 3)


class BackupFailureTests(BackupTestCase):
    def test_failure_is_recorded_and_reported(self):
        self.r2.upload_file = mock.Mock(side_effect=OSError("network down"))
        with mock.patch.object(offsite_backup, "encrypt", lambda src, dst, pw: Path(dst).write_bytes(b"x")), \
                self.assertRaises(CommandError):
            self.backup()
        run = OffsiteBackup.objects.get()
        self.assertFalse(run.ok)
        self.assertIn("network down", run.error)
        self.assertIn("failed", offsite_backup.status()["problem"])

    def test_not_set_up(self):
        with mock.patch.object(offsite_backup.settings, "BACKUP_PASSPHRASE", ""):
            with self.assertRaises(CommandError):
                self.backup()
            self.assertIsNone(offsite_backup.status())


class PlainErrorsTests(BackupTestCase):
    """Mistakes made while setting up or restoring give one plain line, not a traceback."""

    def test_missing_settings_are_named(self):
        with mock.patch.object(offsite_backup.settings, "R2_ACCESS_KEY_ID", ""), \
                mock.patch.object(offsite_backup.settings, "R2_SECRET_ACCESS_KEY", ""):
            for command in (["restore_offsite", "--list"], ["restore_offsite", str(self.tmp / "x")], ["backup_offsite"]):
                with self.subTest(command=command), self.assertRaises(CommandError) as caught:
                    call_command(*command, stdout=io.StringIO())
                self.assertIn("R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY", str(caught.exception))

    def test_r2_refusal_is_one_line(self):
        from botocore.exceptions import ClientError
        error = ClientError({"Error": {"Code": "InvalidAccessKeyId", "Message": "The key is wrong"}}, "ListObjectsV2")
        self.r2.get_paginator = mock.Mock(side_effect=error)
        with mock.patch.object(offsite_backup, "r2_client", return_value=self.r2), \
                self.assertRaises(CommandError) as caught:
            call_command("restore_offsite", "--list", stdout=io.StringIO())
        self.assertEqual(str(caught.exception), "R2 refused the request (InvalidAccessKeyId): The key is wrong")

    def test_gpg_found_in_git_for_windows(self):
        fake_git = self.tmp / "Git" / "cmd" / "git.exe"
        gpg = self.tmp / "Git" / "usr" / "bin" / "gpg.exe"
        for path in (fake_git, gpg):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"")
        which = {"gpg": None, "git": str(fake_git)}
        with mock.patch.object(offsite_backup.shutil, "which", which.get), \
                mock.patch.object(offsite_backup, "_on_windows", return_value=True):
            self.assertEqual(offsite_backup.find_gpg(), str(gpg.resolve()))


class BackupStatusTests(TestCase):
    def setUp(self):
        patch = mock.patch.object(offsite_backup, "is_configured", return_value=True)
        patch.start()
        self.addCleanup(patch.stop)

    def finished(self, days_ago, ok=True):
        return OffsiteBackup.objects.create(ok=ok, finished_at=timezone.now() - timedelta(days=days_ago),
                                            error="" if ok else "BackupError: gpg failed")

    def test_problems(self):
        self.assertEqual(offsite_backup.status()["problem"], "No off-server backup has been made yet.")
        self.finished(3)
        self.assertEqual(offsite_backup.status()["problem"], "")
        OffsiteBackup.objects.update(finished_at=timezone.now() - timedelta(days=20))
        self.assertIn("20 days ago", offsite_backup.status()["problem"])

    def test_a_good_run_after_a_failure_clears_it(self):
        self.finished(2, ok=False)
        self.assertIn("failed", offsite_backup.status()["problem"])
        self.finished(1)
        self.assertEqual(offsite_backup.status()["problem"], "")


@override_settings(STORAGES=PLAIN_STORAGES)
class BackupPagesTests(TestCase):
    def setUp(self):
        log_in(self.client)

    def test_banner_only_when_set_up_and_something_is_wrong(self):
        self.assertNotContains(self.client.get("/activity/"), "off-server backup")
        with mock.patch.object(offsite_backup, "is_configured", return_value=True):
            self.assertContains(self.client.get("/activity/"), "No off-server backup has been made yet.")
            OffsiteBackup.objects.create(ok=True, finished_at=timezone.now(), size_bytes=50_000_000)
            page = self.client.get("/activity/")
            self.assertNotContains(page, "alert-warning mt-3")
            self.assertContains(self.client.get("/profile/"), "Last successful backup")
