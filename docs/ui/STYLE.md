# UI style guide

For every *(UI)* item in `ROADMAP.md`. Read this first, then open the item's mock-up in this folder.

- **The mock-up is the target.** `ff-NN-*.html` is working HTML and CSS: copy its layout, sizes and colours. The `.png`
  beside it is how it should look. Numbers and names in the mock-ups are made up; take real ones from the view.
- **Copy the look, not the script.** The mock-ups work out totals in JavaScript only so they can be clicked. In the app,
  totals come from the Django view.
- **Desktop first.** Mike uses the desktop about 90% of the time. Get 1440px right, then check the phone.
- **Stay in scope.** Restyle only the screen the item names. Other pages change with their own items.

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

Define the tokens once in `home/static/css/finch-ui.css`, with new classes prefixed `ui-`. Don't add to the old gradient
styles, and don't put colours in templates or views.

## Type and layout

- Inter, falling back to the system font. Page title 24px bold, section title 18px bold, text 16px, small text 13 to 14px.
  The one main number on a screen is 52px bold (46px on a phone).
- Numbers use `font-variant-numeric: tabular-nums` and line up on the right.
- Cards: 14px corners, 1px border, 20px padding, no shadow, no gradient, no coloured header bar, no emoji.
- Lists are rows with a thin divider: name with small grey detail under it on the left, amount on the right.
- Anything you tap is at least 44px high and works with the keyboard.

## Words and numbers

- Plain names: Buckets (not Withholdings), Left over, Left to spend, Set aside, Money in.
- `$1,234.56` in lists and `$1,234` in summaries. Negatives are `−$1,234.56`. Dates are `Dec 16`, or `Nov 30, 2025` in
  another year. Use the filters from FF-52.
- Never rely on colour alone: pair it with a word or a check mark.

## Before you call it done

1. Take screenshots of the page at 1440px and 390px wide and compare them with the mock-up.
2. On the phone size, nothing scrolls sideways and no amount is cut off.
3. Try an empty month, a negative result and a long category name.
4. Put the before and after screenshots in front of Mike. Use made-up data for any that go in the repo or a PR.
