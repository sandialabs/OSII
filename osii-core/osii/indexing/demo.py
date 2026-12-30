"""See why two search results can contain the same sentence."""

from osii.indexing.chunking import chunk_saved_text

text = "The sun rose. The panel warmed up. Power increased. Clouds arrived. Power fell."

# Try overlap=0 and compare the character ranges.
chunks = chunk_saved_text("note", text, size=50, overlap=17)
for chunk in chunks:
    print(chunk["char_start"], chunk["char_end"], chunk["text"])
