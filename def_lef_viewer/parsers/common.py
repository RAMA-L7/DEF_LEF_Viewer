"""Shared streaming parsing utilities for DEF/LEF (including .gz files)."""

from __future__ import annotations

import gzip
import re
from pathlib import Path
from typing import Iterator, Union

INT_PAIR_RE = re.compile(r"\(\s*(-?\d+)\s+(-?\d+)\s*\)")
FLOAT_NUM_RE = re.compile(r"-?[0-9]*\.?[0-9]+")
RECT_COORDS_RE = re.compile(
    r"RECT\s+(-?[0-9]*\.?[0-9]+)\s+(-?[0-9]*\.?[0-9]+)\s+(-?[0-9]*\.?[0-9]+)\s+(-?[0-9]*\.?[0-9]+)"
)
DEF_RECT_RE = re.compile(
    r"RECT\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)"
)


def strip_comment(line: str) -> str:
    """Strip DEF/LEF '#' comments outside double-quoted strings."""
    in_quotes = False
    for idx, ch in enumerate(line):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == "#" and not in_quotes:
            return line[:idx]
    return line


def iter_clean_lines(path: Union[str, Path]) -> Iterator[str]:
    """Stream comment-stripped, non-empty lines from plain or .gz DEF/LEF files."""
    p = Path(path)
    opener = gzip.open if p.suffix.lower() == ".gz" else open
    with opener(p, "rt", encoding="utf-8", errors="ignore") as f:
        for raw in f:
            cleaned = strip_comment(raw).strip()
            if cleaned:
                yield cleaned


def collect_semicolon_statement(first_line: str, line_iter: Iterator[str]) -> str:
    """Join lines from a streaming iterator until a ';' terminator is reached."""
    if ";" in first_line:
        return first_line
    parts = [first_line]
    for nxt in line_iter:
        parts.append(nxt)
        if ";" in nxt:
            break
    return " ".join(parts)
