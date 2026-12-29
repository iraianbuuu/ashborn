import subprocess
import tempfile
import unittest
from pathlib import Path

from ui_lint import lint_repo


def git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True
    )


class UiLintTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        git(self.repo, "init", "-q")
        (self.repo / "old.tsx").write_text('<div className="bg-[#ff0000] transition-all" />\n')
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "base")

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, name, text):
        path = self.repo / name
        path.write_text((path.read_text() if path.exists() else "") + text)

    def rules(self):
        return sorted({f.rule for f in lint_repo(self.repo, "HEAD")})

    def test_each_rule_on_added_lines(self):
        self.add(
            "new.tsx",
            "\n".join(
                [
                    '<div className="bg-[#1a2b3c]" />',
                    '<div className="transition-all" />',
                    '<input className="outline-none" />',
                    '<svg viewBox="0 0 1 1"><path /></svg>',
                    "<span>🚀 Launch</span>",
                    '<div className="w-[100vw]" />',
                    'import { FaBeer } from "react-icons/fa";',
                    '<p style={{ fontFamily: "Comic Sans" }} />',
                ]
            )
            + "\n",
        )
        self.assertEqual(
            self.rules(),
            [
                "emoji-icon",
                "focus-removed",
                "font-literal",
                "hard-colour",
                "icon-library",
                "svg-unlabelled",
                "transition-all",
                "viewport-width",
            ],
        )

    def test_old_lines_and_clean_lines_pass(self):
        self.add("old.tsx", '<button className="focus-visible:outline-none focus-visible:ring-2 bg-primary" />\n')
        self.add("ok.css", ":root { --brand: #00aaff; }\n")
        self.add("ok.tsx", 'import { X } from "lucide-react";\n<svg aria-hidden="true" />\n')
        self.assertEqual(self.rules(), [])

    def test_waiver_needs_reason(self):
        self.add(
            "w.tsx", '<div className="bg-[#123456]" /> {/* ui-lint-ignore: brand logo colour from the print spec */}\n'
        )
        self.add("x.tsx", '<div className="bg-[#123456]" /> {/* ui-lint-ignore: */}\n')
        found = lint_repo(self.repo, "HEAD")
        self.assertEqual([f.path for f in found], ["x.tsx"])

    def test_untracked_files_count(self):
        self.add("brand-new.tsx", '<div className="transition-all" />\n')
        self.assertEqual(self.rules(), ["transition-all"])


class GitConfigTest(unittest.TestCase):
    def test_odd_names_and_diff_prefix_settings_still_report(self):
        for setting in ("diff.noprefix", "diff.mnemonicPrefix", "core.quotePath"):
            with self.subTest(setting), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                git(repo, "init", "-q")
                for name in ("my card.tsx", "café.tsx"):
                    (repo / name).write_text("<div />\n")
                git(repo, "add", ".")
                git(repo, "commit", "-qm", "base")
                git(repo, "config", setting, "true")
                for name in ("my card.tsx", "café.tsx", "né w.tsx"):
                    (repo / name).write_text('<div className="transition-all" />\n')
                found = sorted(f.path for f in lint_repo(repo, "HEAD"))
                self.assertEqual(found, ["café.tsx", "my card.tsx", "né w.tsx"])


if __name__ == "__main__":
    unittest.main()
