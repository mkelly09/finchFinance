"""
Off-server backup (FF-09): an encrypted copy of the database and receipts, uploaded to Cloudflare R2.

    python manage.py backup_offsite     # run daily by a systemd timer; backs up when 14 days have passed
    python manage.py restore_offsite    # download, decrypt and unpack a backup (BACKUPS.md)

Each backup is one file, finchfinance-YYYYMMDD-HHMMSS.tar.gz.gpg: a tar.gz of db.sqlite3 (a consistent copy made
with SQLite's backup API, safe while the app is running), media/ and a README, encrypted with GnuPG using
BACKUP_PASSPHRASE. GnuPG is a standard tool, so a backup can be opened without this app:
    gpg --decrypt finchfinance-....tar.gz.gpg > backup.tar.gz
"""
import os
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from .models import OffsiteBackup

PREFIX = "finchfinance-"
SUFFIX = ".tar.gz.gpg"

README = """finchFinance backup made {when}.

db.sqlite3  the whole database; put it in the app folder as db.sqlite3 (or point SQLITE_PATH at it)
media/      receipts; put it in the app folder as media/ (or point MEDIA_ROOT at it)
Open it with the same code version or newer, then run: python manage.py migrate
"""


class BackupError(Exception):
    pass


SETTING_NAMES = ("BACKUP_PASSPHRASE", "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")


def missing_settings():
    return [name for name in SETTING_NAMES if not getattr(settings, name)]


def is_configured():
    return not missing_settings()


def check_settings():
    missing = missing_settings()
    if missing:
        raise BackupError("Not set (in .env, or in this terminal with $env:NAME=\"...\"): " + ", ".join(missing))


def _on_windows():
    return os.name == "nt"


def find_gpg():
    """gpg on the PATH, or on Windows the copy that comes with Git for Windows (often not on PyCharm's PATH)."""
    found = shutil.which("gpg")
    if found or not _on_windows():
        return found
    candidates = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "usr" / "bin" / "gpg.exe"]
    git = shutil.which("git")
    if git:  # ...\Git\cmd\git.exe -> ...\Git\usr\bin\gpg.exe
        candidates.insert(0, Path(git).resolve().parent.parent / "usr" / "bin" / "gpg.exe")
    return next((str(c) for c in candidates if c.is_file()), None)


def _plain_r2_errors(call, *args, **kwargs):
    """Run an R2 call, turning boto3's long errors into a one-line BackupError."""
    from botocore.exceptions import BotoCoreError, ClientError
    try:
        return call(*args, **kwargs)
    except ClientError as exc:
        error = exc.response.get("Error", {})
        raise BackupError(f"R2 refused the request ({error.get('Code', 'error')}): {error.get('Message', exc)}") from exc
    except BotoCoreError as exc:
        raise BackupError(f"Couldn't reach R2: {exc}") from exc


def r2_client():
    import boto3
    from botocore.config import Config
    return boto3.client(
        "s3",
        endpoint_url=f"https://{settings.R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=settings.R2_ACCESS_KEY_ID,
        aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
        region_name="auto",
        # Only send checksums when an operation needs them; S3-compatible stores don't all accept the newer defaults.
        config=Config(request_checksum_calculation="when_required", response_checksum_validation="when_required",
                      retries={"max_attempts": 5, "mode": "standard"}),
    )


# --- making and opening the file -------------------------------------------------------------

def make_archive(folder):
    """A tar.gz of a consistent database copy, media/ and a README, in `folder`."""
    folder = Path(folder)
    db_copy = folder / "db.sqlite3"
    source = sqlite3.connect(str(settings.DATABASES["default"]["NAME"]))
    target = sqlite3.connect(str(db_copy))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    readme = folder / "README.txt"
    readme.write_text(README.format(when=timezone.localtime().strftime("%Y-%m-%d %H:%M")), encoding="utf-8")
    archive = folder / "backup.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(db_copy, arcname="db.sqlite3")
        tar.add(readme, arcname="README.txt")
        media = Path(settings.MEDIA_ROOT)
        if media.is_dir():
            tar.add(media, arcname="media")
    db_copy.unlink()
    return archive


def _gpg(args, passphrase, folder):
    """Run gpg inside `folder`, where all its files are, using names relative to it: Git for Windows' gpg
    misreads Windows paths ("C:/..."), and on Linux this changes nothing."""
    gpg = find_gpg()
    if not gpg:
        raise BackupError("GnuPG (gpg) wasn't found. On Windows it comes with Git for Windows.")
    home = Path(folder) / "gnupg"  # a throwaway keyring folder: symmetric encryption needs no keys
    home.mkdir(exist_ok=True)
    os.chmod(home, 0o700)
    result = subprocess.run(
        [gpg, "--homedir", "gnupg", "--batch", "--yes", "--quiet", "--pinentry-mode", "loopback",
         "--passphrase-fd", "0", *args],
        input=passphrase.encode(), capture_output=True, timeout=600, cwd=str(folder))
    if result.returncode != 0:
        message = result.stderr.decode(errors="replace").strip()
        if "bad session key" in message.lower() or "bad passphrase" in message.lower():
            raise BackupError("Wrong passphrase: BACKUP_PASSPHRASE doesn't match the one the backup was made with.")
        raise BackupError("gpg failed: " + message[-500:])


def _same_folder(source, target):
    source, target = Path(source), Path(target)
    if source.parent.resolve() != target.parent.resolve():
        raise BackupError("gpg's input and output must be in the same folder.")
    return source.name, target.name, target.parent


def encrypt(source, target, passphrase):
    src, dst, folder = _same_folder(source, target)
    _gpg(["--symmetric", "--cipher-algo", "AES256", "--s2k-digest-algo", "SHA512", "--s2k-count", "65011712",
          "--output", dst, src], passphrase, folder)


def decrypt(source, target, passphrase):
    src, dst, folder = _same_folder(source, target)
    _gpg(["--decrypt", "--output", dst, src], passphrase, folder)


def unpack(archive, folder):
    with tarfile.open(archive, "r:gz") as tar:
        if hasattr(tarfile, "data_filter"):
            tar.extractall(folder, filter="data")
        else:  # pragma: no cover - Python without extraction filters
            tar.extractall(folder)


# --- running a backup ------------------------------------------------------------------------

def last_success():
    return OffsiteBackup.objects.filter(ok=True).first()


def is_due(now=None):
    last = last_success()
    now = now or timezone.now()
    return last is None or now - last.finished_at >= timedelta(days=settings.OFFSITE_BACKUP_EVERY_DAYS) - timedelta(hours=6)


def bucket_objects(client):
    """Every object in the bucket as {key: size in bytes}."""
    objects = {}
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=settings.R2_BUCKET):
        objects.update({o["Key"]: o["Size"] for o in page.get("Contents", [])})
    return objects


def _is_backup(key):
    return key.startswith(PREFIX) and key.endswith(SUFFIX)


def backup_keys(client):
    return sorted(k for k in bucket_objects(client) if _is_backup(k))  # names hold the time, so oldest first


def _delete(client, keys):
    if keys:  # deletes are free in R2
        client.delete_objects(Bucket=settings.R2_BUCKET, Delete={"Objects": [{"Key": k} for k in keys]})


def prune(client):
    """Delete all but the newest OFFSITE_BACKUP_KEEP backups. Returns the deleted keys."""
    old = backup_keys(client)[:-settings.OFFSITE_BACKUP_KEEP]
    _delete(client, old)
    return old


def make_room(client, new_size):
    """Keep the bucket under OFFSITE_BACKUP_MAX_BYTES (below R2's 10 GB free storage) once a backup of
    `new_size` bytes is added: delete the oldest backups if needed, and refuse if that isn't enough.
    Returns the deleted keys."""
    cap = settings.OFFSITE_BACKUP_MAX_BYTES
    gb = 1024 ** 3
    objects = bucket_objects(client)
    total = sum(objects.values())
    oldest_first = sorted(k for k in objects if _is_backup(k))
    others = total - sum(objects[k] for k in oldest_first)
    if new_size + others > cap:
        raise BackupError(
            f"Not uploaded: this backup ({new_size / gb:.2f} GB) would take the bucket past the "
            f"{cap / gb:.0f} GB cap, which keeps R2 free. Decide what to do before raising "
            f"OFFSITE_BACKUP_MAX_GB in .env.")
    deleted = []
    while oldest_first and total + new_size > cap:
        key = oldest_first.pop(0)
        total -= objects[key]
        deleted.append(key)
    _delete(client, deleted)
    return deleted


def run_backup(client=None):
    """Make, encrypt and upload one backup, recording the run. Raises BackupError on failure."""
    check_settings()
    run = OffsiteBackup.objects.create()
    try:
        client = client or r2_client()
        key = f"{PREFIX}{timezone.localtime(run.started_at):%Y%m%d-%H%M%S}{SUFFIX}"
        with tempfile.TemporaryDirectory(prefix="finch-backup-") as folder:
            archive = make_archive(folder)
            encrypted = Path(folder) / key
            encrypt(archive, encrypted, settings.BACKUP_PASSPHRASE)
            archive.unlink()
            size = encrypted.stat().st_size
            pruned = make_room(client, size)
            client.upload_file(str(encrypted), settings.R2_BUCKET, key)
        pruned += prune(client)
    except Exception as exc:
        run.error = f"{type(exc).__name__}: {exc}"[:2000]
        run.finished_at = timezone.now()
        run.save()
        raise BackupError(run.error) from exc
    run.ok = True
    run.object_key = key
    run.size_bytes = size
    run.finished_at = timezone.now()
    run.save()
    return run, pruned


def restore(folder, key=None, client=None):
    """Download a backup (the newest unless `key` is given), decrypt it and unpack it into `folder`."""
    check_settings()
    client = client or r2_client()
    if key is None:
        keys = _plain_r2_errors(backup_keys, client)
        if not keys:
            raise BackupError(f"No backups in the {settings.R2_BUCKET} bucket.")
        key = keys[-1]
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="finch-restore-") as work:
        encrypted = Path(work) / key
        _plain_r2_errors(client.download_file, settings.R2_BUCKET, key, str(encrypted))
        archive = Path(work) / "backup.tar.gz"
        decrypt(encrypted, archive, settings.BACKUP_PASSPHRASE)
        unpack(archive, folder)
    return key


# --- what the app shows ----------------------------------------------------------------------

def status(now=None):
    """None when the backup isn't set up; otherwise the last runs and a problem to warn about, if any."""
    if not is_configured():
        return None
    now = now or timezone.now()
    last_ok = last_success()
    last_run = OffsiteBackup.objects.exclude(finished_at=None).first()
    problem = ""
    if last_run and not last_run.ok:
        finished = timezone.localtime(last_run.finished_at)
        when = f"{finished:%b} {finished.day}"
        problem = f"The off-server backup failed on {when}: {last_run.error.splitlines()[0][:200]}"
    elif last_ok is None:
        problem = "No off-server backup has been made yet."
    else:
        days = (now - last_ok.finished_at).days
        if days > settings.OFFSITE_BACKUP_EVERY_DAYS + 2:
            problem = f"The last off-server backup was {days} days ago; one should run every {settings.OFFSITE_BACKUP_EVERY_DAYS} days."
    return {"last_ok": last_ok, "last_run": last_run, "problem": problem,
            "recent": list(OffsiteBackup.objects.all()[:5])}
