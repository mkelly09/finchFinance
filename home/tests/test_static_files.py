"""Static files collect the way the server does it.

deploy.sh runs collectstatic with the manifest storage, which stops on a file that points at
one that doesn't exist (a vendor script's source map, a CSS url()). Then every page that loads
that file fails with a server error, so check it here, where GitHub runs it on every PR.
"""
import tempfile
from io import StringIO

from django.contrib.staticfiles.storage import staticfiles_storage
from django.core.management import call_command
from django.test import SimpleTestCase, override_settings

MANIFEST_STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}


class CollectStaticTests(SimpleTestCase):
    def test_collectstatic_runs_with_the_server_storage(self):
        with tempfile.TemporaryDirectory() as root:
            # Changing STORAGES makes Django set up staticfiles_storage again, before and after.
            with override_settings(STATIC_ROOT=root, STORAGES=MANIFEST_STORAGES):
                call_command("collectstatic", interactive=False, verbosity=0, stdout=StringIO())
                # The chart script every graph page loads is in the manifest, with its hashed name.
                url = staticfiles_storage.url("js/vendor/chart-4.4.7.umd.min.js")
                self.assertRegex(url, r"chart-4\.4\.7\.umd\.min\.[0-9a-f]{12}\.js$")
