# finchFinance Roadmap

> **Source of truth for planning.** Ideas, bugs and priorities are discussed in the Claude project, then
> recorded here. Coding sessions (PyCharm / Claude Code) read this file to know what to work on and
> update it when something ships. Keep entries short; link commits or PRs when done.
>
> Last updated: 2026-12-20 (first draft, built from the repo at `4327af1` and the Notion project page + task list).

---

## 1. What the app is

A self-hosted Django personal/household finance tracker for Mike and Jenna. It does monthly
budgeting by category, tracks bank/credit balances, manages "withholding" buckets (money set aside
for future bills, taxes, savings), runs a monthly close with snapshots, tracks net worth, and handles
rental property accounting through to an accountant-ready CRA tax export.

**Stack:** Django (requirements pin `>=4.2,<5.0`), SQLite, Bootstrap/vanilla JS templates, Gunicorn +
Nginx + Whitenoise, passkey (WebAuthn) login, PWA manifest for phone use.

**Where it runs:** Ubuntu 22.04 VM (bhyve) on the home TrueNAS box, app at `/opt/finchfinance`,
Gunicorn as a systemd service behind Nginx. Deploy by SSHing in and running `sudo /opt/finchfinance/deploy.sh`.
`pull_prod.sh` copies the prod SQLite DB and media down to the dev machine. Cloudflare Tunnel is the
path for access outside the home network (see Notion page for VM/network notes; credentials are not kept here).

**Code layout:** almost everything lives in the `home` app: `models.py` (~1.7k lines, 30 models),
`views.py` (~7k lines, ~50 views), one template per page, `allocation.py` (rental expense split engine),
and a few management commands.

## 2. What's built

| Area | What exists | Main views/URLs |
|---|---|---|
| Budget dashboard | Category targets vs spending, progress bars, withholding bucket balances, monthly health card | `/` (`category_progress`) |
| Activity | Add/edit/delete expenses, income, transfers, balance adjustments; receipt uploads; redirect back with prefilled form + highlighted row | `/activity/` (`dashboard`) and `*/edit/` routes |
| Categories | Expense, income and withholding categories; archiving; pinned income/withholding categories on profile | `/categories/` |
| Accounts | Bank/credit accounts, balance history, manual balance adjustments | `/bank-accounts/`, `/accounts/<id>/` |
| CSV import | TD chequing / TD Aeroplan Visa CSV import with vendor-to-category rules, transfer detection, review table, import batches, unassigned-transaction cleanup | `/import-transactions/`, `/unassigned-transactions/` |
| Withholdings | Bucket balances derived from transfers and bucket-funded expenses, bucket-to-bucket transfers, per-bucket detail | `/withholdings/` |
| Month-end close | 5-step wizard (select month, review summary, account snapshots, net worth, confirm). Saves `MonthEndClose`, account/category/withholding/income snapshots, gross net worth + per-property snapshots, and a zipped backup | `/month-end-close/` |
| Month forecast | Ephemeral "what if" worksheet for the current month, actual-to-date vs estimate | `/month-forecast/` |
| Net worth | Live net worth, history from close snapshots, 1M/3M/6M/YTD/1Y trend tiles, per-property mortgage paydown and equity charts | `/net-worth/` |
| Rental properties | Properties, units, mortgages (amortization, historical balance by year), CRA expense categories, three-way allocation rules (business / personal / rental), tax summary, CRA category drilldown, ZIP/Excel export with receipts | `/rental-properties/...` |
| Auth & profile | Login required everywhere, passkeys, user profile | `/profile/`, `/webauthn/...` |
| Mobile | Responsive tables, PWA install, camera capture for receipts | |

## 3. In progress

### Month-end close (mostly done; finish the edges)
The wizard and snapshots are working and in use (closes exist for Jan and Feb 2026 in `backups/`).
`MONTH_END_CLOSE_IMPLEMENTATION.md` is the original plan and is now partly out of date. Remaining:

- [ ] **Enforce the lock.** `is_locked` is set on close, but the edit/delete views (`expense_edit`,
      `income_edit`, `transfer_edit`, `balance_adjustment_edit`, import) don't check it, so closed months can still change.
- [ ] **Reopen flow.** `reopened_at / reopened_by / reopen_reason` exist on the model but there's no
      UI or route; reopening is admin-only today.
- [ ] **Reconciliation step.** Compare expected vs actual account balances and flag differences before closing.
- [ ] **Month-end report.** PDF/printable summary of a closed month; year-over-year comparisons.
- [ ] Retire or rewrite `MONTH_END_CLOSE_IMPLEMENTATION.md` once the above is done.

## 4. Known bugs and rough edges

From Notion (open tasks):
- [ ] **Import transactions formatting** needs fixing (Notion: "Fix the formatting in import transactions").
- [ ] **Editing withholding bucket targets** doesn't work (Notion). Note: commit `9b1e336` fixed the bucket edit modal; confirm whether targets specifically are still broken.

Found reading the code:
- [ ] **Financial data committed to git:** `backups/` and `import_statements/` aren't in `.gitignore`, so
      DB backups (`backups/*.zip`, `backups/archive/*.json`) and raw bank statements
      (`import_statements/*.csv`) are in the repo. Add both to `.gitignore`, `git rm --cached` those files,
      and consider whether history needs scrubbing (the repo is private, so this is hygiene, not an emergency).
- [ ] **Hardcoded household specifics** in views (~66 references to specific properties/people in `views.py`):
      vendor-to-category rules, a fixed $4,000/month expected transfer from Jenna's account looked up by account
      name, Foxview/Arnprior-specific import cleanup. Move these into data (rules table, profile settings) so
      renaming an account or property doesn't silently break things.
- [ ] **`update_expense` is `@csrf_exempt`** — remove the exemption and send the CSRF token from the JS.
- [ ] **Settings defaults are unsafe if `.env` is missing:** `DEBUG` defaults to `True` and `SECRET_KEY`
      has a committed fallback. Default `DEBUG=False` and fail loudly without a secret key in prod.
- [ ] **Django version mismatch:** requirements pin `<5.0` but the Notion notes say 5.x. Confirm what prod runs and pin it.
- [ ] **Duplicate `CategoryForm`** class defined twice in `views.py`; forms also partly live in `views.py` instead of `forms.py`.
- [ ] **No tests.** `home/tests.py` is empty; `home/test.py` is a stray code fragment. Money math (allocation,
      withholding balances, close totals) has had several "two pages disagree" bugs and is the best place to start.
- [ ] **One-off scripts at repo root** (`importJanuary.py`, `check_balance.py`) and one-off management commands
      (`import_january_expenses`, `importRemainingMonths`) — archive or delete.
- [ ] **Prod VM IP changes on reboot** (Notion). Set a DHCP reservation or static IP; this also caused a Cloudflare 1033 outage via a netplan interface mismatch.

## 5. Proposed next features

Roughly in priority order. Move items up/down here as decisions are made.

1. **Activity page filtering** — by account, category, date range, amount, text (Notion, not started).
2. **Withholding target editing** — fix the bug above, then show progress toward each bucket's target.
3. **Retirement tracking** — RRSP/TFSA/investment accounts, contributions vs room, projected balance (Notion, not started). Feeds `investment_assets` on net worth snapshots.
4. **Remote access via Cloudflare Tunnel** — finish setup so the PWA works away from home (prereq: stable VM networking).
5. **Automated off-box backups** — nightly SQLite + media copy to the TrueNAS pool or cloud, not just month-end zips.
6. **Category history drill-down** — 3-month (or 12-month) trend per category (from README "planned").
7. **Smarter auto-categorization** — learn vendor → category from past edits instead of hardcoded rules (README "planned").
8. **Savings goals and long-term forecasting** — goals with target dates, multi-month cash flow projection (README "planned").
9. **Structural cleanup** — split `views.py` by area (activity, imports, withholdings, rentals, month-end, net worth) once tests exist.

## 6. Recently done

- 2026-09 Three-way mixed-use expense allocation for Foxview; single allocation engine (`4327af1`)
- 2026-08 Gross property value + mortgage liability on net worth; per-property snapshots (`c52b641`)
- 2026-07 Dashboard withholding balances now match Withholdings page (`aafed1c`)
- 2026-07 CSV import review table readability; large-import submit fix (`250807f`)
- Earlier (Notion "Done"): phone access/PWA, account balance tracking over time, rental tax export with receipts,
  DB/code backup, transfer transaction type, mortgage details, pure withholding transactions, nav bar fixes, month selector fix.

---

## How to use this file

- **Planning (Claude project):** add ideas to section 5, bugs to section 4, with a line of context.
- **Coding (Claude Code):** before starting, find the item here. When it ships, tick it, move it to
  "Recently done" with the commit hash, and update section 2 if the feature set changed.
- Notion's old finchFinance task list predates this file and is kept there as history. Notion now shows a
  read-only mirror of this file, refreshed daily; new ideas from the Notion Inbox arrive here by PR. See `WORKFLOW.md`.
