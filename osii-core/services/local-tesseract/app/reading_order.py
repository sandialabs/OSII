"""Plan the order of existing TSV rows. No recognition or text rewriting here."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from statistics import median
import unicodedata

from .plain import Box, Order, Parts, native_parts


def _append(parts: Parts, group: Parts, separator: str) -> None:
    if parts and group:
        group[0] = (group[0][0], separator)
    parts.extend(group)


def _gap(words: list[Box], horizontal: bool) -> tuple[int, float]:
    spans = sorted((w.y, w.y + w.h) if horizontal else (w.x, w.x + w.w) for w in words)
    gap, cut = 0, 0
    end = spans[0][1]
    for left, right in spans[1:]:
        if left - end > gap:
            gap, cut = left - end, (left + end) / 2
        end = max(end, right)
    return gap, cut


def _visual_lines(words: list[Box], scale: float) -> list[list[Box]]:
    # Tesseract can split one printed line across multiple blocks.
    result = []
    center = 0
    for w in sorted(words, key=lambda w: w.y + w.h / 2):
        y = w.y + w.h / 2
        if not result or y - center > 0.55 * scale:
            result.append([])
            center = y
        result[-1].append(w)
    return [sorted(line, key=lambda w: w.x) for line in result]


def _columns(words: list[Box], scale: float, depth: int = 0) -> list[Parts] | None:
    """Read each column top to bottom only if every column looks like prose."""
    gap, cut = _gap(words, horizontal=False)
    if gap > 1.4 * scale:
        if depth >= 2:
            return None
        left = [w for w in words if w.x < cut]
        right = [w for w in words if w.x >= cut]
        overlap = min(max(w.y + w.h for w in side) for side in (left, right)) - max(
            min(w.y for w in side) for side in (left, right)
        )
        if overlap <= scale:
            return None
        first, second = _columns(left, scale, depth + 1), _columns(right, scale, depth + 1)
        if not first or not second or len(first) + len(second) > 3:
            return None
        return first + second
    if not depth:
        return None
    lines = _visual_lines(words, scale)
    # Avoid turning sparse labels, dates and numeric fields into paragraphs.
    dense = sum(sum(any(c.isalpha() for c in w.text) for w in line) >= 3 for line in lines)
    if dense < 2 or dense < len(lines) * 0.6:
        return None
    parts = []
    for line in lines:
        for i, word in enumerate(line):
            parts.append((word.row, " " if i else "\n" if parts else ""))
    return [parts]


def _flow(words: list[Box], scale: float, depth: int = 0) -> Parts | None:
    """Separate spanning headings and footers before looking for gutters."""
    if len(words) < 12 or depth >= 12:
        return None
    dy, y_cut = _gap(words, horizontal=True)
    if dy >= 2 * scale:
        above = [w for w in words if w.y < y_cut]
        below = [w for w in words if w.y >= y_cut]
        first = _flow(above, scale, depth + 1)
        second = _flow(below, scale, depth + 1)
        if first or second:
            parts = first or native_parts(above)
            _append(parts, second or native_parts(below), "\n\n")
            return parts
        return None
    columns = _columns(words, scale)
    if not columns:
        return None
    parts = []
    for column in columns:
        _append(parts, column, "\n\n")
    return parts


def _grid(
    words: list[Box], horizontal: list[Box], vertical: list[Box], scale: float
) -> Parts | None:
    """Require one complete grid. Partial rules or straddling words are ambiguous."""
    if min(len(horizontal), len(vertical)) < 3:
        return None
    rows = sorted(r.y + r.h / 2 for r in horizontal)
    cols = sorted(r.x + r.w / 2 for r in vertical)
    for edges in (rows, cols):
        if any(b - a < scale for a, b in zip(edges, edges[1:])):
            return None
    # Allow the small gaps at corners left by Tesseract's line removal.
    tolerance = scale / 2
    if any(r.x > cols[0] + tolerance or r.x + r.w < cols[-1] - tolerance for r in horizontal):
        return None
    if any(r.y > rows[0] + tolerance or r.y + r.h < rows[-1] - tolerance for r in vertical):
        return None

    before, after = [], []
    cells = defaultdict(list)
    for word in words:
        if word.y + word.h <= rows[0]:
            before.append(word)
        elif word.y >= rows[-1]:
            after.append(word)
        else:
            row = bisect_right(rows, word.y)
            col = bisect_right(cols, word.x)
            if (
                not 0 < row < len(rows)
                or not 0 < col < len(cols)
                or word.y + word.h > rows[row]
                or word.x + word.w > cols[col]
            ):
                return None
            cells[row, col].append(word)
    if len({r for r, c in cells}) < 2 or len({c for r, c in cells}) < 2:
        return None
    parts = native_parts(before)
    previous = None
    for (row, col), cell in sorted(cells.items()):
        lines = defaultdict(list)
        for word in cell:
            lines[word.line].append(word)
        ordered = sorted(lines.values(), key=lambda line: min(w.y for w in line))
        group = [(w.row, " ") for line in ordered for w in sorted(line, key=lambda w: w.x)]
        group[0] = (group[0][0], "")
        separator = "\n\n" if previous is None else "\t" if previous == row else "\n"
        _append(parts, group, separator)
        previous = row
    _append(parts, native_parts(after), "\n\n")
    return parts


def reading_order(
    words: list[Box],
    rules: list[Box],
    width: int,
    height: int,
    *,
    mode: str,
    language: str,
    psm: int,
) -> Order:
    def original(reason: str | None = None) -> Order:
        return Order(native_parts(words), "native", reason)

    if mode == "native" or not words:
        return original()
    if language != "eng" or psm != 3:
        return original("unsupported_language_or_psm")
    if any(c.isalpha() and "LATIN" not in unicodedata.name(c, "") for w in words for c in w.text):
        return original("unsupported_script")
    if any(not w.inside(width, height) for w in words):
        return original("invalid_geometry")

    scale = median(w.h for w in words)
    horizontal = [r for r in rules if r.w > 0.58 * width and r.h < scale]
    vertical = [r for r in rules if r.h > 4 * scale and r.w < scale]
    if horizontal or vertical:
        parts = _grid(words, horizontal, vertical, scale)
        if not parts:
            return original("ambiguous_grid")
        applied = "ruled_table"
    else:
        parts = _flow(words, scale)
        if not parts:
            return original("no_clear_columns")
        applied = "columns"
    return Order(parts, applied)
