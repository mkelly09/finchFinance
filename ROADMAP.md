# finchFinance Roadmap

> **Source of truth for planning.** Ideas, bugs and priorities are discussed in the Claude project, then
> recorded here. Coding sessions (PyCharm / Claude Code) read this file to know what to work on and
> update it when something ships. Keep entries short; link commits or PRs when done.
>
> Last updated: 2026-12-22 (FF-06 to FF-09 and FF-40 done; added FF-39, FF-41 to FF-45).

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
`pull_prod.sh` copies the prod SQLite DB and media down to the dev machine. **Live on the internet at
finchfinance.ca through a Cloudflare Tunnel** (see Notion page for VM/network notes; credentials are not kept here).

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
| Import | TD chequing / TD Aeroplan Visa CSV import, or pasted screenshots of bank ledgers across several accounts read by Claude Haiku (also a tab on Activity; hidden without `ANTHROPIC_API_KEY`); vendor-to-category rules, transfer detection, review table with Pending / Already entered badges, import batches, unassigned-transaction cleanup | `/import-transactions/`, `/unassigned-transactions/` |
| Withholdings | Bucket balances derived from transfers and bucket-funded expenses, bucket-to-bucket transfers, per-bucket detail | `/withholdings/` |
| Month-end close | 5-step wizard (select month, review summary, account snapshots, net worth, confirm); closed months are locked and can be reopened. Saves `MonthEndClose`, account/category/withholding/income snapshots, gross net worth + per-property snapshots, and a zipped backup | `/month-end-close/` |
| Month forecast | Ephemeral "what if" worksheet for the current month, actual-to-date vs estimate | `/month-forecast/` |
| Net worth | Live net worth, history from close snapshots, 1M/3M/6M/YTD/1Y trend tiles, per-property mortgage paydown and equity charts | `/net-worth/` |
| Rental properties | Properties, units, mortgages (amortization, historical balance by year), CRA expense categories, three-way allocation rules (business / personal / rental), tax summary, CRA category drilldown, ZIP/Excel export with receipts | `/rental-properties/...` |
| Auth & profile | Login required everywhere, passkeys, user profile | `/profile/`, `/webauthn/...` |
| Mobile | Responsive tables, PWA install, camera capture for receipts | |
| Backups | Month-end zips (`BACKUP_DIR`); encrypted off-server copy to Cloudflare R2 every two weeks, last 26 kept, status on Profile and a warning banner (`BACKUPS.md`) | `manage.py backup_offsite`, `restore_offsite` |
| Tests | `home/tests/`, one file per area, with `factories.py` for test data; GitHub runs them on every PR | `python manage.py test home` |

## 3. Plan: Now, Next, UI day, Later

Work goes top to bottom. Each item is one Claude Code session and one PR, with an ID to use in
branch names and commit messages (e.g. `ff-03-balance-edits`). Pick the top unticked item in
**Now**; when Now is empty, promote the top of **Next**. Phase order: make it safe (it is live on the
internet), make the numbers trustworthy, cut manual work, then add insight. Full reasoning is in the
review doc (2026-12-20) linked from the Claude project. **UI day** is separate: see its section.

### Now: safe and trustworthy

- [ ] **FF-10 Dev/ops quality of life.** *(Ops)* `pull_prod.sh <vm-ip>` takes the IP as an argument and backs up the
  local `db.sqlite3` with a timestamp first; DHCP reservation for the VM (outside the repo).
- [ ] **FF-35 Account ledger disagrees with the live balance.** *(Bug)* The running balance on `/accounts/<id>/` starts from the
  Feb 2026 snapshot and counts recorded transactions only, so it misses balances typed in by hand before FF-03. It also
  lists both a split transfer and its parts. Re-base it on a bank-verified balance per account.
- [ ] **FF-36 January close leaves out Foxview.** *(Bug)* Foxview's mortgage started Jan 30 but the app treats it as owned
  from Feb 1, so the Jan 2026 net worth snapshot skips it and the history shows a +$348,537 jump into February (really
  about +$47K once Foxview counts from Jan 30). Count Foxview from Jan 30 and rebuild the January snapshot (TFSA/RRSP
  also need moving from Liquid to Investments there). Also fix the Mar, Apr, Jun and Jul snapshots, whose property
  totals are about $1,150 too high (e.g. $1,626,151.81 instead of $1,625,000).
- [ ] **FF-41 Saved month-end close leaves out Jenna's transfers.** *(Bug)* Step 2 of the close (the summary) counts
  transfers from "Jenna (EXT)" as income, like the Dashboard, but step 5 recomputes the totals without them, so the
  saved `MonthEndClose` income and net savings are lower than what the summary showed. Compute the totals once and use
  them in both steps; decide whether to correct past closes. Found while writing FF-06's month-end tests.

### Next: correct numbers, less typing

- [ ] **FF-39 Set the CRA split by hand on one expense.** *(Feature)* Today a split can only be set per budget category,
  CRA category or property. Let one expense carry its own business / personal / rental split that beats every rule.
  *Fields:* on `Expense`, nullable `split_business_pct` and `split_rental_pct`, both percent of the **whole** expense
  (not "of the remainder" like the rules); personal is whatever is left. Both blank = use the rules, as now. Both must
  be set together, 0 to 100, adding to 100 at most. Test for "set" with `is not None`: 0 is a real value here.
  *Engine:* in `allocation.py`, `RuleLookup.resolve` checks the expense's own split first and returns a rule-like object
  labelled "Set by hand", so the tax summary, CRA drilldown, Excel/ZIP export and properties page all follow.
  `compute_property_allocation` groups its breakdown by budget category and shows the first expense's rule for the whole
  group, so give hand-set expenses their own line. Properties without rules (Arnprior) hide the business column; show
  it when any expense has a business share. In the export, mark hand-set rows and add the new step to the
  "finest matching rule wins" note.
  *Screens:* a "CRA split" control on the Activity add form, the edit pop-ups (Activity, category, bucket and CRA
  drilldown pages) and the full edit page. Shown once a rental unit and CRA category are picked: "Use rule (0/50/50)" or
  "Set by hand" with three percentages and the dollar amounts beside them. Editable in closed months, like other tax tags.
  *Replaces* `rental_business_use_pct`: it can't hold a business share, is ignored on any property with rules (Foxview),
  is only on the full edit page, and saving from the Activity or category pop-up erases it. Every value in the Dec 2026
  local data is 100% on Arnprior, the same as the default. Migrate: on properties without rules, carry a value other
  than 100 over as business 0 / rental that value; list ignored values on properties with rules but don't apply them;
  then remove the field.
  *Example:* septic pump-out, $678. Jenna's business already claimed half, so finch gets only the $339 house share, set
  to 0/50/50 = $0 business, $169.50 personal, $169.50 rental. (Foxview's Maintenance & repairs rule already gives this
  result.) Had the full $678 been entered: 50/25/25 = $339 / $169.50 / $169.50.
  *Done when:* tests cover both examples; a 0/0/100 expense (e.g. blinds for the Foxview rental) in the same category as
  a rule-split one, with matching totals on all four pages; clearing back to the rule; and an edit from each pop-up
  keeping the split.
- [ ] **FF-12 Track the TD Visa as a credit card.** *(Feature)* Account type Credit card, balance tracking on, card payments
  (`TFR-TO C/C`, currently skipped by import) recorded as transfers, card debt on net worth.
  *Watch out:* net worth (live and month-end close) puts every non-retirement account in Liquid, credit cards included,
  and then counts card debt again as a liability. Leave credit cards out of Liquid so the card isn't counted twice.
- [ ] **FF-13 Split Wealthsimple Cash into the new savings accounts.** *(Feature)* Mike moved the Wedding bucket
  ($43,032.76) to **Wealthsimple TFSA Savings** and the rest ($53,514.79) to **Wealthsimple Savings**, so WS Cash
  is now about empty. Add both accounts (withholding accounts, balance tracking on), record the two moves as
  transfers, and point each bucket at its new account (Wedding → TFSA Savings, all other WS Cash buckets → WS Savings).
  *Design point:* bucket balances are derived from transfers to and from the bucket's own account, so simply changing
  a bucket's account drops its history. Either let a bucket follow its money across accounts (count tagged transfers
  between two withholding accounts as a move, not a contribution or payout) or close out the old account's buckets
  with tagged transfers. *Done when:* every bucket shows the same balance as before the move, and the two new
  accounts' bucket totals match their real balances.
- [ ] **FF-14 One shared bucket-balance function.** *(Bug)* Retire the legacy WithholdingTransaction ledger; fix the
  Bank Accounts "unallocated" column and `WithholdingCategory.balance`, which still read it.
- [ ] **FF-15 Vendor aliases (fix vendor spellings).** *(Feature)* Vendor table with aliases so "NOTION LABS",
  "NOTION AWTTHJW" and "Notion" are one vendor; normalise on import and add; one-time merge of existing names (Notion).
- [ ] **FF-16 Learn category rules from edits.** *(Feature)* When a category is changed during import review, save a
  vendor→category rule; replace the hardcoded `EXPLICIT_EXPENSE_KEYWORD_CATEGORY_NAMES` and rent bands with
  that table (Notion). Builds on FF-15.
- [ ] **FF-17 One-click bucket funding.** *(Feature)* "Fund buckets" screen: every bucket with its monthly target, tick and
  adjust, create all transfers at once; mirror in Wealthsimple (Notion).
- [ ] **FF-18 Month-end cash plan (replaces Forecast).** *(Feature)* The Forecast tab goes unused; Mike runs this
  spreadsheet instead (screenshots shared 2026-12-20). Rebuild it in the app, one page per month, saved:
  1. **Cash now:** TD chequing balance (from tracking).
  2. **Still coming in this month:** each expected inflow not yet received (both rents, pay 1 and pay 2, business
     reimbursements, trip reimbursements), editable, ticked off automatically when the income lands.
  3. **Still going out:** remaining spend per budget category (limit minus spent so far: groceries, gas,
     restaurants, bills), the credit card full balance, one-offs added by hand (e.g. Christmas gifts), and the
     next month's first-of-month items that hit chequing early (Arnprior mortgage interest and principal, property
     tax and rental income tax set-asides).
  4. **Bucket funding:** each bucket's monthly target (RRSP, TFSA, Vacation, Jazz Dog, Big Expense, Foxview Winter
     Utils, Baby Fund…), ticked when the transfer is made.
  5. **Result:** delta = cash now + inflows − outflows − bucket funding; **gap to buffer** = delta − buffer
     (buffer $8,500, a setting); savings target ($6,000, a setting) and how much of the gap is left to place, with a
     one-click "send to bucket" for the surplus.
  Lines tick off as matching transactions arrive, like the spreadsheet's "x" and green cells. Reuse the
  `ForecastWorksheet` table for saved state; delete the old worksheet UI. *Works best after:* FF-12 (card balance),
  FF-17 (bucket funding), FF-25 (expected items); a first version can use typed amounts for those.
- [ ] **FF-37 Net worth page says the same thing everywhere.** *(Bug)* The live section counts the TFSA as Liquid, the history
  table counts it as Investments (same label, $103K apart); pick one meaning. Show a "valued <date>" label next to each
  property's market value (Mike revalues roughly every 5 years) and remove the FF-11 "over a year old" revaluation
  prompt. Record account balances in the month-end close as of month-end, not on the day the close is run (closes
  happen up to two weeks into the next month). Show the asset-allocation pie by equity as well as gross value.
- [ ] **FF-27 Net worth explained** *(Insight)* (moved up from Later)**:** each month's change split into cash saved, investment
  contributions, market return, mortgage principal and property value (e.g. Nov 2026: +$16,001 = +$7,983 cash,
  +$4,500 investments, +$3,518 principal). One investment-update form at month end, since the RRSP/TFSA balances only
  move with contributions now (Sunlife and Manulife unchanged Oct to Nov, WS RRSP exactly +$1,000 a month).
- [ ] **FF-19 Import hygiene.** *(Data safety)* `transaction.atomic` around import save, decode CSV up front,
  duplicate match on date + amount + account with a confirm step; CIBC joint parser; multi-file upload.
  (FF-38 already added the "Already entered" marking in the review table and stopped identical rows in one file
  being dropped; the save step's own duplicate check is still exact date + vendor + amount + category.)
- [ ] **FF-20 Month-end checklist step.** *(Feature)* Before closing: possible duplicates, Misc items over $100,
  rental expenses without receipts, accounts not reconciled, reimbursements outstanding.
- [ ] **FF-21 Real savings figure.** *(Insight)* Dashboard + close show income minus true spending (excluding mortgage
  principal and bucket-funded bills), $ and %, 12-month trend. The current net savings was negative 8 of 11 months.

### UI day: one coding day for the look and feel

Screen changes picked from the December 2026 UI review. Mike plans to do most of them together in one day, so they sit
outside the Now, Next, Later order: start this section when he says it's UI day. Work top to bottom on one branch
(`ui-day`), one commit per item so any item can be undone alone, then one PR for the day. Move whatever doesn't fit
to the next UI day. **Before coding, read `docs/ui/STYLE.md` and open the item's mock-up:** the text below says what each
item does, the mock-up says how it looks.

- [ ] **FF-44 Bucket bars show progress to the total goal, in honest colours.** *(UI)* On the Buckets page
  (`withholding_overview.html`) any deposit this month fills the bar and turns it red: the `widthratio` arguments are in
  the wrong order and it returns text, so every comparison falls through. Work the percentages out in the view instead.
  *Bar:* `derived_balance` / `target_amount`, capped at 100%, with a lighter tip for this month's deposits (no tip once
  the goal is reached). Under it: "$3,091 of $6,360" and "49%, $3,269 to go", or "Goal reached, $600 extra".
  *This month, beside the bar:* green check and amount when the monthly target is met, amber "$0 of $475" when not,
  "No monthly amount" when none is set. *No total goal* (12 of 19 buckets today): group below, show the balance, no bar.
  *Red* only when `next_due_date` has passed and the bucket is empty or short of its goal (e.g. Foxview Winter Utils).
  *Home:* same idea for the expense bars in `category_progress`: red only when more than 1% over the limit, amber from
  90%, green below. Today a payment exactly on budget is red. *Done when:* tests cover no goal, part-way, goal passed,
  a withdrawal in the same month, past due, and exactly on budget. Idea 1 in the Dec 2026 UI review.
  *Design:* `docs/ui/ff-44-bucket-bars.html` and `.png`.
- [ ] **FF-45 Show the amount on the phone.** *(UI)* On a 390px screen the Activity and account tables are wider than the
  page, so the Amount column starts off the right edge and no expense shows what it cost without sliding sideways.
  Below 576px, replace the tables with a list grouped by day: name and amount on the first line, category or account
  under the name. Desktop keeps its tables. *Activity* (`dashboard.html`): expenses, income and transfers in one list,
  newest first; tapping a row opens the same edit pop-up as today. Expenses `−$37.48`, income `+$4,000.00` in green,
  transfers with no sign. Add "from bucket" when a bucket paid. *Account page* (`bank_account_detail.html`): same rows,
  with the running balance under each amount. *Not included:* the bottom tab bar and month arrows in the review picture.
  *Done when:* at 390px nothing scrolls sideways, every row shows its full amount, and editing each of the three types
  works. Idea 2 in the Dec 2026 UI review. *Design:* `docs/ui/ff-45-phone-list.html` and `.png`.
- [ ] **FF-42 Home leads with what's left.** *(UI)* Replace the purple Cash Flow Health card at the top of Home with one
  large "Left over" number, a bar split into Spent / Left to spend / Set aside / Still to set aside / Left over, and
  "Money in this month". Tapping any part opens its list underneath: spent by category (each opens its transactions),
  unspent limit by category, buckets funded, buckets still to fund, money received and expected, or the sum behind
  "Left over". Display only: every total keeps today's calculation in `category_progress` (`home/views.py`).
  *Watch out:* pinned categories hide rows from the summaries after the totals are worked out, so build the lists from
  the full set. Business Expense stays out and bucket-paid spending is left out, as in the totals. Use the same card
  for a negative result, in red (today's card is always purple because the view sends `success`/`danger` but the CSS
  is named `positive`/`negative`).
  *Done when:* tests show each list adds up to its total, with and without pins. Idea 3 in the Dec 2026 UI review.
  *Design:* `docs/ui/ff-42-43-home-card.html` (tap the parts to see each list) and `.png`.
- [ ] **FF-43 Mark a category as done for the month.** *(UI)* "Left over" assumes every limit gets spent in full. Add a
  green checkmark beside each category in FF-42's "Left to spend" list, off by default. Ticked, the category's unspent
  limit moves from "Left to spend" to "Left over"; unticking puts it back. Example: Arnprior Heat, limit $168, spent
  $137, takes $989 to $1,020.
  *Rules:* saved per category and month, so each month starts unticked. A later expense in a ticked category still
  counts as spent and lowers "Left over". Categories at or over their limit need no checkmark. Read-only once the month
  is closed. *Needs:* a small table (category + month, unique) and a migration; change only the remaining-budget part
  of `category_progress`. *Done when:* tests cover tick, untick, a late expense and a new month. Builds on FF-42.
  *Design:* same mock-up as FF-42; tick a category to see the numbers move.

### Later: insight

- [ ] **FF-22 Reimbursement tracking.** *(Feature)* Mark business expenses reimbursable; match reimbursements; show amount owed.
- [ ] **FF-23 Tags for trips and projects** *(Feature)* (Japan, Wedding, Roof) instead of one-off budget categories, with optional funding bucket.
- [ ] **FF-24 Bucket goals with due dates** *(Feature)*, over-funding and shortfall alerts.
- [ ] **FF-25 Recurring and expected items** *(Feature)* (rent, mortgages, subscriptions, Jenna's contribution); import marks them matched.
- [ ] **FF-26 12-month cash-flow forecast** *(Insight)* from recurring items and bucket schedules.
- [ ] **FF-28 Split Miscellaneous** *(Insight)* (~$4.3k/month): cycling and fitness, home and maintenance, Amazon/household.
- [ ] **FF-29 Subscriptions page:** *(Insight)* recurring vendors, annual cost, new ones and price changes. Builds on FF-15.
- [ ] **FF-30 Registered accounts: TFSA/RRSP room tracker.** *(Feature)* Enter each person's CRA contribution room once a
  year (from CRA My Account / Notice of Assessment); the app subtracts contributions as they're recorded (transfers into
  TFSA/RRSP accounts, e.g. the $43,032.76 moved into Wealthsimple TFSA Savings) and shows room left, contributions this
  year and the RRSP deadline. Warns before a transfer would over-contribute. TFSA withdrawals add room back on Jan 1.
- [ ] **FF-31 Activity filters and search** *(Feature)* (account, category, tag, date range, amount, text).
- [ ] **FF-32 Year-in-review report** *(Insight)* (2026 is the first full year).
- [ ] **FF-33 AI features.** *(Insight)* In this order: (a) suggest categories for vendors with no rule (after FF-16);
  (b) monthly insight note after each close; (c) **Ask your finances:** type a plain-language question (e.g. "what did we
  spend on Foxview utilities this year?") and get an answer from your own data via the Claude API, reusing FF-38's API key
  setup (hidden when no key is set). Send summaries and query results, not raw statements.
- [ ] **FF-34 Structural cleanup:** *(Cleanup)* split `views.py` by area once FF-06 tests exist; move hardcoded household values
  (e.g. the $4,000 Jenna expectation) to settings; remove one-off scripts and commands; fix `Income` quirks and the duplicate `CategoryForm` in `views.py`
  (duplicate `rental_unit`, `taxable` override); drop or auto-fill Location.

### Older items still open (from Notion, unconfirmed)

- [ ] **Import transactions formatting.** *(Bug)* Needs fixing (may be covered by `250807f`; confirm).
- [ ] **Editing withholding bucket targets.** *(Bug)* Modal fixed in `9b1e336`; confirm targets save.
- [ ] **Month-end report.** *(Feature)* Printable summary of a closed month (fold into FF-32 if preferred).

## 4. Recently done

- 2026-12 **FF-40** Import rule: only Carleton Golf & Yacht Club comes in as Golf; any vet ("VETERINAR..." anywhere, or
  VET / VETS as a word) as Jazz Dog; other Carletons (`UPS CARLETON`) get no category (`3ac8520`).
- 2026-12 **FF-09** Encrypted off-server backup of the database and receipts to Cloudflare R2 every two weeks
  (GnuPG AES-256, newest 26 kept, bucket capped at 8 GB so R2 stays free), from a daily systemd timer; status on the
  Profile page and a warning banner when a backup fails or is overdue (`aff783a`, `ec0f97a`). Set up on the server
  2026-12-22: first backup 47.5 MB; restore test passed (downloaded, decrypted, opened in a local copy).
  Setup, restore and the monthly USB copy are in `BACKUPS.md`.
- 2026-12 **FF-08** Bank statements (`import_statements/`), month-end backups (`backups/`) and local database copies
  are no longer tracked by git. Month-end zips go to `BACKUP_DIR` in `.env` (default: `backups/` as before) (`97a057b`).
  Old commits still contain the 12 files that had been committed. Mike decided not to scrub history: the GitHub
  repo is private and will stay private.
- 2026-12 **FF-07** Django 5.2 LTS (security support to April 2028); every requirement pinned to an exact version
  that installs on the server's Python 3.10; static files configured with `STORAGES` (`1c8d0b1`). webauthn stays on 2.x.
- 2026-12 **FF-06** Tests live in `home/tests/` (one file per area, `factories.py` for test data) and GitHub runs
  them on every pull request. New tests cover bucket balances, the balance signals, the allocation engine (including
  Foxview's rules), month-end totals and reading TD CSVs; `home/test.py` is gone (`01755a2`).
- 2026-12 **FF-38** Import from screenshots: paste one or more screenshots of bank ledgers (picking the account for
  each) on the Activity page's Screenshot tab, the Import page or an account page; Claude Haiku reads the rows into the
  usual review table. Pending rows are kept and badged, rows already entered (same account and amount, within 3 days)
  are greyed out, overlapping screenshots are merged, the running balance flags misread amounts, and the two sides of a
  transfer between screenshotted accounts become one transfer. Identical rows in one import are no longer dropped
  (CSV too) (`054d09c`, `9735fb6`). Needs `ANTHROPIC_API_KEY` in `.env` on prod and a Gunicorn timeout of 60s or more.
- 2026-12 **FF-05** Categories, accounts and buckets in use can't be deleted (money links are `PROTECT`); the page
  says what uses them and suggests archiving. Income categories and buckets can be archived (`c816293`).
- 2026-12 **FF-04** Closed months are locked: amounts, dates, accounts and categories can't change; notes, receipts
  and tax tags still can. Reopen on the Month-End Close page (records who/why); closing again keeps the original
  bank balances. Imports skip closed months (`da7f921`, pop-up messages fixed in `0e27511`). Jan/Jun 2026 drift from before the lock is not corrected.
- 2026-12 **FF-11** Property equity uses month-end mortgage balances and is charted on its own scale (`0e018a4`).
  After deploying, run `backfill_property_snapshots --apply` once on prod to rebuild past closes.
- 2026-12 **FF-03** Balances follow edits to transactions; bank corrections are entered as the actual balance on the
  account page (`4c47b34`). `recalculate_balances` was deliberately not run: it discards balances that were typed in by hand.
- 2026-12 **FF-02** Receipts need a login, failed logins are limited, one superuser (`1d97361`, `a3bfe38`)
- 2026-12 **FF-01** Hardened prod settings: debug off, required secret key, secure cookies, HSTS, Toronto time zone (`b488579`, `bca8b96`)
- 2026-09 Three-way mixed-use expense allocation for Foxview; single allocation engine (`4327af1`)
- 2026-08 Gross property value + mortgage liability on net worth; per-property snapshots (`c52b641`)
- 2026-07 Dashboard withholding balances now match Withholdings page (`aafed1c`)
- 2026-07 CSV import review table readability; large-import submit fix (`250807f`)
- Earlier (Notion "Done"): phone access/PWA, account balance tracking over time, rental tax export with receipts,
  DB/code backup, transfer transaction type, mortgage details, pure withholding transactions, nav bar fixes, month selector fix.

---

## How to use this file

- **Planning (Claude project):** add new items to section 3 with the next free FF number, in the phase where they belong,
  and a type after the bold title: *(Security)*, *(Bug)*, *(Data safety)*, *(Ops)*, *(Feature)*, *(Insight)*, *(UI)* or *(Cleanup)*.
  "FF" just stands for finchFinance; the number is the item's permanent ID.
- **Coding (Claude Code):** before starting, find the item here. When it ships, tick it, move it to
  "Recently done" with the commit hash, and update section 2 if the feature set changed. Branch names start with the item ID.
- Notion's old finchFinance task list predates this file and is kept there as history. Notion now shows a
  read-only mirror of this file, refreshed daily; new ideas from the Notion Inbox arrive here by PR. See `WORKFLOW.md`.
