"""The worker limit through the setup CLI, in both supported languages."""
import json

from tests.helpers import IsolatedCase


class WorkerLimitCliTest(IsolatedCase):
    def test_init_config_and_help(self):
        result = self.cli("--init", "--max-workers-in-window", "4")
        self.assertEqual(result.returncode, 0, result.stderr)
        for lang, label, grid in (("en", "workers in window", "2x3 grid"),
                                  ("de", "Worker im Fenster", "2×3-Raster")):
            result = self.cli("--config", "--lang", lang)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertRegex(result.stdout, rf"{label}: +4\n")
            result = self.cli("--help", "--lang", lang)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("--max-workers-in-window N", result.stdout)
            self.assertIn(grid, result.stdout)
        result = self.cli("--config", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["max_workers_in_window"], 4)

    def test_invalid_worker_count_is_a_usage_error(self):
        for value in ("4%", "false", "4.0", "-1", "13"):
            result = self.cli("--init", "--lang", "de", "--max-workers-in-window", value)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("ganze Zahl von 1 bis 12", result.stderr)

class GalleryCliTest(IsolatedCase):
    def test_show_and_gallery_dispatch_outside_rex(self):
        import os
        path = os.path.realpath(os.path.join(self.tmp, "draft.png"))
        self.write(path, "example")
        shown = self.cli("--show", "--caption", "Round 1", path)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(self.cli("--gallery", "--path").stdout, shown.stdout)
        self.assertEqual(self.cli("--gallery", "list").stdout.strip(), path + " · Round 1")
        self.assertEqual(self.cli("--gallery", "clear").returncode, 0)
        self.assertEqual(self.cli("--gallery", "list").stdout, "")
