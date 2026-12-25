"""Translate positions in the regex scanner back to the input files."""

import re
from bisect import bisect_right
from dataclasses import dataclass
from operator import attrgetter

from arxitex.types import SourceSpan


@dataclass
class _Fragment:
    start: int
    file: str | None
    offset: int


class SourceMap:
    """Track flattening and comment removal separately, once per parse."""

    def __init__(self):
        self._length = 0
        self._fragments: list[_Fragment] = []
        self._deletions: list[list[tuple[int, int]]] = []

    def append(self, text: str, file: str | None = None, offset: int = 0):
        """Record a copied slice, or a generated fragment with no source file."""
        if text:
            self._fragments.append(_Fragment(self._length, file, offset))
            self._length += len(text)

    def record_deletions(self, pattern: re.Pattern, text: str):
        # Each pass uses the coordinates produced by the previous pass.
        skipped = 0
        changes = []
        for match in pattern.finditer(text):
            position = match.start() - skipped
            skipped += match.end() - match.start()
            changes.append((position, skipped))
        self._deletions.append(changes)

    def _locate(self, position: int) -> tuple[str | None, int]:
        for changes in reversed(self._deletions):
            index = bisect_right(changes, position, key=lambda change: change[0])
            if index:
                position += changes[index - 1][1]
        index = bisect_right(self._fragments, position, key=attrgetter("start"))
        fragment = self._fragments[index - 1]
        return fragment.file, fragment.offset + position - fragment.start

    def span(self, start: int, end: int) -> SourceSpan | None:
        # Map the final included character. The next one might belong to a
        # different file, or follow a comment or a CRLF.
        file, first = self._locate(start)
        last_file, last = self._locate(end - 1)
        if file is None or file != last_file:
            return None
        return SourceSpan(file=file, start=first, end=last + 1)
