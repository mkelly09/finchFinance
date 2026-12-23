# finchFinance Roadmap

> **Source of truth for planning.** Ideas, bugs and priorities are discussed in the Claude project, then
> recorded here. Coding sessions (PyCharm / Claude Code) read this file to know what to work on and
> update it when something ships. Keep entries short; link commits or PRs when done.
>
> Last updated: 2026-12-23 (all 20 UI review ideas added, FF-42 to FF-65; build order added to section 3).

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
`bash pull_prod.sh [vm-ip]` copies the prod SQLite DB and media down to the dev machine (keeping the old local DB). **Live on the internet at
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
| Withholdings | Bucket balances derived from transfers and bucket-funded expenses (one function, `home/buckets.py`), bucket-to-bucket transfers, per-bucket detail | `/withholdings/` |
| Month-end close | 5-step wizard (select month, review summary, account snapshots, net worth, confirm); closed months are locked and can be reopened. Saves `MonthEndClose`, account/category/withholding/income snapshots, gross net worth + per-property snapshots, and a zipped backup | `/month-end-close/` |
| Month forecast | Ephemeral "what if" worksheet for the current month, actual-to-date vs estimate | `/month-forecast/` |
| Net worth | Live net worth, history from close snapshots, 1M/3M/6M/YTD/1Y trend tiles, per-property mortgage paydown and equity charts | `/net-worth/` |
| Rental properties | Properties, units, mortgages (amortization, historical balance by year), CRA expense categories, three-way allocation rules (business / personal / rental), tax summary, CRA category drilldown, ZIP/Excel export with receipts | `/rental-properties/...` |
| Auth & profile | Login required everywhere, passkeys, user profile | `/profile/`, `/webauthn/...` |
| Mobile | Responsive tables, PWA install, camera capture for receipts | |
| Backups | Month-end zips (`BACKUP_DIR`); encrypted off-server copy to Cloudflare R2 every two weeks, last 26 kept, status on Profile and a warning banner (`BACKUPS.md`) | `manage.py backup_offsite`, `restore_offsite` |
| Tests | `home/tests/`, one file per area, with `factories.py` for test data; GitHub runs them on every PR | `python manage.py test home` |

## 3. Plan: Now, Next, UI days, Later

Each item is one Claude Code session and one PR (UI days: one PR per day), with an ID to use in
branch names and commit messages (e.g. `ff-03-balance-edits`). Pick the next unticked item in
**Build order** below; once that table is done, the top of **Now**, then **Next**. Phase order: make it safe (it is live on the
internet), make the numbers trustworthy, cut manual work, then add insight. Full reasoning is in the
review doc (2026-12-20) linked from the Claude project. **UI days** are separate: see its section.

### Build order

The path from here to the end of the UI days (planned 2026-12-23). Until those are done, **follow this table instead
of the order of the lists below.** Work left to right, then down. An item in **bold** must be finished first, or the UI day
builds on wrong or missing data. The others save rework but can slip.

| Step | Do these first, one PR each, in this order | Then the UI day, in this order |
|---|---|---|
| 1 | FF-10, FF-56, **FF-14**, **FF-13**, **FF-41** | **Day 1, Home and Buckets:** FF-64, FF-52, FF-51, FF-44, FF-42, FF-43, FF-46 |
| 2 | **FF-35**, FF-37, FF-12, FF-15 | **Day 2, Transactions and accounts:** FF-54, FF-50, FF-55, FF-49, FF-62 |
| 3 | FF-39, FF-19 | **Day 3, Import, settings, close and menu:** FF-48, FF-16, FF-63, FF-53, FF-47 |
| 4 | **FF-36**, and **FF-15** and **FF-37** if they slipped | **Day 4, Graphs and reports:** FF-57, FF-58, FF-61, FF-59, FF-60, FF-65 |
| 5 | | Next, in its own order: FF-18, FF-27, FF-21, then Later |

Why each one comes first:

- **FF-14 before FF-13, and both before Day 1.** FF-13 changes how a bucket's balance is worked out, so there should be one
  place to change. FF-44's "Fund these" button sends money to each bucket's account, so the buckets must already point at
  the new Wealthsimple accounts.
- **FF-41 before FF-42.** It puts the month's totals in one function. Home, the close and FF-21 then read the same one.
- **FF-35 before FF-55.** Reconcile compares the app's balance with the bank's, so that balance has to be right.
- **FF-37 before FF-12.** Both change what counts as Liquid. FF-12 then gives the Visa a balance for FF-55 and FF-62.
- **FF-15 before Day 2** if possible, since FF-49 and FF-48 look up a vendor's past category. It is required for FF-59 and FF-60.
- **FF-39 after FF-54, not before.** It adds fields to the edit pop-up. There are four copies of that pop-up today and one
  after FF-54. Finish FF-39 and FF-60 before tax time, even if other items move.
- **FF-19 before FF-48, and FF-16 straight after it.** All three change the import page and how it saves.
- **FF-36 before FF-58**, or the new graphs open with a false $348,537 jump.
- **FF-34 (splitting `views.py`) stays in Later,** but new shared code goes in its own small file from now on, so the split
  gets easier with each item.

### Now: safe and trustworthy

- [ ] **FF-35 Account ledger disagrees with the live balance.** *(Bug)* The running balance on `/accounts/<id>/` starts from the
  Feb 2026 snapshot and counts recorded transactions only, so it misses balances typed in by hand before FF-03. It also
  lists both a split transfer and its parts. Re-base it on a bank-verified balance per account.
  "Ending Balance" on the same page is also wrong: `bank_account_detail` stops at the first tracked entry, not the last
  (TD Chequings on Dec 16: live balance $35,099.06, newest ledger row $40,114.41, Ending Balance $13,245.90). The list
  runs oldest first, so take the last entry with a balance.
- [ ] **FF-36 January close leaves out Foxview.** *(Bug)* Foxview's mortgage started Jan 30 but the app treats it as owned
  from Feb 1, so the Jan 2026 net worth snapshot skips it and the history shows a +$348,537 jump into February (really
  about +$47K once Foxview counts from Jan 30). Count Foxview from Jan 30 and rebuild the January snapshot (TFSA/RRSP
  also need moving from Liquid to Investments there). Also fix the Mar, Apr, Jun and Jul snapshots, whose property
  totals are about $1,150 too high (e.g. $1,626,151.81 instead of $1,625,000).
- [ ] **FF-41 Saved month-end close leaves out Jenna's transfers.** *(Bug)* Step 2 of the close (the summary) counts
  transfers from "Jenna (EXT)" as income, like the Dashboard, but step 5 recomputes the totals without them, so the
  saved `MonthEndClose` income and net savings are lower than what the summary showed. Compute the totals once and use
  them in both steps; decide whether to correct past closes. Found while writing FF-06's month-end tests.
  *Shared function:* put it in its own file (e.g. `home/month_totals.py`), because FF-42, FF-53 and FF-21 need it. Home,
  Activity and the close each work out the month themselves today, and differ: Home leaves out Business Expense and
  bucket-paid spending, the close counts all of it, and Activity leaves out Jenna's transfers. Return each part separately
  (money in, Jenna's transfers, spent, Business Expense, paid from buckets) so each page can say what it includes. Keep
  Home's and Activity's figures as they are. Also check split transfers aren't counted twice (parent and parts).

### Next: correct numbers, less typing

- [ ] **FF-39 Set the CRA split by hand on one expense.** *(Feature)* **Do it after FF-54,** so the control goes into one
  shared pop-up instead of four copies. Today a split can only be set per budget category,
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
  Do it after FF-37, which makes one function decide what is Liquid.
- [ ] **FF-13 Split Wealthsimple Cash into the new savings accounts.** *(Feature)* Mike moved the Wedding bucket
  ($43,032.76) to **Wealthsimple TFSA Savings** and the rest ($53,514.79) to **Wealthsimple Savings**, so WS Cash
  is now about empty. Add both accounts (withholding accounts, balance tracking on), record the two moves as
  transfers, and point each bucket at its new account (Wedding → TFSA Savings, all other WS Cash buckets → WS Savings).
  *Design point:* bucket balances are derived from transfers to and from the bucket's own account, so simply changing
  a bucket's account drops its history. Either let a bucket follow its money across accounts (count tagged transfers
  between two withholding accounts as a move, not a contribution or payout) or close out the old account's buckets
  with tagged transfers. *Done when:* every bucket shows the same balance as before the move, and the two new
  accounts' bucket totals match their real balances.
- [ ] **FF-15 Vendor aliases (fix vendor spellings).** *(Feature)* Vendor table with aliases so "NOTION LABS",
  "NOTION AWTTHJW" and "Notion" are one vendor; normalise on import and add; one-time merge of existing names (Notion).
  *Do it before FF-59 and FF-60,* which group by vendor, and if possible before FF-49 and FF-48, which look up a vendor's
  past category.
- [ ] **FF-16 Learn category rules from edits.** *(Feature)* When a category is changed during import review, save a
  vendor→category rule; replace the hardcoded `EXPLICIT_EXPENSE_KEYWORD_CATEGORY_NAMES` and rent bands with
  that table (Notion). Builds on FF-15. Do it straight after FF-48, on the new import page.
- **FF-17 One-click bucket funding:** merged into FF-44 (UI days).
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
  FF-44 (bucket funding), FF-25 (expected items); a first version can use typed amounts for those.
  *Re-check the scope after UI Day 3:* FF-42 (left over) and FF-44 (bucket funding) will already cover parts 3 and 4. What's
  still missing is chequing cash now, next month's early bills and the gap to the buffer, which may fit as one more card
  on Home instead of a page.
- [ ] **FF-37 Net worth page says the same thing everywhere.** *(Bug)* The live section counts the TFSA as Liquid, the history
  table counts it as Investments (same label, $103K apart); pick one meaning. Show a "valued <date>" label next to each
  property's market value (Mike revalues roughly every 5 years) and remove the FF-11 "over a year old" revaluation
  prompt. Use one function for what counts as Liquid (four places decide it today). Record account balances in the
  month-end close as of month-end, not on the day the close is run (closes
  happen up to two weeks into the next month). (Asset allocation after mortgages as well as full value is now in FF-58.)
- [ ] **FF-27 Net worth explained** *(Insight)* (moved up from Later)**:** each month's change split into cash saved, investment
  contributions, market return, mortgage principal and property value (e.g. Nov 2026: +$16,001 = +$7,983 cash,
  +$4,500 investments, +$3,518 principal). One investment-update form at month end, since the RRSP/TFSA balances only
  move with contributions now (Sunlife and Manulife unchanged Oct to Nov, WS RRSP exactly +$1,000 a month).
  The update form goes in step 2 of FF-53's close, and "update due" on FF-62's accounts page links to it. The result
  replaces the simpler "What changed" card in FF-58.
- [ ] **FF-19 Import hygiene.** *(Data safety)* `transaction.atomic` around import save, decode CSV up front,
  duplicate match on date + amount + account with a confirm step; CIBC joint parser; multi-file upload.
  (FF-38 already added the "Already entered" marking in the review table and stopped identical rows in one file
  being dropped; the save step's own duplicate check is still exact date + vendor + amount + category.)
- **FF-20 Month-end checklist step:** merged into FF-53 (UI days).
- [ ] **FF-21 Real savings figure.** *(Insight)* Dashboard + close show income minus true spending (excluding mortgage
  principal and bucket-funded bills), $ and %, 12-month trend. The current net savings was negative 8 of 11 months.

### UI days: the look and feel

Screen changes picked from the December 2026 UI review. Mike plans to do them together, so they sit outside the Now, Next,
Later order: start this section when he says it's UI day. All 20 ideas are in, split over four days. What must be done
before each day is in **Build order** above; check it first. Work top to bottom on one branch per day (`ui-day-1` to
`ui-day-4`), one commit per item so any item can be undone alone, then one PR for the day. Start a fresh Claude Code
session for each item ("do FF-52") and stay on the day's branch. Move whatever doesn't fit to the next day.

**Before coding, read `docs/ui/STYLE.md` and open the item's mock-up, both the `.png` and the `.html`:** the text below says
what each item does, the mock-up says how it looks. **Desktop comes first:** Mike uses it about 90% of the time, so get that
right, then make sure the phone works. **Numbers must not move** unless the item says so: run FF-64's figures check before
and after each item.

**Day 1: Home and Buckets**

- [ ] **FF-64 The shared look, and a check that figures don't move.** *(UI)* Small. Do it first: every other item uses it.
  *Look:* add the colours from `docs/ui/STYLE.md` to `finch-ui.css`, with one style each for the parts nearly every mock-up
  repeats: page title, card, list row, bar, main and plain buttons, switch, "⋯" menu, pop-up and the "saved, Undo" message.
  Keep Inter in `static/` instead of loading it from Google. Nothing on screen changes yet; the old styles stay until FF-65.
  *Figures check:* a management command that prints the main figures for every month in the local database (Home's totals,
  bucket balances, close totals, account balances, net worth, rental tax totals) to a file, so the files from before and
  after can be compared. Read-only, and the files hold real figures, so git must ignore them.
  *Screenshots:* a small script that saves any page at 1440px and 390px wide, to put beside the mock-up. Keep its tool
  (Playwright) out of the server's `requirements.txt`, and its pictures out of git.
  *Done when:* the check run twice gives identical files, and tests cover it on made-up data. First half of idea 20 in the
  Dec 2026 UI review; FF-65 is the second. *Design:* `docs/ui/STYLE.md`.
- [ ] **FF-52 One way to write money and dates.** *(UI)* Small. Do it before the other screens. Today negatives are
  written three ways (`$-18,742.36`, `-$6,909.34`, `−$293.12`) and dates change style between pages. Replace the
  `floatformat` + `intcomma` pairs and date formats in all templates with shared filters in `finance_filters.py`:
  - `money`: cents, for lists and single transactions, `−$1,742.36`. `money0`: no cents, for totals, cards and charts,
    `−$40,909`. Both put the minus before the `$`, use the real minus sign, and show blank for no value (0 stays `$0`).
    Income in a list gets a plus sign, green.
  - `day`: `Dec 16`, or `Nov 30, 2025` outside the current year. Months are written `December 2026`.
  *Watch out:* leave form inputs, CSV and tax pack exports, `data-` attributes and anything JavaScript reads as they are
  (`2026-12-16`, plain numbers). Amounts and dates that JavaScript writes after an edit need the same format.
  *Done when:* tests cover negative, zero, blank and last year's dates, and no page shows `$-`. Idea 10 in the Dec 2026 UI
  review. *Design:* `docs/ui/ff-52-money-dates.html` and `.png`.
- [ ] **FF-51 One month picker that remembers.** *(UI)* Medium. Each page has its own picker, with five different button labels
  (Go, Update View, Apply, Update Ledger, View Year), and forgets the month when you leave. Make one shared include: arrows
  either side of "December 2026", and a click on the name opens a year of months with a check on closed ones and a "This
  month" link. It changes at once, with no button. *Where:* Home, Activity, Buckets, property detail; same look for the
  year on the rental tax page. The account page keeps its From and To dates but starts on the selected month.
  *Remembering:* keep the month in the session; `?month=` in a link still wins and updates it. A new login starts on
  the current month. *Watch out:* one helper should replace the month parsing now repeated in each view, and a bad month
  falls back to the current one. *Done when:* tests cover the carry-over between pages, a link with a month, a bad month
  and a new login. Idea 9 in the Dec 2026 UI review. *Design:* `docs/ui/ff-51-month-picker.html` and `.png`.
- [ ] **FF-44 Buckets page: what's still to fund, and progress to each goal.** *(UI)* Medium. Includes FF-17 (one-click funding).
  *Top card:* "Still to fund in December: $9,850", then each bucket short of its monthly target with the amount missing, a
  tick box and an editable amount. "Fund these 9" records one transfer per ticked bucket, all or none, dated today (or the
  last day of a past month). Pick the account the money comes from once; it starts on the last one used. It records the
  transfers in the app only, so remind Mike to move the money at the bank. Below: "4 funded:" and their names. With nothing
  left to fund the card says so in one line. A closed month shows no button.
  *Goal bars:* on the Buckets page (`withholding_overview.html`) any deposit this month fills the bar and turns it red: the
  `widthratio` arguments are in the wrong order and it returns text, so every comparison falls through. Work the percentages
  out in the view instead. The bar is `derived_balance` / `target_amount`, capped at 100%, with a lighter tip for this
  month's deposits (no tip once the goal is reached). Under it: "$3,091 of $6,360" and "49%, $3,269 to go", or "Goal
  reached, $600 extra". *This month, beside the bar:* green check and amount when the monthly target is met, amber "$0 of
  $475" when not, "No monthly amount" when none is set. *No total goal* (12 of 19 buckets today): group below, show the
  balance, no bar. *Red* only when `next_due_date` has passed and the bucket is empty or short of its goal (e.g. Foxview
  Winter Utils). *Keep:* adding and editing buckets, and the link to each bucket's page.
  *Home's bars* get their colour rule in FF-46, which rebuilds them. *Done when:* tests cover no goal, part-way, goal passed,
  a withdrawal in the same month, past due, funding some and all buckets, an edited amount, a double
  click (no second set of transfers) and a closed month. **Needs FF-14 and FF-13 first.** Ideas 1 and 11
  in the Dec 2026 UI review.
  *Design:* `docs/ui/ff-44-bucket-bars.html` and `.png`.
- [ ] **FF-42 Home leads with what's left.** *(UI)* Replace the purple Cash Flow Health card at the top of Home with one
  large "Left over" number, a bar split into Spent / Left to spend / Set aside / Still to set aside / Left over, and
  "Money in this month". Tapping any part opens its list underneath: spent by category (each opens its transactions),
  unspent limit by category, buckets funded, buckets still to fund, money received and expected, or the sum behind
  "Left over". Display only: every total keeps today's calculation in `category_progress` (`home/views.py`), read through
  FF-41's shared function. On desktop the open list sits beside the card, not under it.
  *Watch out:* pinned categories hide rows from the summaries after the totals are worked out, so build the lists from
  the full set. Business Expense stays out and bucket-paid spending is left out, as in the totals. Use the same card
  for a negative result, in red (today's card is always purple because the view sends `success`/`danger` but the CSS
  is named `positive`/`negative`).
  *Done when:* tests show each list adds up to its total, with and without pins. Idea 3 in the Dec 2026 UI review.
  *Design:* `docs/ui/ff-42-43-46-home-page.html` and `.png` for the whole page on desktop and phone;
  `docs/ui/ff-42-43-home-card.html` (tap the parts to see each list) and `.png` for the card with a category ticked.
- [ ] **FF-43 Mark a category as done for the month.** *(UI)* "Left over" assumes every limit gets spent in full. Add a
  green checkmark beside each category in FF-42's "Left to spend" list, off by default. Ticked, the category's unspent
  limit moves from "Left to spend" to "Left over"; unticking puts it back. Example: Arnprior Heat, limit $168, spent
  $137, takes $989 to $1,020.
  *Rules:* saved per category and month, so each month starts unticked. A later expense in a ticked category still
  counts as spent and lowers "Left over". Categories at or over their limit need no checkmark. Read-only once the month
  is closed. *Needs:* a small table (category + month, unique) and a migration; change only the remaining-budget part
  of `category_progress`. *Done when:* tests cover tick, untick, a late expense and a new month. Builds on FF-42.
  *Design:* same mock-ups as FF-42; tick a category to see the numbers move.
- [ ] **FF-46 Home: categories that need you come first.** *(UI)* Medium. Home lists 31 expense categories with equal weight; 9 have
  no spending and no limit, and the few over their limit sit among them. Under FF-42's card, replace the three columns in
  `category_progress.html` with groups: **Over limit** ("$X over", hidden when empty), **Everyday spending** (bars; "no
  limit" as text), **Homes** (one row per property: combined spent of combined limit, with mortgage interest and principal
  counted together) and **Bills not in yet** (limit set, nothing spent). The rest folds into "8 more are paid or have
  nothing to show. Show all". Income and buckets move into FF-42's tap-open lists.
  *Bar colours:* red only when more than 1% over the limit, amber from 90%, green below. Today a payment exactly on budget
  is red. Put the rule in one function; FF-53 uses it too.
  *Needs:* a `group` on `Category` (Everyday, Home with a property, Bill, Other), a migration that fills in starting values
  (names beginning with Arnprior or Foxview go to that property) and a plain dropdown in Settings, which FF-63 rebuilds.
  *Watch out:* pinned categories must keep working. A profile with pins (Jenna's) sees only those, in the same groups.
  *Done when:* tests cover each group, an empty group, exactly on budget, a category over its limit appearing once,
  and pins. Builds on FF-42.
  Idea 4 in the Dec 2026 UI review. *Design:* `docs/ui/ff-42-43-46-home-page.html` and `.png` for the whole
  page; `docs/ui/ff-46-home-categories.html` and `.png` for the groups alone.

**Day 2: Transactions and accounts**

- [ ] **FF-54 One edit pop-up on every page.** *(UI)* Medium. Editing differs by page today: Activity, category, bucket and
  rental tax pages each carry their own copy of the pop-up, with different fields, and account pages send you to a
  separate page. Make one shared pop-up with a version for expense, income and transfer, used everywhere a transaction is
  listed. Hovering highlights the row and shows "Edit"; a click anywhere on the row, or Enter, opens it.
  *Fields:* everything the separate edit pages have, so expenses get receipts and bucket too, and transfers keep Split.
  CRA category shows once a rental unit is chosen. Balance adjustments open in the same style.
  *How:* load the form from the server when it opens, rather than passing every value through `onclick`, and save through
  the existing edit forms so checks stay in one place. After saving, stay on the same page, filters and scroll position,
  and update the row and totals. The old edit addresses keep working as plain pages.
  *Watch out:* in a closed month only the note and receipt can change; the pop-up says so and locks the rest. Delete asks
  first. *Done when:* the copied pop-ups are gone, and tests cover each type from each page, an error shown inside the
  pop-up, a split transfer and a closed month. Mike's request, with idea 13. *Do it before FF-50.*
  *Design:* `docs/ui/ff-54-edit-popup.html` and `.png`.
- [ ] **FF-50 One transaction list with search and filters.** *(UI)* Large; the biggest item here. Includes FF-31. Expenses, income
  and transfers sit in three separate tables on Activity (`dashboard.html`), and there is no search. Replace them with one
  list grouped by day, newest first: name, category, account, amount. Clicking a row opens FF-54's
  pop-up. Build the list as a shared template with its filtering in one place, because FF-55 reuses it.
  *Search:* vendor, note, category and amount, as you type.
  *Filters, all of which combine:* type (all, spending, income, transfers); dates (selected month, last 3 months, this
  year, all time, custom range); category (several at once, or "leave these out instead"); account (several); amount (at
  least, at most); property and unit; bucket; has a receipt or not; imported or typed in; taxable income; no category.
  Each active filter shows as a tag you can remove, with "Clear all".
  *Phone* (FF-45): the amount sits off the right edge today. Below 576px, each row is name and amount, with the category
  under the name, as in `docs/ui/ff-45-phone-list.html`. Expenses `−$37.48`, income `+$4,000.00` in green, transfers no
  sign, and "from bucket" when a bucket paid.
  *Results line:* number of transactions, total spent and total money in for what's showing. Transfers are left out of both
  totals, and Business Reimbursement stays out of money in, as today. Sort by newest, oldest, largest or name.
  "Download CSV" exports exactly what's showing. "Save this view" keeps a named set of filters per profile (small table).
  *How:* filter in the database, not the browser, so it works over all years. Keep the filters in the address so Back,
  refresh and bookmarks work. Load 100 rows at a time once a range is longer than a month.
  *Watch out:* split transfers stay one row that opens to its parts; closed months stay read-only; keep the "just added"
  highlight. *Suggested commits:* the merged list, then search and filters, then CSV and saved views.
  *Done when:* tests cover each filter alone, several together, leaving a category out, totals and the CSV; at 390px
  nothing scrolls sideways. Ideas 2 and 8 in the Dec 2026 UI review.
  *Design:* `docs/ui/ff-50-activity-list.html` (search and filters work) and `.png`.
- [ ] **FF-55 Account page: one balance, the transactions, and Reconcile.** *(UI)* Medium. **Needs FF-35 first**, which fixes the
  running balance. `bank_account_detail.html` shows three different balances today (see FF-35).
  *Top:* the account's name and one large balance, with "Matched the bank on Dec 9, 5 transactions since", then Import and
  Reconcile. The account details, period and inflow cards go away, and the adjustment form moves into Reconcile.
  *Reconcile:* type what the bank shows now and see the difference. If it's zero, save the date and balance as the last
  match. If not, offer "Look for it in the list" first, and otherwise "Add an adjustment" for the difference, with a reason
  and note, saved as today. An adjustment counts as a match too. *Needs:* last matched date and balance on `BankAccount`,
  with a migration. FF-53's "accounts that don't match the bank" check reads them.
  *List:* FF-50's list, search, filters and sorting, locked to this account, plus a Balance column. Show that column only
  when sorted by date with no filter on, since a running balance means nothing otherwise. FF-54's pop-up edits any row.
  *Phone:* two-line rows with the running balance under the amount. *Accounts without balance tracking* (TD Visa until
  FF-12) show the list with no balance and no Reconcile. *Done when:* tests cover a match, a difference, an adjustment, an
  untracked account, and the newest row's balance equal to the one at the top. Idea 13 in the Dec 2026 UI review.
  *Design:* `docs/ui/ff-55-account-page.html` and `.png`.
- [ ] **FF-49 A shorter form for adding transactions.** *(UI)* Small. *Desktop:* one line, Amount, Vendor, Category, Date, Account,
  Save, with the cursor starting in Amount and Enter saving. Note, receipt, rental unit (and CRA category), bucket and
  location fold under one link, which opens by itself when one is filled in. *Phone:* same fields stacked, large amount.
  *Smart starts:* date is today, not the 1st (for a past month, its last day). Choosing a known vendor fills in the
  category from the last entry, with a line saying so, and never overwrites a category picked by hand. Vendor suggests
  past names. After saving, date and account stay for the next one and the cursor returns to Amount.
  *Income and Transfer* use the same one-line layout with their own fields; Screenshot opens FF-38's panel.
  *Where it opens:* the Add button on Activity opens this form above the list. FF-47's Add button, which replaces that one,
  goes to Activity with the form open. Use the same form fields and checks as FF-54's pop-up.
  *Watch out:* the page repeats the amount and notes inputs per type and switches them on and off; keep only one active.
  *Done when:* tests cover the starting date, the vendor's category, and saving each type with and without the folded
  fields. Idea 7 in the Dec 2026 UI review. *Design:* `docs/ui/ff-49-add-form.html` and `.png`.
- [ ] **FF-62 Accounts page: groups with totals.** *(UI)* Small. **Needs FF-14 first**, and shows the Visa once FF-12 is done.
  `bank_accounts.html` is one flat list with no total, and "available" for the savings account is wrong (it reads the old
  ledger). *Top:* the total of all accounts, less what's owed on cards, and "Add account".
  *Groups:* Everyday (chequing and credit cards), Savings, and Investments (TFSA and retirement), each with its total. A
  row shows the name, the date its balance was last updated and the balance. A savings account with buckets adds "$1,150 not
  in a bucket". An investment not updated since the last month-end shows "update due" in amber.
  *Rows:* a click opens the account page (FF-55). Edit and Delete move into the "⋯" menu. Accounts that are closed, or only
  label transfers (Jenna's), are left out of the list and totals, with "2 hidden" and "Show them" at the bottom.
  *Watch out:* a TFSA savings account that holds a bucket (FF-13) belongs in Savings, not Investments. *Needs:* a way to mark
  an account as "only labels transfers", with a migration that sets it for Jenna (EXT).
  *Done when:* tests cover group totals adding up to the top number, a card balance, money not in a bucket matching the
  Buckets page, an old investment balance and hidden accounts. Idea 18 in the Dec 2026 UI review.
  *Design:* `docs/ui/ff-62-accounts.html` and `.png`.
- **FF-45 Show the amount on the phone:** merged into FF-50 (Activity) and FF-55 (account pages).

**Day 3: Import, settings, close and menu**

- [ ] **FF-48 Import: only show the rows that need you.** *(UI)* Medium. The review table has 9 controls a row (117 for a 13-row
  import), its dropdowns are cut to a letter or two, and on a phone it is 1,242px wide. In `import_transactions.html`,
  sort the rows into three cards: **Needs you** (no category found, "check this amount", or pending), **Sorted for you**
  (category found; still changeable) and **Already entered, skipped**, folded away with "Show" and "Import anyway". The
  button counts them: "Import 4 transactions". A row shows vendor, date, amount and category buttons: up to two guesses
  from that vendor's past entries, plus "Other…" for the full list.
  *Keep every field:* clicking the vendor opens type, date, vendor, amount, rental unit, bucket contribution or payout,
  Split and Skip. Keep the transfer pairing notes, From and To accounts, and the account choice for multi-account
  screenshots. *Watch out:* this is a Django formset, so every row, folded or not, must still be posted, and split adds
  rows. Rows still missing a category stop the import with a clear message. *Done when:* existing import tests pass
  unchanged, and new ones cover the three groups, a split and "Import anyway". Idea 6 in the Dec 2026 UI review.
  *Design:* `docs/ui/ff-48-import-review.html` and `.png`.
- [ ] **FF-63 Settings: set limits beside real spending.** *(UI)* Medium. Builds on FF-46's groups. `category_list.html` has 387 input
  boxes, a red Delete on every row, and nothing to say whether a limit is realistic. Rename it "Categories and limits".
  *Spending tab:* FF-46's groups, with Everyday open and the rest folded with a count. A row has the name, a limit box and
  the 3-month average beside it, in red with "$85 over your limit" when the average is higher. Changing a limit saves when
  you leave the box or press Enter, and says "saved" with Undo. The "⋯" menu has Use the average, Rename, Move to a group,
  Archive and Delete.
  *Average:* the last three finished months, counting spending as Home does (without what a bucket paid). Months with
  nothing spent count as $0. FF-59 shows its limit and average from the same functions.
  *Income and Buckets tabs:* the same rows with their own fields. *Keep:* the per-paycheque savings target, taxable default,
  default rental unit, archived items and pins, all inside the row's edit pop-up.
  *Watch out:* an empty box means no limit and saves as 0, as today. A new limit must not change closed months, which keep
  their own. *Done when:* tests cover saving, undo, an empty and a bad value, the average with a bucket-paid expense, moving
  a group and a closed month. Idea 19 in the Dec 2026 UI review.
  *Design:* `docs/ui/ff-63-limits.html` (change a limit, open a menu) and `.png`.
- [ ] **FF-53 Month-end close starts with what's wrong.** *(UI)* Medium. Includes FF-20. The close shows every figure for the month
  but not whether anything needs fixing first. Go from five steps to three: **1. Check, 2. Totals and balances** (today's
  steps 2 to 4 on one page, without the coloured bars) **and 3. Lock**. The Check step lists only what needs a look, each
  with a button that goes straight there: pay not received (expected minus received), buckets not funded (FF-44's list),
  rental expenses without a receipt, Miscellaneous items over $100, categories over their limit (FF-44's 1% rule, each
  mortgage as one line), possible duplicates (same date and amount) and accounts that don't match the bank (FF-55).
  What passes is listed under "Already fine". Buttons open FF-50 with the right filters set.
  Leave out "reimbursements still owed" until FF-22 can work it out.
  *Investments:* step 2 is where their month-end balances get typed in, so it can become FF-27's update form later.
  *Never blocks:* you can close with things open, and the open ones are saved on the closed month.
  *Watch out:* the snapshot saved at closing must not change, nor picking and reopening a month. *Done when:* tests cover
  each check found and not found, and a close before and after this change saves the same figures.
  Idea 12 in the Dec 2026 UI review. *Design:* `docs/ui/ff-53-month-close.html` and `.png`.
- [ ] **FF-47 Cut the menu from nine tabs to four.** *(UI)* Medium. Last of the day: `base.html` touches every page.
  *Desktop:* a top bar with
  Home, Activity, Buckets and a More menu, plus an Add button that opens FF-49's form. *Phone:* the same four in a bar
  fixed at the bottom with a large + in the middle; More is its own page. *Under More:* Net worth, Properties, Accounts,
  Import, Close the month (with its open or closed state; today it is only linked from inside Activity), Settings
  including profile, and Log out. *Goes away:* the Forecast tab, which Mike never uses (FF-18's cash plan replaces it and
  removes the old page), and Unassigned Transactions, a finished one-time cleanup.
  *Watch out:* log out stays a POST form; keep the backup warning and profile switch; leave room at the bottom of phone
  pages so the bar covers nothing. *Done when:* every page is reachable by keyboard and phone, and the current tab is
  marked. Idea 5 in the Dec 2026 UI review. *Design:* `docs/ui/ff-47-navigation.html` and `.png`.

**Day 4: Graphs and reports**

- [ ] **FF-57 One theme for every graph.** *(UI)* Small. The app has 9 graphs across four templates, each set up by hand with its own
  colours and pop-ups. Put the theme in one file, `home/static/js/finch-charts.js`, that sets the Chart.js defaults and
  offers a line and a stacked-bar helper, then use it for all of them: net worth, rental property (cash flow, mortgage
  balance, principal and interest), income category and expense category. The rules are in `docs/ui/STYLE.md` under Graphs.
  *Every graph gets:* a marker on each data point and a pop-up when you hover anywhere near a month (tap on a phone, arrow
  keys on the keyboard) with the month, the amount and the change from the month before.
  *Watch out:* load one pinned Chart.js version everywhere; today net worth uses 3.9.1 and the others whatever is newest.
  *Done when:* no template sets graph colours, fonts or pop-ups of its own, and every graph shows the same figures as
  before. Mike's request, with idea 14. *Design:* `docs/ui/ff-58-net-worth.html` (hover the graphs) and `.png`.

- [ ] **FF-58 Net worth page: the number, the trend, and why.** *(UI)* Medium. **Needs FF-36 and FF-37 first**, which fix the figures it
  shows, and FF-57 for the graphs. Rebuild `net_worth_tracker.html` in this order:
  *Top:* net worth at the last month-end, the change that month and over six months, and today's live total in small
  text. One switch, 6 months / 1 year / All, sets the range of every graph over time.
  *Net worth graph:* one line with a marker and pop-up for each month.
  *What changed:* cash, investments, mortgages paid down, plus property value or card debt when they moved. The lines add
  up to the month's change. They are the differences between two snapshots; FF-27 later splits investments into
  contributions and market return.
  *What you own:* bars in place of the asset allocation pie, with dollars and percent, switched between "After mortgages"
  and "Full value". Clicking a row opens the accounts or homes behind it, which replaces the breakdown tables.
  *What it is made of:* the asset breakdown over time as one stacked bar a month. Homes count after mortgages, so each
  bar adds up to that month's net worth. Card debt, once FF-12 tracks it, comes off cash.
  *Each home:* value with the date it was set, mortgage left and what's yours, with today's two graphs side by side.
  *Every month in numbers:* today's history table, folded away. *Goes away:* the trend cards and coloured header bars.
  *Done when:* tests cover the lines adding up to the change, bars matching each snapshot, one closed month only, and no
  properties. Idea 14 in the Dec 2026 UI review. *Design:* `docs/ui/ff-58-net-worth.html` and `.png`.
- [ ] **FF-61 Properties: is the rental paying its way?** *(UI)* Medium. **Needs FF-54** (edit pop-up) and FF-57 (graphs) first.
  Arnprior shows a net loss of $25,265 because the $30,000 roof and the mortgage principal are mixed in with everyday
  costs. Combine `rental_properties.html` and `rental_property_detail.html` into one page: a switch between the properties, a
  year picker, and three tabs. *Cash* opens first.
  *Cash:* one answer on top, "Lakeside paid for itself, with this left over: $4,020" or "Maple Street cost you this, after
  rent: $22,930", then "Rent covered 114% of running costs and the mortgage". Below, one bar each for Rent, Running costs,
  Mortgage and Left over (or From you). Click a bar for the categories in it. One-time costs sit apart underneath. Then the
  value with the date it was set, the mortgage and what's yours, and today's monthly graph in FF-57's theme.
  *Tax:* today's tax summary with nothing changed. *Mortgage:* balance, rate, payment, paid down, and today's graph, ledger
  and history.
  *One-time costs:* a "One-time cost" tick on `Expense` with a migration, in FF-54's pop-up once a rental unit is picked. Off by
  default; suggest it for Maintenance & repairs items over $2,000. Mike ticks past ones himself (the roof). Don't guess from
  "paid from a bucket": property tax is paid from a bucket too.
  *Mortgage payments* are the categories set on `PropertyMortgage` (interest, principal and prepayment).
  *Watch out:* display only. Tax totals and the tax package count one-time costs exactly as before. Foxview is Mike's home
  with a rented basement, so its line says what the home cost, never "loss". Old links to both pages still open.
  *Done when:* tests cover a surplus, a shortfall, a one-time cost leaving the tax figures unchanged, and a property with no
  mortgage. Idea 17 in the Dec 2026 UI review. *Design:* `docs/ui/ff-61-property-cash.html` and `.png`.
- [ ] **FF-59 Category page: which vendors the money went to.** *(UI)* Medium. **Needs FF-15 first**, for one name per vendor, and
  FF-57 for the graph. `category_expense_list.html` charts the total but doesn't say what it was spent on. Rebuild it for
  every expense category:
  *Top:* the total for the period, the average of the full months, and the limit or "Set a limit". Switch between This
  year, Last 12 months and earlier years at once, with no Apply button.
  *Each month:* one bar per month with a dashed average line (and the limit, when there is one). The current month is left
  out of the average. Clicking a month shows only that month below; clicking it again goes back.
  *Where it went:* vendors, biggest first, with a bar, the amount and the number of items. The top 8 show and the rest
  fold into "9 more vendors, $2,240". Clicking a vendor opens its transactions, and a click on one opens FF-54's pop-up.
  An e-transfer is listed by its note ("E-transfer: hedge trimming"), since the name says nothing.
  *Names:* an open vendor shows the spellings it includes and "Same as another vendor?", which saves an FF-15 alias. Each
  saved spelling can be separated again. Bank entries keep their original text.
  *No AI and no made-up groups:* Mike decided this on 2026-12-23. In Miscellaneous, vendor names already explain most of
  the money. Something worth tracking every month becomes a real category instead (FF-28).
  *Goes away:* the date card and the stack of monthly tables. *Done when:* tests cover vendors adding up to the total, two
  spellings as one vendor, separating them again, e-transfers with and without a note, a single month and an empty year.
  Idea 15 in the Dec 2026 UI review. *Design:* `docs/ui/ff-59-category-page.html` (click a month or a vendor) and `.png`.
- [ ] **FF-60 Missing receipts, grouped by who sends the bill.** *(UI)* Medium. **Needs FF-15 first**, for one name per biller.
  The Missing receipts section of `rental_tax_summary.html` lists every expense on its own row, so 56 rows look like 56
  jobs. Group them: one row per biller with the number of bills, the total and one button. Mortgage interest is its own
  group, and vendors with a single bill share a "One-time bills" group. Clicking a name shows its bills. On top: how many
  are missing, how many are done, and the existing tax package download as "Export for accountant".
  *One file for many:* a yearly statement can cover all of a biller's payments: "Add one file for 22". The button says this
  for mortgage interest; for other billers pick "All of them" when adding a file.
  *Several files at once:* choose them together, then say which bill each is for. A month in the file name
  (`bill_2026-02.pdf`) picks the bill; otherwise you choose. No AI.
  *Needs:* today an `ExpenseAttachment` belongs to one expense. Move the file to its own table so several attachments can
  point to it, with a migration that keeps every existing receipt and its web address.
  *Watch out:* removing a receipt from one expense must not delete a file others still use; delete the file with its last
  link. In the tax package zip, put a shared file in once, named after the biller and what it covers. Receipts can still
  be added in closed months. The list keeps its current rule: the selected property and year, CRA category set, no file.
  *Before filing:* Mike checks with an accountant that a yearly lender statement is enough for the interest.
  *Done when:* tests cover one file for many, several files at once, undo, deleting one of several links, the zip, and
  existing receipts after the migration. Idea 16 in the Dec 2026 UI review.
  *Design:* `docs/ui/ff-60-receipts.html` (the buttons work with sample files) and `.png`.
- [ ] **FF-65 Finish the look: the pages nothing else touches.** *(UI)* Medium. Do it last. Rebuild what is left from parts that exist by
  now, with no new design. *Bucket page* (`withholding_category_detail.html`): balance and goal bar from FF-44, then FF-50's
  list locked to the bucket. *Income category page*: FF-59's page, with who paid instead of vendors. *Rental tax drilldown and
  allocation rules, import batch, profile, login and lockout pages*: cards, rows and plain titles from FF-64.
  *Names:* Buckets everywhere (never Withholdings, or Set Aside as a heading), Home (never Dashboard or Category Progress).
  *Remove:* the gradient styles, emoji in titles, and templates no view uses (`add_expense`, `update_expense`, `expenses`;
  check `pdf` and `register`). Unassigned Transactions goes with FF-47 and Forecast with FF-18.
  *Done when:* no template has a gradient or its own colours, a search for "Withholding" in the templates finds no visible
  text, and FF-64's figures check matches. Second half of idea 20 in the Dec 2026 UI review. *Design:* `docs/ui/STYLE.md`,
  `ff-44-bucket-bars.png`, `ff-50-activity-list.png` and `ff-59-category-page.png` in `docs/ui/`.

### Later: insight

- [ ] **FF-22 Reimbursement tracking.** *(Feature)* Mark business expenses reimbursable; match reimbursements; show amount owed.
- [ ] **FF-23 Tags for trips and projects** *(Feature)* (Japan, Wedding, Roof) instead of one-off budget categories,
  with optional funding bucket.
  Adds a tag filter to FF-50. FF-61's "One-time cost" tick stays separate: it only says how to show a rental cost.
- [ ] **FF-24 Bucket goals: on pace or not?** *(Feature)* FF-44 already shows the goal, what's to go, past due and extra money.
  What's left: with a goal and a due date, say how much a month it takes to get there and flag a monthly amount that is too low.
- [ ] **FF-25 Recurring and expected items** *(Feature)* (rent, mortgages, subscriptions, Jenna's contribution); import marks them matched.
- [ ] **FF-26 12-month cash-flow forecast** *(Insight)* from recurring items and bucket schedules.
- [ ] **FF-28 Split Miscellaneous** *(Insight)* (~$4.3k/month): cycling and fitness, home and maintenance, Amazon/household.
  Do it after FF-59, whose vendor list shows what is worth its own category, and set the new limits in FF-63.
- [ ] **FF-29 Subscriptions page:** *(Insight)* recurring vendors, annual cost, new ones and price changes. Builds on FF-15 and
  FF-59's vendor totals.
- [ ] **FF-30 Registered accounts: TFSA/RRSP room tracker.** *(Feature)* Enter each person's CRA contribution room once a
  year (from CRA My Account / Notice of Assessment); the app subtracts contributions as they're recorded (transfers into
  TFSA/RRSP accounts, e.g. the $43,032.76 moved into Wealthsimple TFSA Savings) and shows room left, contributions this
  year and the RRSP deadline. Warns before a transfer would over-contribute. TFSA withdrawals add room back on Jan 1.
- **FF-31 Activity filters and search:** merged into FF-50 (UI days).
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

- 2026-12 **FF-14** One shared bucket-balance function, `home/buckets.py`: balance (transfers in − transfers out − bills
  paid from the bucket) and the month's deposits, payouts and still-to-fund (`month_summary`). Home, the Buckets page,
  each bucket's page, `WithholdingCategory.balance` and the Bank Accounts "unallocated" column all use it; bucket
  numbers on the three pages are unchanged. The old `WithholdingTransaction` ledger is retired: nothing reads or
  writes it, the admin shows its 57 rows read-only. The import's "Contribution" / "Payout (no expense)" boxes became
  one "Paid from bucket" box that tags the expense, as the Add form does. "Unallocated" now matches the Buckets page
  (Dec 23: WS Cash $990 instead of $76,718) (`170f383`).
- 2026-12 **FF-56** Editing an income (the pencil on an income row, e.g. on `/accounts/<id>/`) no longer gives a
  server error: `income_edit` no longer asks `select_related` for the text field `Income.category`. Tests open and save
  the expense, income and transfer edit pages (`5a031ac`).
- 2026-12 **FF-10** `pull_prod.sh [vm-ip]`: the address is optional (default 192.168.1.72); keeps the local
  `db.sqlite3` as `db.sqlite3.local-backup-<date>-<time>` first; copies the prod DB with SQLite's backup so it's whole
  while the site runs, and replaces the local one only after the download checks out (`e687170`, `49ce081`).
  The VM now has a fixed address, 192.168.1.72 (the Starlink router can't reserve one): netplan
  `/etc/netplan/01-finchfinance.yaml` (any `en*` card), cloud-init network config disabled, and the old
  `network-fix.service` (dhclient on `enp0s4`) disabled; the old netplan file is in `/root/50-cloud-init.yaml.old`.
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
