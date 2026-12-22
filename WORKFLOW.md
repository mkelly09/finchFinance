# finchFinance workflow

How planning, coding and notes fit together. Every Claude working on this project (the Claude
project in Claude Desktop, and Claude Code in PyCharm) follows these rules.

## Single source of truth

| Kind of information | Lives in | Notes |
|---|---|---|
| Tasks, bugs, features, priorities | `ROADMAP.md` (this repo, `main`) | The only task list. History is in git. |
| Detailed rules for how we work | `WORKFLOW.md` (this file) | `CLAUDE.md` points here. |
| Quick-capture ideas | Notion "Inbox" on the finchFinance page | Moved into `ROADMAP.md`, then marked as moved. |
| Deploy/VM notes, account locations, finance rules | Notion finchFinance page | Not code; never put credentials in the repo. |
| Read-only view of the roadmap | Notion "Roadmap (mirror)" section | Generated from `ROADMAP.md`. Don't edit it in Notion. |

## Roles

- **Mike:** decides priorities, reviews and merges PRs, says when something is done.
- **Claude project (Claude Desktop):** planning, spitballing, triage of bugs and features, keeping
  `ROADMAP.md` current, reviewing PRs, larger hand-off tasks.
- **Claude Code (PyCharm):** hands-on coding.
- **Notion:** Mike's notes, ideas inbox and reference material.

## The loop

1. An idea goes into the Notion Inbox or the Claude project chat.
2. In the Claude project it gets triaged into `ROADMAP.md` section 3 (Now, Next, UI days or Later) with the next free FF number.
3. Mike picks the top unticked item in "Now" and asks Claude Code to do it (e.g. "do FF-03").
4. Claude Code works on a branch, ticks the item off in `ROADMAP.md`, moves it to "Recently done"
   with the commit hash, and commits that with the code.
5. Mike merges.

## Rules for Claude Code

- Read `ROADMAP.md` before starting a task, and find the item you're working on.
- Work on a branch, not directly on `main`.
- Update `ROADMAP.md` in the same branch when the item ships (tick, move to "Recently done", update
  "What's built" if the feature set changed). If you find a new bug, add it to section 3 with the next free FF number.
- Don't edit Notion for tasks; the daily sync handles it.

## Daily Notion sync (8 AM Toronto time)

A scheduled Claude task runs every morning and:

1. **Repo → Notion (one way):** copies `ROADMAP.md` from `main` into the "Roadmap (mirror)" section
   of the Notion finchFinance page, with the commit it came from. The mirror leads with a summary table
   (ID, item, phase, type, status) built from the plan items, so every item needs its *(Type)* tag.
2. **Notion Inbox → repo:** any new Inbox items are added to `ROADMAP.md` in a small PR for Mike to
   merge, and marked "→ moved to roadmap (PR #n)" in Notion.

It never deletes Notion content. Items under "Old task list (history)" in Notion are kept for reference only.
