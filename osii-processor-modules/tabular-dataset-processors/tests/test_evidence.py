import pytest
from fastapi.testclient import TestClient

from tabular_processors.main import evidence_app


def evidence(text, config=None, path="Archive/1998/News 1999.pdf"):
    response = TestClient(evidence_app).post("/v1/enrich", json={
        "request_id": "test", "config": config or {},
        "scope": {"scope_type": "collection", "scope_id": "scope", "documents": [
            {"file_id": "a", "filename": path.split("/")[-1], "text": text,
             "metadata": {"source_relpath": path}}
        ]},
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["processor"]["capabilities"]["batch_reduction"] == "tables"
    tables = {a["id"]: a["standard_data"] for a in data["artifacts"]}
    for table in tables.values():
        assert len(table["rows"]) == len(table["row_provenance"])
        for row, refs in zip(table["rows"], table["row_provenance"], strict=True):
            assert refs
            for ref in refs:
                assert ref["file_id"] == "a"
                excerpt = text[ref["char_start"]:ref["char_end"]]
                assert excerpt
                if "person" in row:
                    assert row["person"] in excerpt and row["excerpt"] == excerpt
    return tables


def test_credit_types_and_year_sources():
    result = evidence("EDITOR:\nAri Torres\nAri Torres, Editor\n"
                      "Assistant Editor: Eva Lopez\nThe next editor is Jana Smith.\n"
                      "Edited by Amina D. Li\nLetters to the Editor\nEditor Needed")
    credits = result["credits"]["rows"]
    assert {(r["person"], r["credit"]) for r in credits} == {
        ("Ari Torres", "Credit"), ("Eva Lopez", "Related title"),
        ("Jana Smith", "Announced"), ("Amina D. Li", "Item credit")}
    assert len(credits) == 4
    assert all(r["period"] == "1990s" and r["year"] == "1998" for r in credits)


def test_custom_role_and_literal_fields():
    result = evidence("Treasurer: Fran Young\nAgency: Local Transit\nZone (A) = 007\n"
                      "Safety checks. More SAFETY\nchecks.", {
                          "role": "Treasurer", "fields": "Agency,Zone (A)", "terms": "Safety checks",
                      }, path="finance.txt")
    assert result["credits"]["rows"][0]["person"] == "Fran Young"
    assert result["credits"]["rows"][0]["period"] == "Undated"
    assert [r["value"] for r in result["fields"]["rows"]] == ["Local Transit", "007"]
    assert len(result["terms"]["rows"]) == 1
    assert "safety checks" in result["phrases"]["rows"][0]["phrases"]


def test_absence_and_repeated_phrase_locations():
    result = evidence("No match.", path="2011 notes.txt")
    assert not result["credits"]["rows"]
    row, = result["phrases"]["rows"]
    assert row["phrases"] == [] and row["period"] == "2010s"
    text = "A solar panel, solar panel, solar panel! Other words."
    table = evidence(text, {"role": "", "phrase_limit": 2})["phrases"]
    assert table["rows"][0]["phrases"][0] == "solar panel"
    for value, ref in zip(table["rows"][0]["phrases"], table["row_provenance"][0], strict=True):
        assert value == text[ref["char_start"]:ref["char_end"]].lower()


@pytest.mark.parametrize("role", ["(a+)+$", "[", r".*"])
def test_options_are_literal(role):
    assert not evidence("X"*500 + " Alex Brown", {"role": role})["credits"]["rows"]


def test_masthead_layouts_do_not_create_names_from_adjacent_headlines():
    text = (
        "Letters to the Editor: Lost Property\n"
        "By Dina Green ~ Bulletin Editor\n\nLocal Animals\n"
        "From the Editor\nQuestion Time\n"
        "Rosa Grey\nEDITOR: \n\nHana James\n"
        "Pat White — Publications & Communications Editor\nDana Blue — Accounts\n"
        "This issue was edited by Evan Morris.\n"
        "Alex Smith (editor)\nEDITOR\nRita Thorn!\n"
    )
    rows = evidence(text)["credits"]["rows"]
    assert {row["person"] for row in rows if row["credit"] == "Credit"} == {
        "Dina Green", "Hana James", "Evan Morris", "Alex Smith"}
    assert {row["person"] for row in rows if row["credit"] == "Related title"} == {"Pat White"}
    assert {row["person"] for row in rows if row["credit"] == "Check source"} == {"Rita Thorn"}


def test_credit_at_end_of_page_is_separate_from_next_page():
    from tabular_processors.evidence import _credits
    first = "Jesse Smith, \nNEWS editor"
    text = first + "from the following group"
    matches = list(_credits(text, "Editor", [len(first)]))
    assert len(matches) == 1 and matches[0][0] == (0, len(first))
    assert matches[0][1]["credit"] == "Related title"
