# UI style guide

For every *(UI)* item in `ROADMAP.md`. Read this first, then open the item's mock-up in this folder.

- **The mock-up is the target.** `ff-NN-*.html` is working HTML and CSS: copy its layout, sizes and colours. The `.png`
  beside it is how it should look. Numbers and names in the mock-ups are made up; take real ones from the view.
- **Copy the look, not the script.** The mock-ups work out totals in JavaScript only so they can be clicked. In the app,
  totals come from the Django view.
- **Desktop first.** Mike uses the desktop about 90% of the time. Get 1440px right, then check the phone.
- **Stay in scope.** Restyle only the screen the item names. Other pages change with their own items, and FF-65 does the rest.
- **Figures stay the same** unless the item says otherwise. Check with FF-64's figures check before and after.

## Colours: one job each

| Token | Value | Use |
|---|---|---|
| `--ui-ink` | `#1d2a2f` | Text and numbers |
| `--ui-soft` | `#54646a` | Labels, dates, secondary text |
| `--ui-page` | `#eef2f0` | Page background |
| `--ui-card` | `#fdfefe` | Cards |
| `--ui-line` | `#dde4e1` | Borders and dividers |
| `--ui-go` | `#1f6f5c` | Buttons, links, progress, done |
| `--ui-go-soft` | `#dcebe5` | Selected item, small status label |
| `--ui-new` | `#6cc7ac` | The part of a bar added this month |
| `--ui-warn` | `#8a5a00` | Not done yet, or close to a limit |
| `--ui-bad` | `#b3372b` | Over a limit or past due, nothing else |

Home bar only: spent `#1f6f5c`, left to spend `#a9cbbf`, set aside `#37566b`, still to set aside `#b7c7d3`,
left over `#e5b53a`.

FF-64 defines the tokens, once, in `home/static/css/finch-ui.css`, with new classes prefixed `ui-`. Don't add to the old gradient
styles, and don't put colours in templates or views.

## Type and layout

- Inter, falling back to the system font. Page title 24px bold, section title 18px bold, text 16px, small text 13 to 14px.
  The one main number on a screen is 52px bold (46px on a phone).
- Numbers use `font-variant-numeric: tabular-nums` and line up on the right.
- Cards: 14px corners, 1px border, 20px padding, no shadow, no gradient, no coloured header bar, no emoji.
- Lists are rows with a thin divider: name with small grey detail under it on the left, amount on the right.
- Anything you tap is at least 44px high and works with the keyboard.

## Graphs

Every graph uses the shared theme from FF-57. Hover the graphs in `ff-58-net-worth.html` to see how they behave.

| What | Colour |
|---|---|
| Net worth, and any graph with a single total | `#1d2a2f` |
| Homes (after mortgages) | `#3a6fb0` |
| Investments | `#1f8a68` |
| Cash | `#d99a1c` |
| Mortgage or other debt | `#54646a` |

- A colour belongs to one thing and never changes between graphs. Stack them homes, cash, investments, from the bottom:
  that order was checked for colour blindness. Money in and out graphs use `--ui-go` for in and `--ui-soft` for out.
- Lines are straight and 2px, with no fill under them. Markers are 9px with a 2px white ring, or 6px and no ring on small
  graphs. The one you point at grows. Bars are at most 24px wide with a 2px gap between parts.
- The pop-up finds the nearest month, so you never have to hit the dot. It shows the month, each part, the total, and the
  change from the month before. It sits clear of the line. Tap and arrow keys work too.
- Thin grey gridlines, short labels (`$580K`), one scale per graph. Bars start at $0; lines may start higher.
- Two or more things in a graph need a legend. Bars replace pies. Every figure is also in a table on the page.

## Shared parts: build once, then reuse

Look for the part in the app before making a new one. The item in the middle column builds it.

| Part | Built by | Used again by |
|---|---|---|
| Colours, card, list row, bar, buttons, switch, "⋯" menu, pop-up, "saved, Undo" message | FF-64 | Every screen |
| Money and date filters | FF-52 | Every screen |
| Month picker | FF-51 | Home, Activity, Buckets, property and rental tax pages |
| Bucket balance, this month's deposits, still to fund | FF-14 | FF-44, FF-42, FF-53, FF-62, bucket page |
| The month's totals | FF-41 | Home (FF-42), close (FF-53), FF-21 |
| Over-limit colour rule, category groups | FF-46 | FF-53, FF-63 |
| Edit pop-up | FF-54 | Every list of transactions; FF-39 and FF-61 add fields to it |
| Transaction list with search and filters | FF-50 | Account page (FF-55), bucket page (FF-65), links from FF-53 |
| Limit box with 3-month average | FF-63 | "Set a limit" on the category page (FF-59) |
| Graphs | FF-57 | FF-58, FF-59, FF-61, income page (FF-65) |
| One name per vendor | FF-15 | FF-48, FF-49, FF-59, FF-60 |

## Words and numbers

- Plain names: Buckets (not Withholdings), Left over, Left to spend, Set aside, Money in.
- `$1,234.56` in lists and `$1,234` in summaries. Negatives are `−$1,234.56`. Dates are `Dec 16`, or `Nov 30, 2025` in
  another year. Use the filters from FF-52.
- Never rely on colour alone: pair it with a word or a check mark.

## Tools (FF-64)

- **The parts:** open `/ui-parts/` in the app (not in the menu) to see each shared part with its markup in
  `home/templates/ui_parts.html`. Classes start with `ui-`; put `class="ui"` on the outer element of a restyled screen.
- **Figures check:** `python manage.py figures_check --out figures/before.txt` before the change, the same with
  `after.txt` after it, then `python manage.py figures_check --compare figures/before.txt figures/after.txt`. It reads
  the local database only and changes nothing. `figures/` is in .gitignore: the files hold real figures.
- **Screenshots:** with `python manage.py runserver` running, `python manage.py screenshots "?month=2026-12"
  docs/ui/ff-42-43-46-home-page.html` saves the page and the mock-up at 1440px and 390px to `screenshots/` (ignored).
  It needs `pip install -r requirements-dev.txt` and `python -m playwright install chromium` once, on your computer only.
  In Git Bash, write page paths without the leading slash.

## Before you call it done

1. Take screenshots of the page at 1440px and 390px wide and compare them with the mock-up.
2. On the phone size, nothing scrolls sideways and no amount is cut off.
3. Try an empty month, a negative result and a long category name.
4. Put the before and after screenshots in front of Mike. Use made-up data for any that go in the repo or a PR.
