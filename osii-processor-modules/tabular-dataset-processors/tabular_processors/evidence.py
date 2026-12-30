"""Offline, extractive evidence. No catalog access, external calls or learned vocabulary."""

from collections import Counter
import re

from osii.processor_sdk.evidence import document_columns, document_fields
from osii.processor_sdk import (
    Artifact, Capability, Enricher, EnrichmentRequest, EnrichmentResponse,
    ProcessorDescriptor, ProcessorKind, ProcessorOperation, ProvenanceRef,
    TableArtifactData, TableColumn,
)


def _values(value):
    values = list(dict.fromkeys(s.strip() for s in value.split(",") if s.strip()))
    if len(values) > 20 or any(len(s) > 64 for s in values):
        raise ValueError("Use up to 20 comma-separated labels or phrases, each under 65 characters.")
    return values


def _literal(value):
    return r"\s+".join(re.escape(s) for s in value.split())


# Require two name parts. A capitalized sentence or an office is not a person.
_PART = r"[A-ZÀ-ÖØ-Þ][^\W\d_]+(?:[-’'][^\W\d_]+)*"
_NAME = rf"(?P<person>{_PART}(?:[ \t]+[A-Z]\.)?[ \t\r\n]+{_PART})\b"
_NOISE = set("""a an and any as at by for from in is of on or our the to with your
    articles assistant board chair committee communications contact copy current department
    director editor editorial email executive guest issue letter letters manager membership
    needed news newsletter office please position president printing publication publications
    publisher report reports send staff submissions submit vice volunteer volunteers wanted
    january february march april may june july august september october november december""".split())


def _credits(text, role, breaks):
    """Parse credit lines inside one page at a time. Never join adjacent page headings."""
    word = rf"(?i:\b{_literal(role)}\b)"
    patterns = [
        ("Credit", rf"{word}(?:\s*[:–—,-]\s*|\s+){_NAME}"),
        ("Credit", rf"\b{_NAME}[ \t]*[,\-–—|]\s*(?:[A-Z]{{2,12}}\s+)?{word}"),
        ("Credit", rf"(?i:\bby)\s+{_NAME}\s*~\s*(?:{_PART}\s+)?{word}"),
        ("Credit", rf"\b{_NAME}\s*\(\s*{word}\s*\)"),
        ("Announced", rf"(?i:\b(?:new|next|guest)\s+){word}(?i:\s+(?:for\s+[^.]{{1,45}}\s+)?(?:is|will be)\s+){_NAME}"),
        ("Related title", rf"\b{_NAME}\s*[-–—,]\s*(?i:(?:Administrator|Publications?|Communications?|Managing|Associate|Assistant|Copy|News)[^.]{{0,52}}?){word}"),
    ]
    if role.casefold() == "editor":
        patterns.extend([
            ("Credit", rf"(?i:\b(?:issue|edition|newsletter|publication|volume)\b[^.]{{0,55}}?\bedited\s+by)\s+{_NAME}"),
            ("Item credit", rf"(?i:\bedited\s+by)\s+{_NAME}"),
            ("Credit", rf"(?i:\beditor\s+(?:of|for)\s+[^.\n]{{1,55}}[,:])\s+{_NAME}"),
            ("Credit", rf"\b{_NAME},[ \t]+[^,.\n]{{1,56}}(?:&|and)[ \t]+(?:[A-Z]{{2,12}}[ \t]+)?{word}"),
            ("Credit", rf"(?i:\b(?:my (?:last|first) issue as|as your)\s+editor\b.{{1,1100}}?\b(?:regards|thanks|sincerely|best wishes|god bless|yours truly),)\s+{_NAME}"),
        ])
    results = {}
    compiled = [(kind, re.compile(r"(?=(?P<quote>" + pattern + "))", re.DOTALL))
                for kind, pattern in patterns]
    for start, end in zip([0, *breaks], [*breaks, len(text)], strict=True):
        page = text[start:end]
        for kind, pattern in compiled:
            for match in pattern.finditer(page):
                person = " ".join(match["person"].split())
                if any(p in _NOISE or p == role.casefold() for p in person.casefold().split()):
                    continue
                category = kind
                a, b = match.span("quote")
                prefix, after = page[max(0, a-60):a], page[b:b+44]
                if re.search(r"\b(?:from|to|of)\s+(?:the\s+)?$", prefix, re.I) and match.start("person") > a:
                    continue  # "Letters to the Editor" and similar headings
                # A role can end a byline followed by a new headline.
                if match.start("person") > a and re.search(r"(?i:\bby)\s+[^\r\n]{2,48}$", prefix):
                    continue
                if match.start("person") > a and re.match(r"[ \t]*[-–—]", after):
                    continue  # Next entry in a staff directory
                if kind == "Credit":
                    if re.search(r"\b(assistant|associate|copy|managing|communications|publications?|deputy|news|features)\s+$", prefix, re.I):
                        category = "Related title"
                    elif re.search(r"\b(next|future|incoming|guest)\s+$", prefix, re.I):
                        category = "Announced"
                    elif re.search(r"\b(former|previous|past)\s+$", prefix, re.I):
                        category = "Historical"
                    elif re.match(r"[!\\|<>]", after) or (match.start("person") == a and re.match(r",\s+[A-Z]", after)):
                        category = "Check source"
                results.setdefault((category, person.casefold()), ((a+start, b+start), person))
    for (kind, key), (span, person) in results.items():
        if kind == "Credit" and results.get(("Related title", key)) == (span, person):
            continue
        if kind == "Item credit" and ("Credit", key) in results:
            continue
        yield span, {"credit": kind, "person": person, "role": role}


_STOP = set("""about above after again against all also am an and another any are around as at
    back be been before being below between both but by can come could did do does doing down
    during each even every few first for from get give go good had has have having he her here
    him his how if in into is it its just last like made make many may me more most much must my
    need new next no nor not now of off on once one only or other our out over own same see she
    should so some such take than that the their them then there these they this those through
    time to too two under up very want was way we well were what when where which while who why
    will with work would year years you your january february march april june july august
    september october november december page pages issue volume continued please contact call
    phone email address www com org net http https mail fax box information""".split())
_TOKEN = re.compile(r"\b[^\W\d_]{3,32}(?:[-’'][^\W\d_]{2,20})?\b", re.UNICODE)


def _phrases(text, limit):
    """Rank repeated, adjacent content words. Keep a literal location for each selection."""
    counts, first = Counter(), {}
    previous = None
    for token in _TOKEN.finditer(text):
        term = token[0].casefold()
        if term in _STOP:
            previous = None
            continue
        if previous and text[previous.end():token.start()].isspace():
            pair = previous[0].casefold() + " " + term
            counts[pair] += 1
            first.setdefault(pair, (previous.start(), token.end()))
        if len(term) >= 5 or token[0].isupper():
            counts[term] += 1
            first.setdefault(term, token.span())
        previous = token
    # Keep short documents in the denominator even when nothing repeats.
    ranked = sorted((word for word in counts if counts[word] >= 2),
                    key=lambda word: (-counts[word] * (3 if " " in word else 1), first[word]))
    return [(term, first[term]) for term in ranked[:limit]]


def _table(title, description, fields):
    columns = [TableColumn(key=key, label=label, data_type="json" if key == "phrases" else "string")
               for key, label in fields] + document_columns()
    return TableArtifactData(title=title, description=description, columns=columns, rows=[])


def _append(table, doc, spans, cells):
    table.rows.append({**cells, **document_fields(doc)})
    table.row_provenance.append([
        ProvenanceRef(file_id=doc.file_id, char_start=start, char_end=end,
                      source_origin={"value": cells["phrases"][index]} if cells.get("phrases") else {})
        for index, (start, end) in enumerate(spans)
    ])


class StructuredEvidence(Enricher):
    descriptor = ProcessorDescriptor(
        name="toolchest.structured-evidence", version="1.0.3",
        display_name="Structured evidence",
        description="Find people by role, recurring phrases and labeled fields in saved text.",
        kind=ProcessorKind.ENRICHER, operation=ProcessorOperation.ENRICHMENT,
        capabilities=Capability(scope_types=["object", "folder", "collection", "root"],
                                output_kinds=["table"], batch_reduction="tables"),
        config_schema={
            "type": "object", "additionalProperties": False,
            "properties": {
                "role": {"type": "string", "title": "Role to find", "default": "Editor", "format": "inline",
                         "description": "Find a role such as Editor or Treasurer. Clear it to skip names. Options lets you find labeled values and phrases. Use Compare fields to count the results."},
                "fields": {"type": "string", "title": "Field labels", "default": "",
                           "description": "Comma-separated labels such as Author, Agency or Project."},
                "terms": {"type": "string", "title": "Exact phrases", "default": "",
                          "description": "Optional, comma-separated. Captures the first passage for each phrase."},
                "phrase_limit": {"type": "integer", "title": "Recurring phrases per text window",
                                 "minimum": 0, "maximum": 60, "default": 25},
            },
        },
    )

    def enrich(self, request: EnrichmentRequest) -> EnrichmentResponse:
        role = request.config.get("role", "Editor").strip()
        fields = _values(request.config.get("fields", ""))
        terms = _values(request.config.get("terms", ""))
        limit = request.config.get("phrase_limit", 25)
        if len(role) > 60 or not isinstance(limit, int) or not 0 <= limit <= 60:
            raise ValueError("Use a role up to 60 characters and a phrase limit from 0 to 60.")
        tables = {}
        if role:
            tables["credits"] = _table(f"People · {role}",
                "Candidate credits per text window. Check the excerpt and original before attributing a role.",
                [("credit", "Attribution"), ("person", "Person"), ("role", "Role"), ("excerpt", "Evidence")])
        if limit:
            tables["phrases"] = _table(f"Recurring phrases · top {limit}",
                "Repeated words and word pairs per text window. Dates come from a year folder or filename. "
                "Count distinct documents to compare decades. A missing phrase may rank below the cutoff.",
                [("phrases", "Recurring phrases")])
        if fields:
            tables["fields"] = _table("Labeled values · " + ", ".join(fields),
                "Values following explicit labels on a line.", [("label", "Label"), ("value", "Value")])
        if terms:
            tables["terms"] = _table("Phrase matches · " + ", ".join(terms),
                "First exact match per phrase per text window.", [("phrase", "Phrase"), ("excerpt", "Passage")])
        if not tables:
            raise ValueError("Choose a role, labels, phrases or a recurring phrase limit.")
        for doc in request.scope.documents:
            text = doc.text or ""
            if not doc.file_id or not text:
                raise ValueError("Evidence requires saved text with a source ID.")
            if role:
                for (a, b), values in _credits(text, role, doc.metadata.get("page_breaks", [])):
                    _append(tables["credits"], doc, [(a, b)], {**values, "excerpt": text[a:b]})
            if limit:
                ranked = _phrases(text, limit)
                _append(tables["phrases"], doc, [span for _, span in ranked] or [(0, len(text))],
                        {"phrases": [term for term, _ in ranked]})
            for field in fields:
                for match in re.finditer(rf"(?im)^[ \t]*{_literal(field)}[ \t]*[:=][ \t]*(\S[^\r\n]*)", text):
                    _append(tables["fields"], doc, [match.span()], {"label": field, "value": match[1].strip()})
            for term in terms:
                match = re.search(rf"(?<!\w){_literal(term)}(?!\w)", text, re.I)
                if match:
                    a, b = max(0, match.start()-70), min(len(text), match.end()+140)
                    _append(tables["terms"], doc, [match.span()], {"phrase": term, "excerpt": text[a:b]})
        return EnrichmentResponse(request_id=request.request_id, processor=self.descriptor, artifacts=[
            Artifact(id=key, kind="table", media_type="application/json", standard_data=table)
            for key, table in tables.items()
        ])
