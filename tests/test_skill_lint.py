import tempfile
import unittest
from pathlib import Path

from skill_lint import lint, main

ROOT = Path(__file__).resolve().parents[1]


def put(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class SkillLintTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        put(
            self.root,
            "skills/good/SKILL.md",
            "---\nname: good\ndescription: Use when testing.\n---\nSee [ref](references/a.md).\n",
        )
        put(self.root, "skills/good/references/a.md", "ok\n")
        put(self.root, "agents/helper.md", "---\nname: helper\ndescription: Helps.\n---\nbody\n")
        put(self.root, "plugins/cache/mk/plug/1.0/skills/deep/SKILL.md", "---\nname: deep\ndescription: d\n---\n")
        put(self.root, "CLAUDE.md", "| Situation | Use |\n|---|---|\n| a | `good`, `helper`, `plug:deep`, `deep` |\n")

    def tearDown(self):
        self.tmp.cleanup()

    def run_lint(self):
        r = self.root
        return lint([r / "skills"], [r / "agents"], [r / "plugins/cache"], [r / "CLAUDE.md"], set())

    def test_clean_tree_passes(self):
        self.assertEqual(self.run_lint(), [])

    def test_name_mismatch_and_missing_description(self):
        put(self.root, "skills/other/SKILL.md", "---\nname: wrong\n---\n")
        errors = self.run_lint()
        self.assertTrue(any("name 'wrong'" in e for e in errors))
        self.assertTrue(any("no description" in e for e in errors))

    def test_missing_frontmatter(self):
        put(self.root, "skills/bare/SKILL.md", "# no frontmatter\n")
        self.assertTrue(any("frontmatter" in e for e in self.run_lint()))

    def test_broken_relative_link(self):
        put(
            self.root,
            "skills/good/SKILL.md",
            "---\nname: good\ndescription: d\n---\n[x](references/gone.md) [web](https://x.y) [anchor](#top)\n",
        )
        errors = self.run_lint()
        self.assertEqual(len(errors), 1)
        self.assertIn("gone.md", errors[0])

    def test_link_inside_code_fence_ignored(self):
        body = "---\nname: good\ndescription: d\n---\n```md\nSee [REFERENCE.md](REFERENCE.md)\n```\n"
        put(self.root, "skills/good/SKILL.md", body)
        self.assertEqual(self.run_lint(), [])

    def test_agent_name_mismatch(self):
        put(self.root, "agents/builder.md", "---\nname: implementer\ndescription: d\n---\n")
        self.assertTrue(any("builder.md" in e for e in self.run_lint()))

    def test_doc_names_unknown_skill(self):
        put(
            self.root,
            "CLAUDE.md",
            "| Situation | Use |\n|---|---|\n| x | `retired-skill`, `good` |\nprose `not-in-table`\n",
        )
        errors = self.run_lint()
        self.assertEqual(len(errors), 1)
        self.assertIn("retired-skill", errors[0])

    def test_other_tables_ignored(self):
        put(self.root, "CLAUDE.md", "| Repo | Dir |\n|---|---|\n| x | `some-repo` |\n")
        self.assertEqual(self.run_lint(), [])

    def test_ignore_list(self):
        put(self.root, "CLAUDE.md", "| Situation | Use |\n|---|---|\n| x | `chrome-devtools` |\n")
        r = self.root
        self.assertEqual(
            lint([r / "skills"], [r / "agents"], [r / "plugins/cache"], [r / "CLAUDE.md"], {"chrome-devtools"}), []
        )

    def test_command_reads_the_project_and_sets_the_exit_code(self):
        self.assertEqual(main(["--project", str(self.root)]), 0)
        put(self.root, "AGENTS.md", "| Situation | Use |\n|---|---|\n| x | `retired-skill` |\n")
        self.assertEqual(main(["--project", str(self.root)]), 1)

    def test_single_quoted_values_are_read(self):
        put(self.root, "skills/foo-bar/SKILL.md", "---\nname: 'foo-bar'\ndescription: 'It''s here.'\n---\n")
        self.assertEqual(self.run_lint(), [])

    def test_block_description_is_measured_whole(self):
        for mark in (">", "|", ">-"):
            body = f"---\nname: long\ndescription: {mark}\n" + ("  " + "word " * 40 + "\n\n") * 6 + "---\n"
            put(self.root, "skills/long/SKILL.md", body)
            self.assertTrue(any("over 1024" in e for e in self.run_lint()), mark)

    def test_short_block_description_passes_and_an_empty_one_does_not(self):
        put(self.root, "skills/long/SKILL.md", "---\nname: long\ndescription: >\n  Short.\nmodel: x\n---\n")
        self.assertEqual(self.run_lint(), [])
        put(self.root, "skills/long/SKILL.md", "---\nname: long\ndescription: |\n---\n")
        self.assertTrue(any("no description" in e for e in self.run_lint()))

    def test_skills_and_agents_of_this_repo_are_clean(self):
        self.assertEqual(lint([ROOT / "skills"], [ROOT / "agents"], [], [], set()), [])


if __name__ == "__main__":
    unittest.main()
