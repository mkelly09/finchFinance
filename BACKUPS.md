# Off-server backups (FF-09)

Every two weeks the server makes one encrypted copy of the whole database and all receipts and uploads it to
Cloudflare R2. The last 26 copies (one year) are kept. The app shows the last good backup on the Profile page and
a yellow warning on every page if a backup fails, is more than 16 days old, or hit the size cap.

- **What's in a backup:** `db.sqlite3` (a consistent copy, safe to take while the app runs), `media/` (receipts) and a
  README, packed as `finchfinance-YYYYMMDD-HHMMSS.tar.gz.gpg`.
- **Encryption:** GnuPG (AES-256) with the passphrase in `BACKUP_PASSPHRASE`. **Without the passphrase no backup can
  be opened**, so it must also be in Apple Passwords (step 6).
- **Schedule:** a systemd timer runs `manage.py backup_offsite` every night at about 3:30 server time (UTC), i.e.
  10:30 pm in Toronto. The command only makes a
  backup when 14 days have passed since the last good one, so a failed night is retried the next night.

## Keeping it free

R2's free tier each month is 10 GB of storage, 1 million Class A operations (uploads, listings) and 10 million
Class B operations (reads). Downloads out of R2 and deletes are free. **Cloudflare has no spending cap for R2**, so
these guards do the job:

| Guard | What it does | Set up in |
|---|---|---|
| 8 GB size cap in the app | Before each upload the bucket is added up. The oldest backups are deleted to make room; if a backup still won't fit, nothing is uploaded and the app shows a warning. Only raising `OFFSITE_BACKUP_MAX_GB` in `.env` gets past it. | Built in |
| Few operations | About 20 Class A operations a month (two uploads and listings); the nightly check reads the app's own database, not R2. | Built in |
| Standard storage class | Infrequent Access isn't in the free tier and charges for reads. | Step 2 |
| No public access | Nobody else can read from the bucket, so nobody else can run up read operations. | Step 2 |
| A token for this bucket only | The server's key can't create buckets or touch anything else in the account. | Step 3 |
| $0.01 budget alert | Cloudflare emails you as soon as any usage-based charge appears (it warns, it doesn't stop anything). | Step 4 |

Expected use: 26 copies × about 50 MB ≈ 1.3 GB, so about 13% of the free storage.

## One-time setup

Work through these in order. Steps 1 to 5 are in the Cloudflare dashboard (dash.cloudflare.com).

### 1. Turn on R2
1. In the left menu open **R2 Object Storage**.
2. The first time, Cloudflare asks you to enable R2 and add a payment method. It's needed even though this stays in
   the free tier.
3. Under **Manage Account → Billing**, check that the **billing email** is an address you read: charges and
   alerts go there.

### 2. Create the bucket
1. **R2 Object Storage → Create bucket**.
2. Name: `finchfinance-backups`.
3. Location: **Automatic**. Leave any jurisdiction setting at its default (the app uses the standard endpoint).
4. Default storage class: **Standard**.
5. **Create bucket**.
6. Open the bucket's **Settings** and check that **Public access** is off: the **Public Development URL** (r2.dev)
   is disabled and there are no **Custom Domains**. New buckets start this way; leave them so.

### 3. Create the API key for the server
1. **R2 Object Storage → Overview**. Under **Account Details**, copy the **Account ID** into a note.
2. Next to **API Tokens** select **Manage**, then **Create Account API token**.
3. Name: `finchfinance-backup-server`.
4. Permissions: **Object Read & Write**.
5. Bucket scope: **Apply to specific buckets only** → `finchfinance-backups`.
6. TTL (expiry): **Forever**. An expiring key would stop the backups; the app would show the warning when it did.
7. **Create Account API token**. Copy the **Access Key ID** and the **Secret Access Key** now: the secret is shown
   only once.
8. Keep the three values somewhere temporary (e.g. Notepad, unsaved) until step 6 puts them in Apple Passwords.

### 4. Budget alert
1. **Manage Account → Billing → Billable Usage → Create budget alert**.
2. Alert name: `Any usage charge`. Budget threshold (USD): **0.01**. Email recipients: your email.
3. **Save**. If Cloudflare already made a default **$10** alert, keep it as a second net.

The alert covers all of the account's usage-based products together, so it also catches anything else in the
account starting to cost money.

### 5. If the alert ever fires
1. **Manage Account → Billing → Billable Usage** shows which product is charging.
2. If it's R2 and you didn't expect it, open **R2 Object Storage → Overview → API Tokens → Manage** and delete
   `finchfinance-backup-server`. That stops all use of the bucket at once (the app then shows a backup warning).
3. Check the bucket's size and files, then make a new token (step 3) and put it in the server's `.env` (step 7).

### 6. Apple Passwords: the passphrase and the R2 key
Apple Passwords keeps passwords in iCloud Keychain, so they're on your iPhone and in iCloud, not just on this PC.
That matters: the backup passphrase is needed exactly when the server or the PC is gone.

**a. Check iCloud sync is on** (iPhone): **Settings → [your name] → iCloud → Passwords** (on some versions
"Passwords and Keychain") → on. This is what keeps a copy off the phone.

**b. Make the backup passphrase** on the PC, in PyCharm's terminal (it prints 32 random letters and digits):
```
python -c "import secrets, string; print(''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(32)))"
```

**c. Save the passphrase** (iPhone):
1. Open the **Passwords** app (the key icon). Unlock it with Face ID or your passcode.
2. Tap **+** (New Password).
3. **Website or Label:** `finchFinance backup passphrase`
4. **User Name:** `finchfinance`
5. **Password:** the 32 characters from b. Type them carefully, then compare with the PC character by character.
6. **Notes:** `Opens the R2 backups (BACKUPS.md). Without it no backup can be opened. Also in .env as BACKUP_PASSPHRASE.`
7. Tap **Save**.

**d. Save the R2 key** the same way, as a second entry:
1. **Website or Label:** `finchFinance R2 backup key`
2. **User Name:** the **Access Key ID**
3. **Password:** the **Secret Access Key**
4. **Notes:** `Account ID: <the Account ID>. Bucket: finchfinance-backups. Token name: finchfinance-backup-server.`
5. Tap **Save**.

Typing long values on the phone is error-prone. If you'd rather copy and paste on the PC, install **iCloud for
Windows** from the Microsoft Store, sign in, turn on **Passwords**, and use the **iCloud Passwords** app it adds
to make the same two entries.

**e. Optional paper copy of the passphrase:** written down and kept with important papers. If iCloud were ever
lost, this is the only other way into the backups.

Keep Notepad open until step 7 is done (you'll paste from it), then close it **without saving**. If you did save
it as a file, delete the file and empty the Recycle Bin: the secret key shouldn't sit on the PC in plain text.

### 7. The server
1. Deploy the FF-09 code as usual (`sudo /opt/finchfinance/deploy.sh`). It installs `boto3` and adds one table.
2. Add these lines to the server's settings (`sudo nano /opt/finchfinance/.env`), using the values from steps 3 and 6:
   ```
   BACKUP_PASSPHRASE=the-passphrase
   R2_ACCOUNT_ID=...
   R2_ACCESS_KEY_ID=...
   R2_SECRET_ACCESS_KEY=...
   R2_BUCKET=finchfinance-backups
   ```
3. Restart the app so it sees them: `sudo systemctl restart finchfinance`. The app now shows a yellow "No off-server
   backup has been made yet" until step 5 below.
4. Install the nightly timer. The `sed` line makes the backup run as the same user as the app:
   ```
   cd /opt/finchfinance
   sudo cp deploy/finchfinance-backup.service deploy/finchfinance-backup.timer /etc/systemd/system/
   sudo sed -i "s/^User=.*/User=$(systemctl show -p User --value finchfinance)/" /etc/systemd/system/finchfinance-backup.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now finchfinance-backup.timer
   ```
5. Make the first backup now and check it worked:
   ```
   sudo systemctl start finchfinance-backup.service
   sudo journalctl -u finchfinance-backup -n 20 --no-pager
   ```
   The last line should say `Uploaded finchfinance-....tar.gz.gpg (... MB)`. The yellow warning goes away and the
   Profile page shows the date. In Cloudflare, the bucket now holds one file.
6. Check the timer is scheduled: `systemctl list-timers finchfinance-backup.timer` shows the next run.

### 8. Restore test (now, then once a year)
See "Restore test" below.

### 9. A few days later
Open **Manage Account → Billing → Billable Usage** and check that R2 shows no charges.

## Restore test

On the PC, in PyCharm's terminal (PowerShell), with the key and passphrase typed for this window only:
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
USB drive from the personal laptop. It stays encrypted; the same passphrase opens it. Downloads out of R2 are free.
