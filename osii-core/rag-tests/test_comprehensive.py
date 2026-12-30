"""The review strategy needs neither a job store nor a live model."""

from dataclasses import replace

import pytest

from osii.rag.strategies.comprehensive import DEFAULT


def test_alternative_review_prompt_preserves_offsets_and_hides_storage_fields():
    method = replace(DEFAULT, version="alternative", section_prompt="Look for changes")
    doc = dict(text="A new\nroute", filename="plan", file_id="private", source_relpath="local/plan",
               char_start=120, full_chars=131, pages=[[120, 131, 5]])

    def ask(prompt, data, schema, check):
        assert prompt == "Look for changes"
        assert "file_id" not in data and "source_relpath" not in data
        return check(schema(findings=[dict(quote="new route", observation="Change of route")]))

    item, = method.examine(ask, "What changed?", doc, 1)
    assert item["quote"] == "new\nroute"
    assert (item["char_start"], item["char_end"], item["page"]) == (122, 131, 5)


def test_group_cannot_cite_evidence_from_another_group():
    method = replace(DEFAULT, group_size=2)
    first, second = method.groups([{"refs": ["S1"]}, {"refs": ["S2"]}, {"refs": ["S3"]}])
    assert method.combine_calls(3) == 3

    def ask(prompt, data, schema, check):
        return check(schema(answer="Shared finding [S1, S2]"))

    assert method.combine(ask, "What changed?", first, {}, False)["refs"] == ["S1", "S2"]
    with pytest.raises(ValueError, match="provided citations"):
        method.combine(ask, "What changed?", second, {}, False)
