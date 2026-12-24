"""Which skills a session log shows as loaded."""
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import log_lines as log  # noqa: E402
from codegate.loads import listed_skills, loaded_skills  # noqa: E402

BOTH = {"tdd", "clean-code"}


class SkillsInALog(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "session.jsonl")

    def write(self, *lines):
        with open(self.path, "w", encoding="utf-8") as f:
            f.writelines(lines)

    def loaded(self, *lines):
        self.write(*lines)
        return loaded_skills(self.path, BOTH)

    def test_a_skill_opened_by_the_tool_or_by_a_typed_command_is_loaded(self):
        self.assertEqual(self.loaded(log.skill_opened("tdd"), log.skill_opened("clean-code")), BOTH)

    def test_a_skill_from_a_plugin_is_loaded(self):
        self.assertEqual(self.loaded(log.skill_opened("tdd", "/home/me/.claude/plugins/design-skills/1.0/skills")), {"tdd"})

    def test_a_skill_brought_back_after_a_compact_is_loaded(self):
        self.assertEqual(self.loaded(log.skills_after_compact("design-skills:tdd", "blueprint", "clean-code")), BOTH)

    def test_a_full_read_of_the_skill_file_is_a_load(self):
        self.assertEqual(self.loaded(log.file_read("/repo/skills/tdd/SKILL.md")), {"tdd"})

    def test_a_partial_read_is_not_a_load(self):
        self.assertEqual(self.loaded(log.file_read("/repo/skills/tdd/SKILL.md", first=10, lines=5),
                                     log.file_read("/repo/skills/tdd/SKILL.md", lines=20)), set())

    def test_reading_another_file_of_the_skill_is_not_a_load(self):
        self.assertEqual(self.loaded(log.file_read("/repo/skills/tdd/README.md"), log.file_read("/repo/tdd-notes/SKILL.md")), set())

    def test_a_name_in_a_list_in_printed_text_or_typed_by_the_user_is_not_a_load(self):
        text = "Base directory for this skill: /home/me/.claude/skills/tdd\n"
        self.assertEqual(self.loaded(log.skill_listing("tdd", "clean-code"), log.printed(text), log.user_text(text)), set())

    def test_a_refused_skill_call_is_not_a_load(self):
        self.assertEqual(self.loaded(log.skill_refused("tdd")), set())

    def test_a_skill_with_a_similar_name_is_not_the_same_skill(self):
        self.assertEqual(self.loaded(log.skill_opened("tdd-extra"), log.skills_after_compact("my-clean-code")), set())

    def test_a_half_written_line_is_skipped(self):
        self.assertEqual(self.loaded(log.skill_opened("tdd")[:60] + "\n", log.skill_opened("clean-code")), {"clean-code"})

    def test_an_empty_log_shows_nothing(self):
        self.assertEqual(self.loaded(), set())

    def test_a_missing_log_is_an_error_for_the_caller(self):
        with self.assertRaises(OSError):
            loaded_skills(self.path + ".gone", BOTH)

    def test_the_skills_offered_to_the_session_are_listed_by_bare_name(self):
        self.write(log.skill_listing("design-skills:tdd", "blueprint"))
        self.assertEqual(listed_skills(self.path), {"tdd", "blueprint"})

    def test_a_long_log_is_read_quickly(self):
        filler = log.printed("clean-code and tdd " * 5000)
        with open(self.path, "w", encoding="utf-8") as f:
            for _ in range(1000):
                f.write(filler)
            f.write(log.skill_opened("tdd"))
        started = time.perf_counter()
        self.assertEqual(loaded_skills(self.path, BOTH), {"tdd"})
        self.assertLess(time.perf_counter() - started, 1.0)


if __name__ == "__main__":
    unittest.main()
