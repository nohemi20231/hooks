"""Session log lines in the shapes Claude Code 2.1.358 writes, with made-up ids and no real text."""
import json


def line(**fields):
    return json.dumps(fields) + "\n"


def user_text(text, **fields):
    return line(type="user", message={"role": "user", "content": [{"type": "text", "text": text}]}, **fields)


def skill_opened(name, folder="/home/me/.claude/skills"):
    """What a Skill call and a typed slash command both leave: the skill's own text."""
    return user_text("Base directory for this skill: %s/%s\n\n# The skill\n..." % (folder, name), isMeta=True)


def skill_refused(name):
    result = {"type": "tool_result", "tool_use_id": "toolu_1", "is_error": True, "content": "refused: %s" % name}
    return line(type="user", message={"role": "user", "content": [result]}, toolUseResult="Error: refused")


def skill_listing(*names):
    return line(type="attachment", attachment={"type": "skill_listing", "names": list(names), "content": "..."})


def skills_after_compact(*names):
    skills = [{"name": name, "path": "userSettings:" + name, "content": "..."} for name in names]
    return line(type="attachment", attachment={"type": "invoked_skills", "skills": skills})


def file_read(path, first=1, lines=40, total=40):
    result = {"type": "tool_result", "tool_use_id": "toolu_2", "content": "1\t---"}
    file = {"filePath": path, "content": "---\n", "startLine": first, "numLines": lines, "totalLines": total}
    return line(type="user", message={"role": "user", "content": [result]}, toolUseResult={"type": "text", "file": file})


def printed(text):
    """A command whose output quotes a skill's text."""
    result = {"type": "tool_result", "tool_use_id": "toolu_3", "content": text}
    return line(type="user", message={"role": "user", "content": [result]}, toolUseResult={"stdout": text})
