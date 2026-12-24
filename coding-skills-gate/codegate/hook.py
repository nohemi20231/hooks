"""The decision on one tool call: code waits until the coding skills are loaded.

Claude Code runs the hook before the call and sends it as JSON. Exit code 2 stops the call and
shows the reason to Claude. Whatever goes wrong here lets the call through, with one line that
says so: a broken check must not stop the work.
"""
import glob
import json
import os
import sys
import tempfile
from dataclasses import dataclass

from codegate.commits import committed_files
from codegate.files import is_guarded, repo_of
from codegate.loads import listed_skills, loaded_skills

REQUIRED_SKILLS = ("tdd", "clean-code")
ALLOW, BLOCK = 0, 2


@dataclass(frozen=True)
class Machine:
    """Where the skills are, and which folders hold only temporary files."""
    home: str
    temp_folders: list


@dataclass(frozen=True)
class Decision:
    blocks: bool
    text: str = ""


def main():
    return run(sys.stdin.read(), this_machine())


def this_machine():
    return Machine(home=os.path.expanduser("~"), temp_folders=["/tmp", "/var/tmp", "/var/folders", tempfile.gettempdir()])


def run(text, machine):
    """Give the answer the way Claude Code reads it, and return the exit code."""
    decision = _decision_on(text, machine)
    if decision.blocks:
        print(decision.text, file=sys.stderr)
        return BLOCK
    if decision.text:
        print(json.dumps({"systemMessage": decision.text}))
    return ALLOW


def _decision_on(text, machine):
    try:
        return answer(json.loads(text), machine)
    except Exception as problem:                     # the top of the hook: never stop the work by accident
        return _not_checked(problem)


def answer(call, machine):
    try:
        code = _guarded_files(call, machine)
        missing = _missing_skills(call, code[0], machine) if code else []
    except (OSError, ValueError) as problem:
        return _not_checked(problem)
    return Decision(blocks=True, text=_reason(missing, code[0])) if missing else Decision(blocks=False)


def _guarded_files(call, machine):
    """The code files that this call writes or commits."""
    files, new_text = WRITTEN_BY[call["tool_name"]](call["tool_input"], call["cwd"])
    temp_folders = [*machine.temp_folders, *filter(None, [call.get("scratchpad_dir")])]
    return sorted(path for path in files if is_guarded(path, temp_folders, new_text))


WRITTEN_BY = {
    "Edit": lambda given, cwd: ([os.path.join(cwd, given["file_path"])], ""),
    "Write": lambda given, cwd: ([os.path.join(cwd, given["file_path"])], given["content"]),
    "NotebookEdit": lambda given, cwd: ([os.path.join(cwd, given["notebook_path"])], ""),
    "Bash": lambda given, cwd: (committed_files(given["command"], cwd), ""),
}


def _missing_skills(call, code_file, machine):
    logs = _logs_of(call)
    loaded = set().union(*(loaded_skills(log, set(REQUIRED_SKILLS)) for log in logs))
    not_loaded = [skill for skill in REQUIRED_SKILLS if skill not in loaded]
    where = (_where_installed(skill, machine.home, repo_of(code_file), logs) for skill in not_loaded)
    return list(filter(None, where))


def _logs_of(call):
    """The logs that show what the caller holds.

    A subagent starts empty, so only its own log counts. A fork starts with the session's
    whole conversation, and its own log holds only what came after.
    """
    session_log = call["transcript_path"]
    if not call.get("agent_id"):
        return [session_log]
    own_name = "agent-%s.jsonl" % glob.escape(call["agent_id"])
    own_logs = glob.glob(os.path.join(glob.escape(os.path.splitext(session_log)[0]), "subagents", "**", own_name), recursive=True)
    if not own_logs:
        raise OSError("the subagent has no log")
    return [session_log, *own_logs] if call.get("agent_type") == "fork" else own_logs


def _where_installed(skill, home, repo, logs):
    """The skill as the message names it, with its file when that is known, or None when it is not installed."""
    files = (os.path.join(place, ".claude", "skills", skill, "SKILL.md") for place in (home, repo))
    file = next(filter(os.path.isfile, files), None)
    if file:
        return "%s (%s)" % (skill, file)
    return skill if any(skill in listed_skills(log) for log in logs) else None


def _reason(missing, code_file):
    return "Open %s first, with the Skill tool, or Read or a plain cat of the whole file, then retry %s." % (
        " and ".join(missing), os.path.basename(code_file))


def _not_checked(problem):
    what = " ".join(str(problem).split()) or type(problem).__name__
    return Decision(blocks=False, text="coding-skills-gate: not checked, so the work goes on (%s)" % what)
