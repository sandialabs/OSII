"""A deterministic analysis processor. Uses only the public processor SDK."""

from collections import defaultdict

from osii.processor_sdk import (
    Artifact,
    Capability,
    Enricher,
    EnrichmentRequest,
    EnrichmentResponse,
    ProcessorDescriptor,
    ProcessorKind,
    ProcessorOperation,
    ProvenanceRef,
    TableArtifactData,
    TableColumn,
)


def _value(cell) -> str:
    if isinstance(cell, (dict, list)):
        raise ValueError("Choose a single value for each group or distinct field.")
    return "" if cell is None else " ".join(str(cell).split())


class FieldCounts(Enricher):
    descriptor = ProcessorDescriptor(
        name="core.field-counts",
        version="1.1.0",
        display_name="Compare fields",
        description="Count repeated values in a saved table, optionally grouped by another field.",
        kind=ProcessorKind.ENRICHER,
        operation=ProcessorOperation.ANALYSIS,
        input_product="table",
        capabilities=Capability(
            scope_types=["object", "folder", "collection", "root"],
            output_kinds=["table"],
        ),
        config_schema={
            "type": "object",
            "properties": {
                "field": {"type": "string", "title": "Count values in", "format": "table-column"},
                "distinct": {"type": "string", "title": "Also count distinct", "format": "table-column"},
                "group_by": {"type": "string", "title": "Group by", "format": "table-column"},
            },
            "required": ["field"],
            "additionalProperties": False,
        },
    )
    name = descriptor.name

    def describe(self) -> dict:
        return self.descriptor.model_dump(mode="json")

    def enrich(self, request: EnrichmentRequest) -> EnrichmentResponse:
        source = request.scope.require_table()
        table = source.data
        fields = {column.key: column.label for column in table.columns}
        field, group = request.config.get("field"), request.config.get("group_by")
        if not field or field not in fields or (group and group not in fields):
            raise ValueError("Choose a field from the selected table.")
        distinct = request.config.get("distinct")
        selected = [key for key in (field, distinct, group) if key]
        if len(selected) != len(set(selected)) or (distinct and distinct not in fields):
            raise ValueError("Choose different fields for each option.")
        totals = {}
        unique = defaultdict(dict)
        group_entities = defaultdict(set)
        missing = 0
        labels = {}
        matches = defaultdict(list)
        skipped = 0
        for index, row in enumerate(table.rows):
            category = _value(row.get(group)) if group else ""
            entity = _value(row.get(distinct)) if distinct else ""
            if distinct and not entity:
                missing += 1
            if entity:
                totals.setdefault(entity.casefold(), entity)
                if group and category:
                    group_entities[category.casefold()].add(entity.casefold())
            cell = row.get(field)
            values = cell if isinstance(cell, list) else [cell]
            seen = set()
            for item in values:
                value = _value(item)
                if not value or (group and not category) or value.casefold() in seen:
                    continue
                seen.add(value.casefold())
                key = category.casefold(), value.casefold()
                labels.setdefault(key, (category, value))
                matches[key].append(index + 1)
                if entity:
                    unique[key][entity.casefold()] = totals[entity.casefold()]
            if not seen:
                skipped += 1
        if not matches:
            raise ValueError("No rows have values in the selected fields.")

        columns = [TableColumn(key="value", label=fields[field]),
                   TableColumn(key="count", label="Rows", data_type="integer")]
        title = f"{fields[field]} counts"
        if group:
            columns.insert(0, TableColumn(key="group", label=fields[group]))
            title += f" by {fields[group]}"
        description = f"{table.title} · {len(table.rows) - skipped} rows counted · {skipped} skipped for blank fields"
        if distinct:
            label = fields[distinct]
            columns.append(TableColumn(key="distinct", label=f"Distinct {label}", data_type="integer"))
            if group:
                columns.extend([
                    TableColumn(key="group_total", label=f"Distinct {label} in group", data_type="integer"),
                    TableColumn(key="share", label="Group share", data_type="number", unit="%"),
                ])
                description += f" · Shares use all distinct {label} values in each table group"
            columns.append(TableColumn(key="members", label=label))
            title += f" · distinct {label}"
            description += f" · {len(totals)} distinct {label} in the table · {missing} blank {label} values"
        rows, refs = [], []
        for key in sorted(matches, key=lambda pair: (pair[0], -len(matches[pair]), pair[1])):
            category, value = labels[key]
            rows.append({**({"group": category} if group else {}), "value": value, "count": len(matches[key])})
            if distinct:
                rows[-1].update(distinct=len(unique[key]), members=", ".join(sorted(unique[key].values())))
                if group:
                    total = len(group_entities[key[0]])
                    rows[-1].update(group_total=total, share=round(100 * len(unique[key]) / total, 1) if total else None)
            # One-based input rows point through the exact revision to original evidence.
            refs.append([ProvenanceRef(source_origin={"revision": source.revision, "rows": matches[key]})])
        result = TableArtifactData(
            title=title,
            description=description,
            columns=columns, rows=rows, row_provenance=refs,
        )
        return EnrichmentResponse(
            request_id=request.request_id,
            processor=self.descriptor,
            artifacts=[Artifact(id="counts", kind="table", media_type="application/json", standard_data=result)],
        )
