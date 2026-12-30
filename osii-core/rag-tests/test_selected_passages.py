"""The selected-file strategy accepts only Core RAG evidence and scores."""

import pytest

from osii.rag.strategies import Evidence, RankedEvidence, StrategyError
from osii.rag.strategies.selected_passages import best_passages, rank_passages, search_terms


@pytest.mark.parametrize("question", [
    "Summarize this document", "Compare these documents", "What themes do they share?",
    "Where do they disagree?", "Give me a brief overview of the two files.",
])
def test_overview_does_not_search_for_instructions(question):
    assert not search_terms(question)


def test_topic_is_preserved_and_the_best_phrase_can_come_late():
    query = search_terms("Compare the turbine inspection dates. Cite each document separately.")
    assert query == "turbine inspection dates"
    evidence = [Evidence(str(i), "doc", "Inspection for another turbine.") for i in range(135)]
    evidence.append(Evidence("late", "doc", "Turbine inspection dates changed."))
    result = best_passages(query, evidence, 2, rank_passages)
    assert result == (evidence[-1], evidence[0])


def test_different_ranker_can_select_but_cannot_add_a_passage():
    items = [Evidence("a", "one", "First."), Evidence("b", "one", "Last.")]
    def last(request):
        return [RankedEvidence(request.candidates[-1].id, 1)]

    assert best_passages("topic", items, 1, last) == (items[-1],)
    with pytest.raises(StrategyError, match="unknown"):
        best_passages("topic", items, 1, lambda request: [RankedEvidence("not-a-candidate", 1)])
    assert not best_passages("topic", items, 1, lambda request: [])
