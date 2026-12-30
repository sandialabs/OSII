"""Evidence for questions where top-k passage sampling would misstate coverage."""

import json
import math
import re
from calendar import month_name
from collections import Counter, defaultdict
from pathlib import Path

from osii.rag.models import ChatResponse, CitationModel

_YEAR = re.compile(r"(?<!\d)((?:18|19|20)\d{2})(?!\d)")
_MONTHS = {s[:3].lower(): i for i, s in enumerate(month_name) if s}
_WORD = re.compile(r"\b[^\W\d_]+\b")
_ROLES = re.compile(
    r"\bhow many (?:different |distinct |unique )?(?:[\w'-]+ ){0,4}"
    r"(editors?|authors?|chairs?|presidents?|directors?|contributors?|officers?|managers?|publishers?)\b",
    re.IGNORECASE,
)
_SKIP = set(
    """
about after always another around articles available because before between board called
committee community could current during every example following having include including
information issues listed meeting meetings members monthly neighborhood newsletter office
other people please president previous provide questions received reports should several
someone something submit through together would annual association should without
""".split()
)
_MAX_BYTES = 128 * 1024 * 1024


def _date(path):
    # Prefer a year folder to incidental years mentioned in the body.
    match = _YEAR.search(path)
    if not match:
        return None
    words = re.findall(r"[a-z]+", Path(path).stem.lower())
    month = next(
        (
            _MONTHS[w[:3]]
            for w in words
            if w[:3] in _MONTHS and month_name[_MONTHS[w[:3]]].lower().startswith(w)
        ),
        0,
    )
    return int(match[1]), month


def _label(when):
    y, m = when
    return f"{month_name[m]} {y}" if m else str(y)


def _cite(row, citations, anchor):
    origin = {k: row.get(k) for k in ("chunk_id", "file_id", "source_relpath", "char_start", "char_end")}
    snippet = row["text"]
    match = re.search(
        r"\b" + r"[\W\d_]+".join(map(re.escape, anchor.split())) + r"\b", snippet, re.IGNORECASE
    )
    if match and origin["char_start"] is not None:
        origin["char_start"] += match.start()
        origin["char_end"] = origin["char_start"] + len(match[0])
    pages = row.get("source_pages") or []
    segments = row.get("source_segment_ids") or []
    citations.append(
        CitationModel(
            **origin,
            filename=Path(row["source_relpath"]).name,
            snippet=" ".join(snippet.split()),
            page=pages[0] if len(pages) == 1 else None,
            segment_id=segments[0] if len(segments) == 1 else None,
        )
    )
    return f"[{len(citations)}]"


def _passages(path, allowed):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("file_id") in allowed and row.get("text") and row.get("source_relpath"):
                yield row


def _timeline(rows, terms, exact, citations):
    matches = {term: defaultdict(dict) for term in terms}
    # Match recurring phrases near each subject independently. One hit per file
    # prevents overlapping text windows and repeated headings inflating support.
    indicators = {
        "activity",
        "statistics",
        "stats",
        "report",
        "reports",
        "log",
        "summary",
        "totals",
        "counts",
        "numbers",
        "monthly",
    }
    seen, dated = set(), set()
    for row in rows:
        fid = row["file_id"]
        seen.add(fid)
        when = _date(row["source_relpath"])
        if not when:
            continue
        dated.add(fid)
        words = None
        body = row["text"].lower()
        for term, pattern in terms.items():
            if not pattern.search(body):
                continue
            if exact:
                matches[term][term].setdefault(fid, (when, row))
                continue
            words = words or _WORD.findall(body)
            for i, word in enumerate(words):
                if word != term.lower():
                    continue
                for start in range(max(0, i - 4), i + 1):
                    for length in (3, 4, 5):
                        phrase = words[start : start + length]
                        if len(phrase) < length or i >= start + length or not indicators.intersection(phrase):
                            continue
                        if phrase[0] not in indicators and phrase[0] != word:
                            continue
                        if phrase[-1] in {
                            "the",
                            "of",
                            "a",
                            "in",
                            "at",
                            "to",
                            "for",
                            "and",
                            "by",
                            "is",
                            "on",
                            "with",
                            "from",
                        }:
                            continue
                        key = " ".join(term if s == word else s for s in phrase)
                        matches[term][key].setdefault(fid, (when, row))
    if not seen:
        return "There is no indexed text to compare in this scope."
    output = []
    for term, candidates in matches.items():
        if not candidates:
            output.append(f"- **{term}** — no matching dated passage.")
            continue
        phrase = max(candidates, key=lambda s: (len(candidates[s]), len(s), s))
        hits = candidates[phrase]
        if not exact and len(hits) < 2:
            output.append(f"- **{term}** — no recurring reporting phrase found.")
            continue
        when, row = min(hits.values(), key=lambda pair: pair[0])
        item = (
            f"- **{_label(when)}** — “{phrase}” appears in {len(hits):,} dated "
            f"{'files' if len(hits) != 1 else 'file'}. Earliest match {_cite(row, citations, phrase)}"
        )
        if exact and len(hits) > 1:
            latest, last = max(hits.values(), key=lambda pair: pair[0])
            if latest != when:
                item += f". Latest match in **{_label(latest)}** {_cite(last, citations, phrase)}"
        output.append(item)
    note = "literal phrases" if exact else "the most frequent reporting phrase for each term"
    return "\n".join(output) + (
        f"\n\nI checked {note} in {len(dated):,} of {len(seen):,} indexed files "
        "with a year in the path. File dates are approximate. Earlier reports may use different wording."
    )


def _roles(rows, role, citations):
    term = role.lower().rstrip("s")
    positions = re.compile(rf"\b{term}s?\b", re.IGNORECASE)
    credit = re.compile(
        rf"\b(?:[A-Z]{{2,10}}\s+(?i:{term})|{term.upper()})\s*:?\s+([A-Z][a-z]+\s+[A-Z][a-z]+)\b"
    )
    files, examples = set(), {}
    for row in rows:
        text = " ".join(row["text"].split())
        if not positions.search(text):
            continue
        files.add(row["file_id"])
        for m in credit.finditer(text):
            if m[1].startswith(("Needed ", "Wanted ")):
                continue
            examples.setdefault(m[1], {})[row["file_id"]] = row
    if not files:
        return f"I could not find the role “{term}” in this index. A distinct count is unavailable."
    out = [
        (
            f"**A distinct {term} count needs verification.** I found the role in {len(files):,} indexed files. "
            "One person can appear in many files, and OCR can split one name into several spellings."
        )
    ]
    leads = []
    for name, sources in sorted(examples.items(), key=lambda p: -len(p[1])):
        if len(sources) < 2 or any(
            name.startswith(other[:-1]) or other.startswith(name[:-1]) for other in leads
        ):
            continue
        leads.append(name)
        if len(leads) == 5:
            break
    if leads:
        out.append("**Repeated credit lines to check**")
        out.append(
            "\n".join(
                f"- {name} {_cite(next(iter(examples[name].values())), citations, name)}" for name in leads
            )
        )
    out.append(
        "Check original credits and handoff announcements before combining names. Single-issue credits can be missing from this list."
    )
    return "\n\n".join(out)


def _themes(rows, citations):
    # Relative document frequency highlights differences between unequal periods.
    # Reward words appearing in varied contexts over repeated mastheads and ads.
    periods, seen = defaultdict(set), set()
    counts, contexts, examples = defaultdict(set), defaultdict(dict), {}
    for row in rows:
        fid = row["file_id"]
        seen.add(fid)
        when = _date(row["source_relpath"])
        if not when:
            continue
        period = when[0] // 10 * 10
        periods[period].add(fid)
        body = re.sub(r"\S*(?:@|https?://|\.[a-zA-Z]{2,}\b)\S*", " ", row["text"])
        tokens = _WORD.findall(re.sub(r"(?<=\w)-\s+(?=\w)", "", body))
        for i, word in enumerate(tokens):
            if not (7 <= len(word) <= 22 and word.islower()) or word in _SKIP:
                continue
            contexts[period].setdefault(word, set()).add(hash(tuple(tokens[max(0, i - 2) : i + 3])))
            key = period, word
            if key not in examples:
                examples[key] = row
            counts[period].add((word, fid))
    if len(periods) < 2:
        return "I need dated filenames or folders from at least two decades to compare periods."
    groups = {d: Counter(word for word, _ in group) for d, group in counts.items()}
    total = sum(map(len, periods.values()))
    corpus = sum(groups.values(), Counter())
    lines = []
    for d, files in sorted(periods.items()):
        n = len(files)
        if n < 4 or d not in groups:
            lines.append(f"| {d}s | {n} | Too little text for comparison |")
            continue

        def score(word, d=d, n=n):
            hits = groups[d][word]
            contrast = hits / n - (corpus[word] - hits) / (total - n)
            variety = min(1, len(contexts[d][word]) / (3 * hits))
            breadth = min(1, sum(word in group for group in groups.values()) / 4)
            return contrast * math.log1p(total / corpus[word]) * variety * breadth

        words = sorted(
            (w for w, freq in groups[d].items() if freq >= 3 and score(w) > 0), key=lambda w: (-score(w), w)
        )[:4]
        # Include an emerging term as well as changes in recurring vocabulary.
        emerging = [
            w for w in groups[d] if groups[d][w] >= max(4, n / 3) and groups[d][w] >= corpus[w] * 0.95
        ]
        if emerging:
            new = min(emerging, key=lambda w: (-groups[d][w], -score(w), w))
            if new not in words:
                words = words[:3] + [new]
        terms = ", ".join(f"{word} ({groups[d][word]})" for word in words)
        if words:
            terms += " " + _cite(examples[d, words[0]], citations, words[0])
        lines.append(f"| {d}s | {n} | {terms or 'No distinctive terms'} |")
    return (
        f"**Changing vocabulary across {total:,} dated files**\n\n"
        "| Period | Files | Distinctive words (files) |\n|---|---:|---|\n"
        + "\n".join(lines)
        + f"\n\nI grouped {total:,} of {len(seen):,} files by year in the path. These words were more common in that "
        "period than in the rest of the index. Each file counts once per word. Links show examples of the first word. "
        "Duplicates, ads and OCR can affect the comparison."
    )


def overview(path, query, allowed):
    """Recognize only questions supported by this local, file-level analysis."""
    exact = re.findall(r'["“]([\w -]{2,64})["”]', query)
    dates = re.search(
        r"\b(?:since when|earliest|first (?:reference|mention|appearance)|first and last|when did)\b",
        query,
        re.IGNORECASE,
    )
    reporting = re.search(
        r"\b(?:statistics|stats|reports?|reporting|logs?|summaries|counts?)\b", query, re.IGNORECASE
    )
    acronyms = re.findall(
        r"\b[A-Z]{2,10}\b", re.split(r"\bin (?:the|our|this)\b", query, flags=re.IGNORECASE)[0]
    )
    role = _ROLES.search(query)
    if not role and "which people" in query.casefold() and exact:
        role = _ROLES.search("How many " + exact[0])
    trend = re.search(r"\b(?:themes?|topics?|vocabulary)\b", query, re.IGNORECASE) and re.search(
        r"\bdecades?\b", query, re.IGNORECASE
    )
    if dates and (exact or (reporting and acronyms)):
        terms = {
            s: re.compile(r"\b" + r"\s+".join(map(re.escape, s.lower().split())) + r"\b")
            for s in (exact or acronyms)[:5]
            if s.strip()
        }

        def analyze(rows, refs):
            return _timeline(rows, terms, bool(exact), refs)
    elif role:

        def analyze(rows, refs):
            return _roles(rows, role[1], refs)
    elif trend:
        analyze = _themes
    else:
        return None
    if not path.is_file():
        return None
    citations = []
    if path.stat().st_size > _MAX_BYTES:
        answer = "The index is too large for an interactive whole-library analysis. A few retrieved passages cannot establish a reliable total or trend."
    else:
        try:
            answer = analyze(_passages(path, allowed()), citations)
        except (ValueError, OSError):
            answer = "The full text index could not be read. Rebuild the search index before comparing the entire library."
            citations = []
    if answer:
        return ChatResponse(
            answer=answer, citations=citations, provider="Index analysis", retrieval_mode="catalog"
        )
