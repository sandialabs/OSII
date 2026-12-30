"""Numbered, page-bounded excerpts from one immutable input window."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Passage:
    start: int
    end: int
    text: str


def split_passages(text: str, page_breaks: list[int], *, limit: int = 480) -> list[Passage]:
    """Keep Python character offsets, including on OCR text with irregular spacing."""
    if any(type(i) is not int or not 0 < i < len(text) for i in page_breaks):
        raise ValueError("Invalid page boundary in saved text.")
    passages = []
    start = 0
    for stop in [*sorted(set(page_breaks)), len(text)]:
        while start < stop:
            end = min(start + limit, stop)
            if end < stop:
                # Prefer a sentence or paragraph break in the second half of the excerpt.
                tail = text[start + limit // 2:end]
                for pattern in (r"(?<=[.!?])\s+|\n\s*\n", r"\s+"):
                    cuts = list(re.finditer(pattern, tail))
                    if cuts:
                        end = start + limit // 2 + cuts[-1].end()
                        break
            raw = text[start:end]
            if excerpt := raw.strip():
                a = start + len(raw) - len(raw.lstrip())
                passages.append(Passage(a, a + len(excerpt), excerpt))
            start = end
    return passages
