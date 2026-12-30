"""Read two tiny CSV files, combine the rows, then find a labeled value."""

from base64 import b64encode

from osii.processor_sdk import EnrichmentRequest, ExtractionRequest
from tabular_processors.evidence import StructuredEvidence
from tabular_processors.processors import CollectionTableEnricher, CsvTableExtractor

# 1. Each CSV produces a table and searchable text segments.
documents = []
for name, csv in [("east.csv", "day,watts\nMon,30\nTue,42"), ("west.csv", "day,watts\nMon,25")]:
    request = ExtractionRequest(
        request_id=name,
        document={"file_id": name, "filename": name, "content_base64": b64encode(csv.encode()).decode()},
    )
    result = CsvTableExtractor().extract(request)
    print(name, result.artifacts[0].standard_data.rows)
    documents.append({"file_id": name, "filename": name, "segments": result.segments})

# 2. The combined table keeps the original filename on each row.
collection = EnrichmentRequest(
    request_id="merge",
    scope={"scope_type": "collection", "scope_id": "panels", "documents": documents},
)
combined = CollectionTableEnricher().enrich(collection)
for row in combined.artifacts[0].standard_data.rows:
    print(row)

# 3. Structured evidence can read a note instead of a spreadsheet.
note = {"file_id": "log", "filename": "log.txt", "text": "Site: East\nWeather: sunny"}
request = EnrichmentRequest(
    request_id="labels",
    scope={"scope_type": "object", "scope_id": "log", "documents": [note]},
    config={"fields": "Weather", "role": "", "phrase_limit": 0},
)
matches = StructuredEvidence().enrich(request)
for row in matches.artifacts[0].standard_data.rows:
    print(row["label"], row["value"])
