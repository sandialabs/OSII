"""Local rank refinement for passage retrieval and source selection."""

from __future__ import annotations

import re

# Keep acronyms, dates and phrases. Give question scaffolding no extra lexical weight.
_SKIP = set(
    """a an and are as at be been by can could did do does for from had has have how i in is it
many of on or our the their there these this to was we were what when where which who why with would
about please tell me say says documents files library collection""".split()
)
_TIME = re.compile(
    r"\b(decades?|over time|throughout|trends?|evol\w+|since when|earliest|changed|timeline|histor\w+)\b",
    re.IGNORECASE,
)
_YEAR = re.compile(r"(?<!\d)(?:18|19|20)\d{2}(?!\d)")


def words(value):
    return set(re.findall(r"\b[\w]{2,}\b", value.casefold())) - _SKIP


def refine(query: str, results: list[dict]) -> list[dict]:
    """Rescore fused candidates and prefer different sources over repeated hits."""
    if not results:
        return []
    terms = words(query)
    phrases = [phrase.casefold() for phrase in re.findall(r'"([^"]{2,120})"', query)[:6]]
    acronyms = {token.lower() for token in re.findall(r"\b[A-Z]{2,10}\b", query)} & terms
    dated = _TIME.search(query)
    years = set(_YEAR.findall(query))
    months = {
        token[:3]
        for token in terms
        if token[:3] in {"jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"}
        and token
        in "january february march april may june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec".split()
    }
    if "may" in months and not re.search(r"\bmay[ ,/.-]+(?:18|19|20)\d{2}", query, re.IGNORECASE):
        months.remove("may")
    dated_files = set()
    scored = []
    for index, row in enumerate(results):
        text = (row.get("snippet") or "").casefold()
        tokens = words(text)
        match = len(terms & tokens) / max(len(terms), 1)
        exact = sum(phrase in text for phrase in phrases)
        names = len(acronyms & tokens) / max(len(acronyms), 1)
        # Reciprocal rank is scale-independent across dense and sparse retrieval.
        score = 1 / (1 + index / 15) + 0.8 * match + 0.45 * names + exact
        path = row.get("source_relpath") or row.get("filename") or ""
        if years:
            date_tokens = set(re.findall(r"[a-z]+|[0-9]+", path.casefold()))
            if years & date_tokens:
                score += 0.65
                if months & {word[:3] for word in date_tokens}:
                    score += 2.0
                    dated_files.add(row.get("file_id"))
        year = _YEAR.search(path) if dated else None
        scored.append((score, row, year[0][:3] if year else None))
    if (
        dated_files
        and len(years) == len(months) == 1
        and re.search(r"\b(issue|edition|newsletter|minutes|report|document|file)\b", query, re.IGNORECASE)
        and not dated
    ):
        scored = [item for item in scored if item[1].get("file_id") in dated_files]
    ranked = []
    counts, decades = {}, set()
    while scored:

        def priority(item):
            score, row, decade = item
            return (
                score
                * (1.45 if decade and decade not in decades else 1)
                / (1 + 0.45 * counts.get(row.get("file_id"), 0))
            )

        best = max(range(len(scored)), key=lambda n: priority(scored[n]))
        score = priority(scored[best])
        _, row, decade = scored.pop(best)
        ranked.append({**row, "score": score})
        counts[row.get("file_id")] = counts.get(row.get("file_id"), 0) + 1
        decades.add(decade)
    return ranked
