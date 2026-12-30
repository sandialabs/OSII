"""See what OSII sends to a model, without contacting one."""

from osii.processor_sdk import SynthesisRequest
from osii.processors.synthesis import synthesize_bounded
from osii.processors.text import chat_synthesizer_descriptor


def sample_reply(messages):
    print("Last message to the model:")
    print(messages[-1]["content"])
    return "# Panel test\n\nPower doubled from 20 to 40 watts [Source 1].", {}


note = {"file_id": "note", "filename": "test.txt", "text": "Monday: 20 watts. Tuesday: 40 watts."}
request = SynthesisRequest(
    request_id="demo",
    scope={"scope_type": "object", "scope_id": "note", "documents": [note]},
    config={"extract_metadata": False},
)
result = synthesize_bounded(request, chat_synthesizer_descriptor(), "demo", sample_reply)

print("Sample answer:", result.markdown)
for citation in result.citations:
    print("Source:", citation.file_id)
