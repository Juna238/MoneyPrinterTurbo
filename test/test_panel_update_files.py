"""The panel must bring new features to an older install without overwriting the user's own files."""
import io
import os
import tempfile
import unittest
from unittest import mock

import panel


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_urlopen(seen):
    def opener(req, timeout=0):
        name = req.full_url[len(panel.RAW):]
        seen.append(name)
        return _Resp(b"x = 1\n" if name.endswith(".py") else b"from github\n")
    return opener


class SeedFilesTest(unittest.TestCase):
    def run_in(self, tmp, fn):
        seen = []
        with mock.patch.object(panel, "ROOT", tmp), mock.patch.object(panel.urllib.request, "urlopen", _fake_urlopen(seen)):
            fn()
        return seen

    def read(self, tmp, name):
        with open(os.path.join(tmp, *name.split("/")), encoding="utf-8") as f:
            return f.read()

    def test_update_adds_missing_seeds_but_keeps_user_topics(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "topics_long.txt"), "w", encoding="utf-8") as f:
                f.write("my own topic\n")
            seen = self.run_in(tmp, panel.self_update)
            self.assertNotIn("topics_long.txt", seen)
            self.assertEqual(self.read(tmp, "topics_long.txt"), "my own topic\n")
            self.assertEqual(self.read(tmp, "LONG_VIDEO.bat"), "from github\n")

    def test_startup_fetches_only_what_is_missing_on_an_older_studio_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "studio"))
            with open(os.path.join(tmp, "studio", "__init__.py"), "w", encoding="utf-8") as f:
                f.write("# old\n")
            seen = self.run_in(tmp, panel.bootstrap_studio)
            self.assertIn("studio/longvideo.py", seen)
            self.assertIn("topics_long.txt", seen)
            self.assertNotIn("studio/__init__.py", seen)
            self.assertEqual(self.read(tmp, "studio/__init__.py"), "# old\n")
            self.assertEqual(self.run_in(tmp, panel.bootstrap_studio), [])


if __name__ == "__main__":
    unittest.main()
