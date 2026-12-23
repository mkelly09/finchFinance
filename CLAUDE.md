# CLAUDE.md

## Workflow
Follow `WORKFLOW.md`: it says where tasks live (`ROADMAP.md`), who does what, and how Notion is kept in sync.

## Roadmap
`ROADMAP.md` is the shared source of truth for what's built, known bugs, in-progress work and next
features. Read it before starting a task, and check "Build order" for what must be done first; work items are numbered FF-01, FF-02, … in section 3. When you finish one, tick it off, move it to "Recently done"
with the commit hash, and update the "What's built" table if the feature set changed.

## UI work
For any roadmap item tagged *(UI)*, read `docs/ui/STYLE.md` and open the mock-up named in the item before you start: look
at the `.png` and read the `.html`. When done, compare screenshots at desktop and phone width with the mock-up.
Any other item that adds or changes a screen follows `docs/ui/STYLE.md` too. Steps for a UI day: `WORKFLOW.md`.

## Project basics
- Django app; nearly all code is in `home/` (`models.py`, `views.py`, `templates/`, `allocation.py`).
- Run locally: `python manage.py runserver` (settings read from `.env`, see `.env.example`).
- Tests: `python manage.py test home` (in `home/tests/`, one file per area; `factories.py` makes test data).
  GitHub runs them on every PR (`.github/workflows/tests.yml`); add tests with each change.
- Prod is a self-hosted VM; `pull_prod.sh` copies the prod DB and media down for local testing.
