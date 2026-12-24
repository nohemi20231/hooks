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


def loaded_skills(log_path, wanted):
    """The names in `wanted` that the log shows as loaded. Raises OSError when there is no log."""
    found = set()
    for mark, skills_of in LOAD_RECORDS.items():
        for record in _records_with(log_path, mark):
            found |= wanted & skills_of(record)
            if found == wanted:
                return found
    return found


def listed_skills(log_path):
    """The bare names of the skills that were offered to the session."""
    listings = (_attachment(record, "skill_listing") for record in _records_with(log_path, b'"skill_listing"'))
    return {bare_name(name) for listing in listings for name in listing.get("names", [])}


def bare_name(skill):
    return skill.rpartition(":")[2]


def _opened_skill(record):
    """The skill's own text, which a Skill call and a typed slash command both leave."""
    if record.get("type") != "user" or not record.get("isMeta"):
        return set()
    openings = (OPENED.match(text) for text in _texts(record))
    return {os.path.basename(opening.group(1).rstrip("/")) for opening in openings if opening}


def _skills_after_compact(record):
    return {bare_name(skill.get("name", "")) for skill in _attachment(record, "invoked_skills").get("skills", [])}


def _skill_file_read(record):
    """A read of a whole SKILL.md. A part of it is not a load."""
    result = record.get("toolUseResult")
    file = result.get("file", {}) if isinstance(result, dict) else {}
    folder, name = os.path.split(file.get("filePath", ""))
    whole = file.get("startLine") == 1 and file.get("numLines") == file.get("totalLines")
    return {os.path.basename(folder)} if whole and name == "SKILL.md" else set()


LOAD_RECORDS = {
    b"Base directory for this skill": _opened_skill,
    b'"invoked_skills"': _skills_after_compact,
    b"SKILL.md": _skill_file_read,
}


def _texts(record):
    content = (record.get("message") or {}).get("content", "")
    if isinstance(content, str):
        return [content]
    return [block.get("text", "") for block in content if block.get("type") == "text"]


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
