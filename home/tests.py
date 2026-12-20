import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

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
