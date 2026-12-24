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

    def test_a_read_cut_short_by_its_size_is_not_a_load(self):
        cut = {"type": "text", "file": {"filePath": "/repo/tdd/SKILL.md", "startLine": 1, "numLines": 20, "totalLines": 40}}
        self.assertEqual(self.loaded(log.tool_use("Read", {"file_path": "/repo/tdd/SKILL.md"}), log.tool_result(toolUseResult=cut)), set())

    def test_a_full_read_by_a_subagent_whose_log_leaves_out_the_details_is_a_load(self):
        self.assertEqual(self.loaded(log.tool_use("Read", {"file_path": "/repo/tdd/SKILL.md"}), log.tool_result()), {"tdd"})

    def test_without_details_a_part_a_failure_or_no_answer_is_not_a_load(self):
        read = log.tool_use("Read", {"file_path": "/repo/tdd/SKILL.md"})
        part = log.tool_use("Read", {"file_path": "/repo/tdd/SKILL.md", "limit": 5})
        for lines in ([part, log.tool_result()], [read, log.tool_result(failed=True)], [read], [read, log.tool_result("toolu_9")]):
            with self.subTest(lines):
                self.assertEqual(self.loaded(*lines), set())

    def test_printing_the_whole_file_with_cat_is_a_load(self):
        both = log.tool_use("Bash", {"command": "cat ~/.claude/skills/tdd/SKILL.md ~/.claude/skills/clean-code/SKILL.md"})
        self.assertEqual(self.loaded(both, log.tool_result()), BOTH)
        tdd, clean = "~/.claude/skills/tdd/SKILL.md", '"$HOME/.claude/skills/clean-code/SKILL.md"'
        for command in ("cat %s; echo ---; cat %s", "cat %s && cat %s", "cat %s %s 2>/dev/null", "cat %s %s 2>&1", "(cat %s; cat %s)", "cd /repo && cat %s\ncat %s"):
            with self.subTest(command):
                self.assertEqual(self.loaded(log.tool_use("Bash", {"command": command % (tdd, clean)}), log.tool_result()), BOTH)
        braces = log.tool_use("Bash", {"command": "cat ~/.claude/skills/{tdd,clean-code}/SKILL.md"})
        self.assertEqual(self.loaded(braces, log.tool_result()), BOTH)
        for command in ("cat ~/.claude/skills/tdd/SKILL.md | head -5", "cat a.md ~/.claude/skills/tdd/SKILL.md | head -5", "ls ~/.claude/skills/tdd/SKILL.md", "cat > tdd/SKILL.md"):
            with self.subTest(command):
                self.assertEqual(self.loaded(log.tool_use("Bash", {"command": command}), log.tool_result()), set())

    def test_writing_a_skill_file_is_not_a_load(self):
        for tool in ("Edit", "Write"):
            with self.subTest(tool):
                self.assertEqual(self.loaded(log.tool_use(tool, {"file_path": "/repo/tdd/SKILL.md"}), log.tool_result()), set())

    def test_a_read_that_asks_for_all_lines_by_number_is_a_load(self):
        read = log.tool_use("Read", {"file_path": "/repo/tdd/SKILL.md", "offset": 1, "limit": 2000})
        self.assertEqual(self.loaded(read, log.tool_result()), {"tdd"})

    def test_loads_of_different_kinds_add_up(self):
        self.assertEqual(self.loaded(log.skill_opened("tdd"), log.file_read("/repo/clean-code/SKILL.md")), BOTH)

    def test_a_record_with_empty_fields_does_not_hide_the_others(self):
        empty = log.line(type="user", isMeta=True, message={"content": None}, toolUseResult={"file": None}, note="SKILL.md Base directory for this skill")
        self.assertEqual(self.loaded(empty, log.skill_opened("tdd")), {"tdd"})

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
