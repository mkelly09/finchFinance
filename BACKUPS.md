# Off-server backups (FF-09)

Every two weeks the server makes one encrypted copy of the whole database and all receipts and uploads it to
Cloudflare R2. The last 26 copies (one year) are kept. The app shows the last good backup on the Profile page and
a yellow warning on every page if a backup fails or is more than 16 days old.

- **What's in a backup:** `db.sqlite3` (a consistent copy, safe to take while the app runs), `media/` (receipts) and a
  README, packed as `finchfinance-YYYYMMDD-HHMMSS.tar.gz.gpg`.
- **Encryption:** GnuPG (AES-256) with the passphrase in `BACKUP_PASSPHRASE`. **Without the passphrase no backup can
  be opened**, so it must also be in the password manager.
- **Schedule:** a systemd timer runs `manage.py backup_offsite` every night at about 3:30. The command only makes a
  backup when 14 days have passed since the last good one, so a failed night is retried the next night.
- **Staying free:** R2 has no spending cap, so the command keeps the bucket under 8 GB (R2's free storage is 10 GB):
  it deletes the oldest backups to make room, and if one backup still won't fit it uploads nothing and the app
  shows the warning. Then decide what to do; raising `OFFSITE_BACKUP_MAX_GB` in `.env` is the only way past it.
  Uploads and listings are about 20 operations a month (1 million are free), deletes and downloads out are free.

## One-time setup

### 1. Cloudflare R2
1. In the Cloudflare dashboard open **R2 Object Storage** (the first time, it asks to enable R2; the first 10 GB are free).
2. **Create bucket**, name `finchfinance-backups`, location Automatic, default storage class **Standard**
   (not Infrequent Access: the free tier doesn't cover it, and it charges for reads).
3. Back on the R2 page, note the **Account ID**.
4. **Manage API tokens → Create API token**: permission **Object Read & Write**, applied to the
   `finchfinance-backups` bucket only. Copy the **Access Key ID** and **Secret Access Key** (shown once).
   If a charge ever appears that you don't expect, delete this token: it stops all use of the bucket.
5. **Manage Account → Billing → Billable Usage → budget alerts**: create one at **$0.01**, so Cloudflare emails you
   as soon as any usage-based charge appears. (Alerts don't stop anything; the 8 GB cap above does.)

### 2. Passphrase
In the password manager, generate a 32-character password of **letters and digits only** and save it as
"finchFinance backup passphrase".

### 3. The server
Add to `/opt/finchfinance/.env` (`sudo nano /opt/finchfinance/.env`):
```
BACKUP_PASSPHRASE=the-passphrase
R2_ACCOUNT_ID=...
R2_ACCESS_KEY_ID=...
R2_SECRET_ACCESS_KEY=...
R2_BUCKET=finchfinance-backups
```
Deploy as usual (`sudo /opt/finchfinance/deploy.sh`), then install the timer. The `sed` line makes the backup
run as the same user as the app:
```
cd /opt/finchfinance
sudo cp deploy/finchfinance-backup.service deploy/finchfinance-backup.timer /etc/systemd/system/
sudo sed -i "s/^User=.*/User=$(systemctl show -p User --value finchfinance)/" /etc/systemd/system/finchfinance-backup.service
sudo systemctl daemon-reload
sudo systemctl enable --now finchfinance-backup.timer
```
Make the first backup now and check it worked:
```
sudo systemctl start finchfinance-backup.service
sudo journalctl -u finchfinance-backup -n 20 --no-pager
```
The last line should say `Uploaded finchfinance-....tar.gz.gpg`. The Profile page then shows the date.

## Restore test (do once now, then once a year)

On the PC, in PyCharm's terminal (PowerShell), with the keys and passphrase typed for this window only:
```
$env:BACKUP_PASSPHRASE="the-passphrase"; $env:R2_ACCOUNT_ID="..."; $env:R2_ACCESS_KEY_ID="..."; $env:R2_SECRET_ACCESS_KEY="..."
python manage.py restore_offsite --list
python manage.py restore_offsite C:\finch-restore
```
Open it in a separate copy of the app on port 8001, without touching the normal local database:
```
$env:SQLITE_PATH="C:\finch-restore\db.sqlite3"; $env:MEDIA_ROOT="C:\finch-restore\media"
python manage.py migrate
python manage.py runserver 8001
```
Browse to http://127.0.0.1:8001, check recent transactions and open a receipt. Then close that terminal window
(the settings above go with it) and delete `C:\finch-restore`.

## Restoring for real (the server is lost)

1. Set up a new server with the app (same or newer code), and its `.env` including the five settings above.
2. `python manage.py restore_offsite /tmp/restore`, then stop the app, copy `/tmp/restore/db.sqlite3` to
   `/opt/finchfinance/db.sqlite3` and `/tmp/restore/media` to `/opt/finchfinance/media`, give them to the app's user,
   run `python manage.py migrate` and start the app.

**Without the app:** download the newest file from the bucket in the Cloudflare dashboard, then
`gpg --decrypt finchfinance-....tar.gz.gpg > backup.tar.gz` (it asks for the passphrase) and
`tar -xzf backup.tar.gz`. On Windows, `gpg` and `tar` come with Git for Windows.

## Second copy
Once a month, by hand: download the newest backup from the R2 bucket in the Cloudflare dashboard and copy it to the
USB drive from the personal laptop. It stays encrypted; the same passphrase opens it.
