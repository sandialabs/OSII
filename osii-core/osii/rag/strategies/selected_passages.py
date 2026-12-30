"""Question-driven passage ranking. Only authorized evidence enters this module."""

from collections.abc import Iterable
from itertools import islice
import re

from osii.search.evidence_ranking import words
from .contracts import Evidence, RankedEvidence, Reranker, RerankRequest
from .reranking import rerank_evidence


# Keep topic-free summaries on the overview path. Preserve order for phrase matches.
_INSTRUCTIONS = frozenset("""
compare comparison contrast summarize summarise summary summaries overview describe explain
both each selected selection two document file sources source texts text cite citations
separately only these give provide using use respectively similarities differences different
similar same share shared themes main key points findings between differ they them common
disagree agree across another passages important summarization together contents overall
takeaways highlights general broad brief short
""".split())


def search_terms(question: str) -> str:
    meaningful = words(question) - _INSTRUCTIONS
    ordered = (token for token in re.findall(r"\b\w+\b", question.casefold()) if token in meaningful)
    return " ".join(dict.fromkeys(ordered))[:160].strip()


def rank_passages(request: RerankRequest) -> list[RankedEvidence]:
    """Prefer shared phrases, then distinct terms. Ties retain retrieval order."""
    terms = words(request.query)
    terms = terms - _INSTRUCTIONS or terms
    sequence = re.findall(r"\b\w+\b", request.query.casefold())
    phrases = {(a, b) for a, b in zip(sequence, sequence[1:]) if a in terms and b in terms}
    scores = []
    for item in request.candidates:
        tokens = re.findall(r"\b\w+\b", item.text.casefold())
        matched = len(terms.intersection(tokens))
        adjacent = len(phrases.intersection(zip(tokens, tokens[1:])))
        if matched:
            scores.append(RankedEvidence(item.id, matched + 2 * adjacent))
    return sorted(scores, key=lambda item: -item.score)[:request.top_k]


def best_passages(query: str, candidates: Iterable[Evidence], limit: int,
                  ranker: Reranker) -> tuple[Evidence, ...]:
    """Carry winners forward so even long files fit the Core reranking contract."""
    remaining = iter(candidates)
    best = ()
    while batch := tuple(islice(remaining, 50 - len(best))):
        request = RerankRequest(query, best + batch, limit)
        best = rerank_evidence(request, ranker).evidence
    return best
