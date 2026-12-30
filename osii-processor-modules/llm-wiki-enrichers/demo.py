"""Two ways to turn the same note into a wiki."""

import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

from openai import OpenAI
from osii.processor_sdk import EnrichmentRequest
from wiki_enrichers.processors import ConceptEntityWikiEnricher, ReadableWikiEnricher


def reply(text):
    message = SimpleNamespace(content=text)
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")])


note = {"file_id": "note", "filename": "test.txt", "text": "River Lab tested solar panels."}
request = EnrichmentRequest(
    request_id="demo",
    scope={"scope_type": "object", "scope_id": "note", "documents": [note]},
)

if "--live" in sys.argv:
    client = OpenAI(base_url=os.environ["OPENAI_BASE_URL"], api_key=os.environ["OPENAI_API_KEY"])
    model = os.environ["OPENAI_MODEL"]
else:
    print("Offline example: the two model replies are samples.")
    concept = dict(
        name="Solar panels", summary="Devices tested.", evidence="solar panels", source_file_id="note",
    )
    lab = dict(
        name="River Lab", summary="Ran the test.", evidence="River Lab", source_file_id="note",
        aliases=[], entity_type="organization", location="First sentence", confidence="high",
    )
    facts = dict(overview=note["text"], key_claims=[], concepts=[concept], entities=[lab], caveats=[])
    model = "demo"
    client = Mock()
    client.chat.completions.create.side_effect = [
        reply("# Solar panels\n\nRiver Lab tested solar panels [note]."),
        reply(json.dumps(facts)),
    ]

article = ReadableWikiEnricher().enrich(request, client=client, model=model)
print(article.artifacts[0].standard_data.markdown)

index = ConceptEntityWikiEnricher().enrich(request, client=client, model=model)
wiki, names, concepts = index.artifacts
print(wiki.standard_data.title)
for entity in names.standard_data.entities:
    print("Entity:", entity.name)
for row in concepts.standard_data.rows:
    print("Concept:", row["name"])
