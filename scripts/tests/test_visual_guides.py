from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath

SCRIPTS = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

from commands import build_docs, visual_guides  # noqa: E402

GUIDES = ROOT / "docs" / "visual-guides"
PAGES = ("prod-user-guide.html", "dev-user-guide.html", "inference-map.html")


class VisualGuidesTests(unittest.TestCase):
    def test_service_list_matches_the_compose_files(self) -> None:
        self.assertEqual(
            (ROOT / visual_guides.SERVICES_FILE).read_text(encoding="utf-8"),
            visual_guides.render(visual_guides.services(ROOT)),
            "run ./scripts/maintenance.py generate visual-guides",
        )

    def test_every_named_source_still_says_it(self) -> None:
        self.assertEqual(visual_guides.missing_sources(ROOT), [])

    def test_a_moved_fact_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / visual_guides.ASSETS).mkdir(parents=True)
            for name in visual_guides.SOURCE_FILES:
                (root / visual_guides.ASSETS / name).write_text("const X=['a.md|it\\'s here'];\n", encoding="utf-8")
            (root / "a.md").write_text("it's here\n", encoding="utf-8")
            self.assertEqual(visual_guides.missing_sources(root), [])
            (root / "a.md").write_text("moved\n", encoding="utf-8")
            self.assertEqual(len(visual_guides.missing_sources(root)), len(visual_guides.SOURCE_FILES))

    def test_image_updates_do_not_change_the_service_list(self) -> None:
        self.assertEqual(visual_guides.image_repository("ghcr.io/a/b:v1.2@sha256:00"), "ghcr.io/a/b")
        self.assertEqual(visual_guides.image_repository("localhost:5000/a"), "localhost:5000/a")

    def test_pages_load_only_their_own_files(self) -> None:
        for page in PAGES:
            source = (GUIDES / page).read_text(encoding="utf-8")
            self.assertIn("default-src 'none'; script-src 'self';", source)
            for target in re.findall(r'(?:src|href)="([^"]+)"', source):
                self.assertNotRegex(target, r"^(?:[a-z]+:|//)", page)
                if target.startswith("assets/"):
                    self.assertTrue((GUIDES / target).is_file(), f"{page}: {target}")
                    self.assertTrue(build_docs.is_staged(PurePosixPath("docs/visual-guides") / target))
            self.assertTrue(build_docs.is_staged(PurePosixPath("docs/visual-guides") / page))
        self.assertFalse(build_docs.is_staged(PurePosixPath("docs/other.html")))

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_every_story_and_path_is_complete(self) -> None:
        result = subprocess.run(
            ["node", str(SCRIPTS / "tests" / "visual_guides_check.mjs")],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
