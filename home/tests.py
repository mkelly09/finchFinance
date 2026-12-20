import tempfile
from datetime import timedelta
from pathlib import Path

from axes.models import AccessAttempt
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from home.models import ExpenseAttachment


class ReceiptAccessTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        media = Path(tmp.name) / "media"
        media.mkdir()
        (media / "Gardens_$337.60.png").write_bytes(b"receipt")
        (Path(tmp.name) / "secret.txt").write_bytes(b"secret")
        overrides = override_settings(MEDIA_ROOT=media)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.url = ExpenseAttachment(file="Gardens_$337.60.png").file.url

    def log_in(self):
        self.client.force_login(get_user_model().objects.create_user("tester"))

    def test_logged_out_is_sent_to_login_uncached(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/accounts/login/"))
        self.assertIn("no-store", response["Cache-Control"])

    def test_logged_in_gets_file_uncached(self):
        self.log_in()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"receipt")
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_missing_file_is_404(self):
        self.log_in()
        self.assertEqual(self.client.get("/receipts/missing.pdf").status_code, 404)

    def test_files_outside_media_are_refused(self):
        self.log_in()
        for path in ("../secret.txt", "%2e%2e/secret.txt"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(f"/receipts/{path}").status_code, 400)


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class LoginLimitTests(TestCase):
    LOGIN = "/accounts/login/"

    def setUp(self):
        get_user_model().objects.create_superuser("owner", password="right-password")

    def attempt(self, password, ip="203.0.113.5", username="owner", url=LOGIN):
        return self.client.post(
            url, {"username": username, "password": password}, HTTP_CF_CONNECTING_IP=ip)

    def lock(self, **kwargs):
        return [self.attempt("wrong", **kwargs).status_code for _ in range(5)]

    def test_fifth_failure_locks_even_the_right_password(self):
        self.assertEqual(self.lock(), [200, 200, 200, 200, 429])
        response = self.attempt("right-password")
        self.assertContains(response, "Too many failed sign-ins", status_code=429)

    def test_login_page_still_loads_for_passkeys_when_locked(self):
        self.lock()
        response = self.client.get(self.LOGIN, HTTP_CF_CONNECTING_IP="203.0.113.5")
        self.assertContains(response, "passkey-login-btn")

    def test_other_visitors_are_not_locked(self):
        self.lock()
        self.assertEqual(self.attempt("right-password", ip="198.51.100.7").status_code, 302)

    def test_admin_login_is_not_a_second_way_in(self):
        for method in (self.client.get, self.client.post):
            response = method("/admin/login/")
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response["Location"].startswith(self.LOGIN))

    def test_switching_usernames_does_not_help(self):
        codes = [self.attempt("wrong", username=f"user{n}").status_code for n in range(5)]
        self.assertEqual(codes[-1], 429)

    def test_ipv6_network_counts_as_one_visitor(self):
        codes = [self.attempt("wrong", ip=f"2001:db8::{n}").status_code for n in range(1, 6)]
        self.assertEqual(codes[-1], 429)

    def test_trying_during_lockout_does_not_extend_it(self):
        self.lock()
        before = list(AccessAttempt.objects.values_list("attempt_time", flat=True))
        self.assertEqual(self.attempt("wrong").status_code, 429)
        self.assertEqual(list(AccessAttempt.objects.values_list("attempt_time", flat=True)), before)

    def test_lock_expires_after_15_minutes(self):
        self.lock()
        for minutes, expected in ((14, 429), (16, 302)):
            AccessAttempt.objects.update(attempt_time=timezone.now() - timedelta(minutes=minutes))
            self.assertEqual(self.attempt("right-password").status_code, expected)

    def test_success_clears_earlier_failures(self):
        for _ in range(4):
            self.attempt("wrong")
        self.assertEqual(self.attempt("right-password").status_code, 302)
        self.client.logout()
        self.assertEqual(self.attempt("wrong").status_code, 200)

    def test_wrong_password_shows_message(self):
        self.assertContains(self.attempt("wrong"), "Wrong username or password")
