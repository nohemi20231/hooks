"""Which skills a session log shows as loaded.

A log can be over 100 MB, so the file is searched for a few marks and only the lines that
hold one are parsed. A mark alone proves nothing: a printed log or a listing can hold it
too, so each line must also have the shape that Claude Code writes for a real load.
"""
import json
import mmap
import os
import re

OPENED = re.compile(r"Base directory for this skill: (.+)")
# `cat` with file names, up to the end of the step; what goes on to `head` or `grep` is not whole
PRINTS_FILES = re.compile(r"\bcat((?:[ \t]+[^\s|<>;&()]+)+)[ \t]*(?:2>(?:[ \t]*/dev/null|&1)[ \t]*)?(?=$|[;&)\n]|\|\|)")
ALTERNATIVES = re.compile(r"(?P<start>.*)\{(?P<names>[^{}]+)\}(?P<end>.*)")
LINES_OF_A_READ = 2000                               # what Read returns when it is not told how many


def loaded_skills(log_path, wanted):
    """The names in `wanted` that the log shows as loaded. Raises OSError when there is no log."""
    found = set()
    for loads_in in (_opened_skills, _skills_after_compact, _skill_files_read):
        found |= wanted.intersection(loads_in(log_path))
        if found == wanted:
            break
    return found


def listed_skills(log_path):
    """The bare names of the skills that were offered to the session."""
    listings = (_attachment(record, "skill_listing") for record in _records_with(log_path, b'"skill_listing"'))
    return {bare_name(name) for listing in listings for name in listing.get("names", [])}


def bare_name(skill):
    return skill.rpartition(":")[2]


def _opened_skills(log_path):
    """From the skill's own text, which a Skill call and a typed slash command both leave."""
    records = _records_with(log_path, b"Base directory for this skill")
    texts = (block.get("text", "") for record in records if record.get("isMeta") for block in _blocks(record, "user", "text"))
    return {os.path.basename(opening.group(1).rstrip("/")) for opening in map(OPENED.match, texts) if opening}


def _skills_after_compact(log_path):
    records = (_attachment(record, "invoked_skills") for record in _records_with(log_path, b'"invoked_skills"'))
    return {bare_name(skill.get("name", "")) for record in records for skill in record.get("skills", [])}


def _skill_files_read(log_path):
    """Skills whose whole SKILL.md was read or printed. A part of it is not a load."""
    records = _records_with(log_path, b"SKILL.md")
    asked = [use for record in records for use in _blocks(record, "assistant", "tool_use")]
    return {skill for use in asked for skill in _skills_asked_for(use) if _came_back_whole(log_path, use)}


def _skills_asked_for(use):
    """The skills whose file a tool call reads."""
    paths = PATHS_READ_BY.get(use.get("name"), lambda given: [])(use.get("input", {}))
    folders = (os.path.split(path.strip("'\"")) for path in paths)
    return {os.path.basename(folder) for folder, name in folders if name == "SKILL.md"}


def _printed_paths(command):
    words = (word for step in PRINTS_FILES.finditer(command) for word in step.group(1).split())
    return [path for word in words for path in _alternatives(word)]


def _alternatives(word):
    """`skills/{a,b}/SKILL.md` as its two paths."""
    choice = ALTERNATIVES.fullmatch(word)
    return [choice["start"] + name + choice["end"] for name in choice["names"].split(",")] if choice else [word]


PATHS_READ_BY = {
    "Read": lambda given: [given.get("file_path", "")],
    "Bash": lambda given: _printed_paths(given.get("command", "")),
}


def _came_back_whole(log_path, use):
    """Some subagent logs leave out which lines came back; then what was asked for decides."""
    answers = [record for record in _records_with(log_path, use["id"].encode()) if _answers(record, use["id"])]
    given = use["input"]
    asked_for_a_part = given.get("offset", 1) > 1 or given.get("limit", LINES_OF_A_READ) < LINES_OF_A_READ
    return any(_is_whole(record, otherwise=not asked_for_a_part) for record in answers)


def _answers(record, tool_id):
    results = _blocks(record, "user", "tool_result")
    return any(result.get("tool_use_id") == tool_id and not result.get("is_error") for result in results)


def _is_whole(record, otherwise):
    details = record.get("toolUseResult")
    file = details.get("file") if isinstance(details, dict) else None
    return file.get("startLine") == 1 and file.get("numLines") == file.get("totalLines") if file else otherwise


def _blocks(record, sender, kind):
    """The parts of one kind in a message from the user or from the assistant."""
    content = (record.get("message") or {}).get("content") or []
    parts = [{"type": "text", "text": content}] if isinstance(content, str) else content
    return [part for part in parts if part.get("type") == kind] if record.get("type") == sender else []


def _attachment(record, kind):
    attachment = record.get("attachment") or {}
    return attachment if attachment.get("type") == kind else {}


def _records_with(log_path, mark):
    """Every parsed line of the log that holds `mark`."""
    with open(log_path, "rb") as log:
        if os.fstat(log.fileno()).st_size == 0:      # an empty file cannot be mapped
            return
        with mmap.mmap(log.fileno(), 0, access=mmap.ACCESS_READ) as text:
            yield from filter(None, map(_parsed, _lines_with(text, mark)))


def _lines_with(text, mark):
    at = text.find(mark)
    while at >= 0:
        end = text.find(b"\n", at)
        end = len(text) if end < 0 else end
        yield text[text.rfind(b"\n", 0, at) + 1:end]
        at = text.find(mark, end)


def _parsed(line):
    try:
        record = json.loads(line)
    except ValueError:                               # a line that is still being written
        return None
    return record if isinstance(record, dict) else None
