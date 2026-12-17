from pydantic import TypeAdapter

from osii.processor_sdk import (
    Artifact, DatacardArtifactData, EnrichmentResponse,
    ProcessorDescriptor, ProcessorKind,
)
from osii.processor_sdk.models import StandardArtifactData


def test_datacard_is_a_standard_enrichment_artifact() -> None:
    data = DatacardArtifactData(
        title="Example card",
        schema_family="Genesis data card",
        schema_version="latest",
        card={"supports_discoverability": "Yes"},
        rendered_yaml="supports_discoverability: Yes\n",
        field_provenance={"direct": ["scope ID"]},
    )
    response = EnrichmentResponse(
        request_id="test",
        processor=ProcessorDescriptor(
            name="test.datacard", version="1.0.0", display_name="Test",
            description="Test data-card processor", kind=ProcessorKind.ENRICHER,
        ),
        artifacts=[Artifact(
            id="card", kind="datacard", media_type="application/json",
            standard_data=data,
        )],
    )
    assert response.artifacts[0].standard_data.artifact_type == "datacard"
    parsed = TypeAdapter(StandardArtifactData).validate_python(data.model_dump())
    assert isinstance(parsed, DatacardArtifactData)
