"""Generate traceable candidates from Structured evidence and frozen source windows.

No provider calls or library access. Keep literal spans in the original saved text.
"""

from collections import Counter, defaultdict
from itertools import groupby
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from osii.processor_sdk.evidence import document_fields
from osii.processor_sdk import DocumentInput


class Study(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["roles", "figures", "themes"]
    subjects: list[str] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def validate_subjects(self):
        if (any(not s or len(s) > 60 or "," in s or "\n" in s for s in self.subjects)
                or len(set(s.casefold() for s in self.subjects)) != len(self.subjects)
                or self.kind == "roles" and len(self.subjects) != 1
                or self.kind == "figures" and not self.subjects
                or self.kind == "themes" and self.subjects):
            raise ValueError("Choose one role, one to four subjects for figures, or automatic themes.")
        return self

    def extraction(self):
        return {"role": self.subjects[0] if self.kind == "roles" else "", "fields": "",
                "terms": ", ".join(self.subjects) if self.kind == "figures" else "",
                "phrase_limit": 18 if self.kind == "themes" else 0}


class Theme(BaseModel):
    label: str = Field(min_length=2, max_length=52)
    terms: list[str] = Field(min_length=1, max_length=16)


class Vocabulary(BaseModel):
    themes: list[Theme] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def validate_terms(self):
        if len({t.label.casefold() for t in self.themes}) != len(self.themes):
            raise ValueError("Duplicate theme.")
        for t in self.themes:
            if any(not s.strip() or len(s) > 54 or len(s.split()) > 5 for s in t.terms):
                raise ValueError("Use short literal phrases.")
        return self


def vocabulary_sample(table):
    """Model sees document frequencies across all windows, stratified by period."""
    by_period = defaultdict(lambda: defaultdict(set))
    for row, refs in zip(table["rows"], table["row_provenance"], strict=True):
        for word in row["phrases"]:
            by_period[row["period"]][word].add(refs[0]["file_id"])
    return {period: Counter({term: len(ids) for term, ids in words.items()}).most_common(90)
            for period, words in sorted(by_period.items())}


def documents(storage):
    windows = (item for batch in storage.rows("map", 0) for item in batch["inputs"])
    for fid, parts in groupby(windows, key=lambda part: part["file_id"]):
        chunks = list(parts)
        doc = chunks[0]
        text = "".join(w["text"] for w in chunks)
        if len(text) != doc["full_chars"]:
            raise ValueError("Incomplete evidence input. Start a new analysis.")
        fields = document_fields(DocumentInput(file_id=fid, filename=doc["filename"],
                                               metadata={"source_relpath": doc.get("source_relpath")}))
        yield {**fields, "file_id": fid, "text": text, "filename": doc["filename"],
               "pages": [page for w in chunks for page in w.get("pages", [])]}


def literal(terms):
    words = [r"\s+".join(re.escape(w) for w in term.split()) for term in terms]
    return re.compile(r"(?<!\w)(?:" + "|".join(sorted(words, key=len, reverse=True)) + r")(?!\w)", re.I)


def context(doc, start, end, before=110, after=200):
    # Anchor on the match itself when a chunk contains the end of an earlier page.
    left, right, page = 0, len(doc["text"]), None
    for a, b, n in doc["pages"]:
        if a <= start < b:
            left, right, page = a, b, n
            break
    a, b = max(left, start - before), min(right, end + after)
    return {"file_id": doc["file_id"], "page": page, "char_start": start, "char_end": end,
            "excerpt": doc["text"][a:b], "match": doc["text"][start:end]}


def credit_candidates(doc, rows):
    for row, ref in rows:
        if row["credit"] not in {"Credit", "Announced", "Historical", "Check source"}:
            continue
        yield {**context(doc, ref["char_start"], ref["char_end"]),
               "value": row["person"], "kind": row["credit"]}


def topic_candidates(doc, patterns):
    # Each document gets one strongest local context per theme. Overlapping
    # windows do not give long or repetitive articles additional votes.
    for label, pattern in patterns:
        hits = list(pattern.finditer(doc["text"]))
        if not hits:
            continue
        def score(i):
            return (sum(abs(h.start() - hits[i].start()) <= 140 for h in hits[max(0, i-6):i+7]),
                    len(hits[i][0]))
        best = hits[max(range(len(hits)), key=score)]
        yield {**context(doc, *best.span(), 135, 185), "value": label, "kind": "Theme"}


NUMBER = re.compile(r"(?<![\w-])(?:\d{1,3}(?:,\d{3})+|\d{1,6})(?:\.\d+)?%?(?![\w-])")


ADDRESS = re.compile(
    r"\d+\s+(?:[\w'.-]+\s+){1,4}(?:street|drive|avenue|road|lane|way|trail|court|loop|"
    r"boulevard|place|circle|st|rd|ln|dr|ave|blvd|ct|pl)\b", re.I,
)
NON_UNIT = re.compile(
    r"\s+(?:days?|months?|years?|hours?|minutes?|weeks?|am|pm|in|and|on|or|to|the|by|"
    r"for|is|as|no|an|per|page|january|february|march|april|may|june|july|august|"
    r"september|october|november|december)\b", re.I,
)


def measure_end(text, number):
    """Return the end of a plausible numeric measure, excluding identifiers and dates."""
    value = number[0]
    if (re.fullmatch(r"(?:18|19|20)\d\d", value) or ADDRESS.match(text, number.start())
            or re.search(r"[$€£]\s*$", text[max(0, number.start()-5):number.start()])):
        return None
    if value.endswith("%"):
        return number.end()
    after = text[number.end():number.end()+60]
    if NON_UNIT.match(after):
        return None
    unit = re.match(r"\s+(?:[^\W\d_]+-?\s+){0,2}?[^\W\d_]+s\b", after, re.I)
    if not unit:
        unit = re.match(r"\s+[^\W\d_]{2,}\b", after)
    return number.end() + unit.end() if unit else None


def direct_measure(text, start, end, number, stop):
    """Favor short clauses over adjacent columns, headers and list entries."""
    if number.start() < end:
        # Passive attribution like '12 cases handled by the group'.
        between = text[stop:start]
        return (stop < start and len(between) <= 42
                and re.fullmatch(r"(?i)[\w\s-]*\bby\s+(?:the\s+)?", between) is not None)
    link = " ".join(text[end:number.start()].split())
    if len(link) > 72 or re.search(r"[$€£…•]|\.\s+\d|:\s*$", link):
        return False
    # Prefer a direct clause with a unit to headings followed by lists of names
    # and numbers. This English-language heuristic favors precision over recall.
    if re.search(r"[.!?]\s+\S|[.!?]$", link.lstrip(" .):")):
        return False
    units = text[number.end():stop].split()
    return (bool(re.search(r"\b[a-z]{2,}\b", link))
            and (not units or (any(word[0].islower() for word in units)
                               and (number[0] == "1" or units[-1].lower().endswith("s")))))



def figure_candidates(doc, subjects):
    """Find literal quantities near named subjects, including later mentions.

    Choose the closest subject on the same page. Never assign the same quantity to
    two adjacent reports. Keep page boundaries and the exact quotation.
    """
    text = doc["text"]
    mentions = sorted((m.start(), m.end(), label)
                      for label in subjects for m in literal([label]).finditer(text))
    assigned = {}
    for start, end, label in mentions:
        left, right = max(0, start - 80), min(len(text), end + 220)
        for a, b, _ in doc["pages"]:
            if a <= start < b:
                left, right = max(left, a), min(right, b)
                break
        for n in NUMBER.finditer(text, left, right):
            stop = measure_end(text, n)
            if not stop or stop > right:
                continue
            if not direct_measure(text, start, end, n, stop):
                continue
            distance = min(abs(start-stop), abs(n.start()-end))
            if n.start() in assigned and assigned[n.start()][0] <= distance:
                continue
            assigned[n.start()] = (distance, label, min(start, n.start()), max(end, stop))
    # Multiple quantities in one report share the same context. Take the
    # shortest literal span for each anchor to avoid counting it repeatedly.
    shortest = {}
    for _, label, start, end in assigned.values():
        shortest[label, start] = min(end, shortest.get((label, start), end))
    for (label, start), end in shortest.items():
        item = context(doc, start, end, 70, 90)
        yield {**item, "value": label, "kind": "Figure", "quote": " ".join(item["match"].split())}


def candidates(storage, table, spec, vocabulary):
    by_id = defaultdict(list)
    for row, refs in zip(table["rows"], table["row_provenance"], strict=True):
        by_id[refs[0]["file_id"]].append((row, refs[0]))
    patterns = [(theme.label, literal(theme.terms)) for theme in vocabulary.themes] if vocabulary else []
    sources, proposals = {}, []
    for doc in documents(storage):
        fid = doc["file_id"]
        sources[fid] = {k: doc[k] for k in ("year", "period", "document", "filename")}
        rows = by_id[fid]
        if spec.kind == "themes":
            matches = topic_candidates(doc, patterns)
        elif spec.kind == "roles":
            matches = credit_candidates(doc, rows)
        else:
            subjects = list(dict.fromkeys(row["phrase"] for row, _ in rows))
            matches = figure_candidates(doc, subjects)
        for item in matches:
            proposals.append(item)
            if len(proposals) > 2048:
                raise ValueError("More than 2,048 candidate passages. Narrow the question or collection.")
    return sources, proposals
