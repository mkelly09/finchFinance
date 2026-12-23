"""
Screenshots (FF-64): save pages at desktop (1440px) and phone (390px) width, to put beside a mock-up.

On your own computer only. It needs Playwright, which is in requirements-dev.txt and not on the server:

    pip install -r requirements-dev.txt
    python -m playwright install chromium

Start the local site first (python manage.py runserver), then:

    python manage.py screenshots "/?month=2026-12" /withholdings/
    python manage.py screenshots docs/ui/ff-44-bucket-bars.html     # a mock-up file
    python manage.py screenshots ui-parts/ --widths 1440

In Git Bash, leave out the leading slash (ui-parts/, not /ui-parts/): Git Bash turns /ui-parts/ into a Windows path.

Pictures go to screenshots/ (in .gitignore: pages show real figures). Pages are seen as the first admin user, through a
session made for the run and removed after it.
"""
import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY, get_user_model
from django.contrib.sessions.backends.db import SessionStore
from django.core.management.base import BaseCommand, CommandError


def file_name(target, width):
    """'/?month=2026-12' -> 'home-month-2026-12-1440.png'; 'docs/ui/ff-44-x.html' -> 'mockup-ff-44-x-1440.png'."""
    if target.endswith(".html"):
        slug = "mockup-" + Path(target).stem
    else:
        slug = re.sub(r"[^a-z0-9]+", "-", target.lower()).strip("-") or "home"
        if target.lstrip("/").startswith("?"):
            slug = "home-" + slug if slug != "home" else slug
    return f"{slug}-{width}.png"


class Command(BaseCommand):
    help = "Save pages (or mock-up files) as pictures at 1440px and 390px wide. Needs Playwright and runserver."

    def add_arguments(self, parser):
        parser.add_argument("targets", nargs="+", help="Page paths like /withholdings/, or mock-up .html files.")
        parser.add_argument("--base", default="http://127.0.0.1:8000", help="Where the local site is running.")
        parser.add_argument("--out", default="screenshots", help="Folder for the pictures.")
        parser.add_argument("--widths", default="1440,390", help="Widths in pixels, comma-separated.")

    def handle(self, *args, targets, base, out, widths, **options):
        try:
            from playwright.sync_api import Error as PlaywrightError, sync_playwright
        except ImportError:
            raise CommandError("Playwright isn't installed here. On your own computer run:\n"
                               "  pip install -r requirements-dev.txt\n  python -m playwright install chromium")

        widths = [int(w) for w in widths.split(",")]
        folder = Path(out)
        folder.mkdir(parents=True, exist_ok=True)
        session = self.make_session() if any(not t.endswith(".html") for t in targets) else None
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                context = browser.new_context(device_scale_factor=1)
                if session:
                    context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": session.session_key,
                                          "url": base}])
                page = context.new_page()
                for target in targets:
                    if target.endswith(".html"):
                        path = Path(target).resolve()
                        if not path.exists():
                            raise CommandError(f"No such file: {target}")
                        url = path.as_uri()
                    else:
                        url = base.rstrip("/") + "/" + target.lstrip("/")
                    for width in widths:
                        page.set_viewport_size({"width": width, "height": 900})
                        try:
                            response = page.goto(url, wait_until="networkidle")
                        except PlaywrightError as error:
                            raise CommandError(f"Couldn't open {url}. Is the local site running "
                                               f"(python manage.py runserver)?\n{error}")
                        if response is not None and response.status >= 400:
                            raise CommandError(f"{url} answered {response.status}; no picture saved.")
                        if "/accounts/login" in page.url:
                            raise CommandError(f"{url} asked for a login; the session didn't work.")
                        picture = folder / file_name(target, width)
                        page.screenshot(path=str(picture), full_page=True)
                        self.stdout.write(f"Saved {picture}")
                browser.close()
        finally:
            if session:
                session.delete()

    def make_session(self):
        """A logged-in session for the first admin user, like logging in, so pages open without the login form."""
        User = get_user_model()
        user = User.objects.filter(is_superuser=True).first() or User.objects.first()
        if user is None:
            raise CommandError("There is no user to look at the pages as.")
        session = SessionStore()
        session[SESSION_KEY] = str(user.pk)
        session[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"
        session[HASH_SESSION_KEY] = user.get_session_auth_hash()
        session.create()
        return session
