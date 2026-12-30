"""Source dimensions for evidence tables, derived from the supplied path only."""

import re

from .models import DocumentInput, TableColumn


def document_columns() -> list[TableColumn]:
    return [
        TableColumn(key="year", label="Year"),
        TableColumn(key="period", label="Decade"),
        TableColumn(key="document", label="Document"),
    ]


def document_fields(document: DocumentInput) -> dict[str, str | None]:
    # A year folder takes precedence over a filename spanning two years.
    path = (document.metadata.get("source_relpath") or document.filename).replace("\\", "/")
    years = [part for part in path.split("/")[:-1] if re.fullmatch(r"(?:18|19|20)\d{2}", part)]
    match = re.search(r"(?<!\d)(?:18|19|20)\d{2}(?!\d)", document.filename)
    year = years[-1] if years else match[0] if match else None
    return {"year": year, "period": year[:3] + "0s" if year else "Undated", "document": path}
