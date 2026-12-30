"""Compare fields: count the colors in a tiny saved table."""

from osii.processor_sdk import EnrichmentRequest
from osii.processors.field_counts import FieldCounts

table = {
    "title": "Flowers",
    "columns": [{"key": "color", "label": "Color"}],
    "rows": [{"color": "Blue"}, {"color": "Red"}, {"color": "blue"}],
}
request = EnrichmentRequest(
    request_id="demo",
    scope={
        "scope_type": "collection",
        "scope_id": "flowers",
        "metadata": {"table_input": {"filename": "flowers.json", "revision": "1", "data": table}},
    },
    config={"field": "color"},
)
result = FieldCounts().enrich(request)

# Blue and blue count together. The original table is unchanged.
for row in result.artifacts[0].standard_data.rows:
    print(row["value"], row["count"])
