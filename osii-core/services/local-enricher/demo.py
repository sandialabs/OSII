"""Count the words in one note. Try changing the sentence."""

from osii.processor_sdk import EnrichmentRequest
from osii.processors.text import LocalStatsKeywordsEnricher

request = EnrichmentRequest(
    request_id="demo",
    scope={
        "scope_type": "object",
        "scope_id": "sample",
        "documents": [{
            "file_id": "sample",
            "filename": "note.txt",
            "text": "Cloud cloud and rain.",
        }],
    },
)
result = LocalStatsKeywordsEnricher().enrich(request)

# "and" counts as a word but is filtered out of the keywords.
print(result.artifacts[0].standard_data.rows[0])
