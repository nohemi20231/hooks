"""The decision on one tool call."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Machine:
    home: str
    temp_folders: list


@dataclass(frozen=True)
class Decision:
    blocks: bool
    text: str = ""


def answer(call, machine):
    return Decision(blocks=False)


def main():
    return 0
