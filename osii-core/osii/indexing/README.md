# Indexing: saved text to searchable passages

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Change the overlap to zero and compare the resulting passages.

An index helps locate material; it is not another extraction or a summary.
[Chunking](chunking.py) divides saved text into passages and records source
offsets. Overlap gives neighboring passages some of the same context. Two
nearby hits can therefore be one statement, not two independent sources.

- **Keyword search** ranks shared wording with BM25. Try an exact technical
  term before configuring a model.
- **Semantic search** uses the selected embedder on passages and queries.
  Keep those vectors in the same model space. After changing models, build
  a matching index. A remote provider receives the text it embeds.
- [Lexical hashing](../../services/local-embedder/README.md) produces
  compatibility vectors from spelling, not a semantic search model.

**Try it:** compare an exact term with a paraphrase in [Search](../../../osii-dashboard/dashboard/src/features/search/README.md).
Check the returned passage and its neighbors against the saved text.
