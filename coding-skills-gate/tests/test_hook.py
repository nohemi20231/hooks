"""A tool call and a session log go in, a decision comes out."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import log_lines as log  # noqa: E402
from codegate.hook import ALLOW, BLOCK, Machine, answer, run, this_machine  # noqa: E402
from repos import make_repo, write  # noqa: E402

ENTRY = os.path.join(os.path.dirname(HERE), "coding-skills-gate.py")
BOTH_OPENED = [log.skill_opened("tdd"), log.skill_opened("clean-code")]


class Decision(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.repo = make_repo(os.path.join(self.root, "app"), "old.py")
        self.log = os.path.join(self.root, "logs", "session.jsonl")
        self.machine = Machine(home=self.root, temp_folders=[os.path.join(self.root, "temp-area")])
        self.install("tdd", "clean-code")
        self.write_log()

    def install(self, *names, folder=".claude/skills"):
        for name in names:
            write(self.root, "%s/%s/SKILL.md" % (folder, name))

    def write_log(self, *lines, agent=None):
        name = "session/subagents/agent-%s.jsonl" % agent if agent else "session.jsonl"
        write(os.path.dirname(self.log), name, "".join(lines))

    def ask(self, tool, tool_input, **fields):
        return answer({"tool_name": tool, "tool_input": tool_input, "cwd": self.repo, "transcript_path": self.log, **fields}, self.machine)

    def edit(self, name="old.py", **fields):
        return self.ask("Edit", {"file_path": os.path.join(self.repo, name), "old_string": "a", "new_string": "b"}, **fields)

    def test_a_code_edit_is_stopped_and_both_missing_skills_are_named(self):
        decision = self.edit()
        self.assertTrue(decision.blocks)
        self.assertEqual(decision.text, (
            "Open tdd (%s/.claude/skills/tdd/SKILL.md) and clean-code (%s/.claude/skills/clean-code/SKILL.md) first, "
            "with the Skill tool, or Read or a plain cat of the whole file, then retry old.py." % (self.root, self.root)))

    def test_only_the_missing_skill_is_named(self):
        self.write_log(log.skill_opened("tdd"))
        decision = self.edit()
        self.assertTrue(decision.blocks)
        self.assertIn("clean-code", decision.text)
        self.assertNotIn("tdd", decision.text)

    def test_a_code_edit_passes_once_both_are_loaded(self):
        self.write_log(*BOTH_OPENED)
        self.assertFalse(self.edit().blocks)

    def test_the_answer_reaches_claude_code_as_an_exit_code_and_one_line(self):
        call = {"tool_name": "Edit", "tool_input": {"file_path": self.repo + "/old.py"}, "cwd": self.repo, "transcript_path": self.log}
        stopped, passed = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(stopped):
            self.assertEqual(run(json.dumps(call), self.machine), BLOCK)
        self.assertEqual(BLOCK, 2)
        self.assertRegex(stopped.getvalue(), r"\AOpen tdd .*\n\Z")
        self.write_log(*BOTH_OPENED)
        with contextlib.redirect_stderr(passed), contextlib.redirect_stdout(passed):
            self.assertEqual(run(json.dumps(call), self.machine), ALLOW)
        self.assertEqual((ALLOW, passed.getvalue()), (0, ""))

    def test_the_scratchpad_of_the_session_is_never_stopped(self):
        self.assertFalse(self.edit(scratchpad_dir=self.root).blocks)

    def test_the_temp_folders_of_this_machine_are_known(self):
        self.assertLessEqual({"/tmp", "/var/folders", tempfile.gettempdir()}, set(this_machine().temp_folders))

    def test_a_docs_edit_is_never_stopped_and_says_nothing(self):
        decision = self.edit("README.md")
        self.assertEqual((decision.blocks, decision.text), (False, ""))

    def test_new_files_and_notebooks_are_checked_too(self):
        self.assertTrue(self.ask("Write", {"file_path": self.repo + "/new.sh", "content": "echo"}).blocks)
        self.assertTrue(self.ask("Write", {"file_path": self.repo + "/tool", "content": "#!/bin/sh\n"}).blocks)
        self.assertTrue(self.ask("NotebookEdit", {"notebook_path": self.repo + "/a.ipynb", "new_source": "x"}).blocks)

    def test_a_commit_with_code_is_checked(self):
        write(self.repo, "old.py")
        self.assertTrue(self.ask("Bash", {"command": "git commit -am one"}).blocks)
        self.write_log(*BOTH_OPENED)
        self.assertFalse(self.ask("Bash", {"command": "git commit -am one"}).blocks)

    def test_a_commit_of_docs_and_any_other_command_pass(self):
        write(self.repo, "README.md")
        self.assertFalse(self.ask("Bash", {"command": "git commit -am one"}).blocks)
        self.assertFalse(self.ask("Bash", {"command": "python3 old.py"}).blocks)

    def test_a_subagent_is_judged_by_its_own_log(self):
        self.write_log(*BOTH_OPENED)
        self.write_log(log.skill_opened("tdd"), agent="a1")
        decision = self.edit(agent_id="a1", agent_type="general-purpose")
        self.assertTrue(decision.blocks)
        self.assertIn("clean-code", decision.text)
        self.write_log(*BOTH_OPENED, agent="a1")
        self.assertFalse(self.edit(agent_id="a1", agent_type="general-purpose").blocks)

    def test_a_load_in_a_subagent_does_not_count_for_the_session(self):
        self.write_log(*BOTH_OPENED, agent="a1")
        self.assertTrue(self.edit().blocks)

    def test_a_fork_holds_what_the_session_loaded_and_what_it_loads_itself(self):
        self.write_log(log.skill_opened("tdd"))
        self.write_log(log.skill_opened("clean-code"), agent="f1")
        self.assertFalse(self.edit(agent_id="f1", agent_type="fork").blocks)

    def test_a_skill_that_is_not_installed_is_not_demanded(self):
        self.machine = Machine(home=self.root + "/nobody", temp_folders=[])
        self.assertFalse(self.edit().blocks)

    def test_a_skill_offered_by_a_plugin_or_by_the_project_is_installed(self):
        self.machine = Machine(home=self.root + "/nobody", temp_folders=[])
        self.write_log(log.skill_listing("design-skills:tdd"))
        self.assertIn("tdd", self.edit().text)
        write(self.repo, ".claude/skills/clean-code/SKILL.md")
        self.assertIn("clean-code", self.edit().text)

    def test_without_a_log_the_edit_passes_and_says_so_in_one_line(self):
        os.remove(self.log)
        decision = self.edit()
        self.assertFalse(decision.blocks)
        self.assertIn("not checked", decision.text)
        self.assertNotIn("\n", decision.text)

    def test_a_subagent_without_a_log_passes_and_says_so(self):
        decision = self.edit(agent_id="gone", agent_type="general-purpose")
        self.assertFalse(decision.blocks)
        self.assertIn("not checked", decision.text)

    def test_a_command_that_cannot_be_read_passes_and_says_so(self):
        decision = self.ask("Bash", {"command": "git commit -m 'open"})
        self.assertFalse(decision.blocks)
        self.assertIn("not checked", decision.text)


class EntryScript(unittest.TestCase):

    def run_entry(self, text):
        return subprocess.run([sys.executable, "-I", ENTRY], input=text, capture_output=True, text=True)

    def test_a_broken_call_never_stops_the_work(self):
        for text in ("", "not json", "[]", '{"tool_name": "Edit"}'):
            with self.subTest(text):
                done = self.run_entry(text)
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                self.assertIn("not checked", json.loads(done.stdout)["systemMessage"])

    def test_a_tool_that_writes_no_code_gets_no_answer(self):
        done = self.run_entry('{"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": "/"}')
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
