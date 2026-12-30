# Local embedder

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Compare how closely three phrases match by wording. No model needed.

**Lexical hashing, not semantic search.** This compatibility service turns
each text into numbers without a model, network call or vocabulary file.
[The algorithm](osii_local_embedder/main.py) lowercases ASCII word tokens and hashes each
token and adjacent pair into one of 384 signed buckets. Nonzero vectors are
scaled to unit length. Different words can collide; text without recognized
tokens produces a zero vector.

**Try it:** compare `cloud computing`, `cloud computing services` and
`hosted infrastructure`. The first two share words and a pair; the third
may mean something similar but hashing cannot tell. The service returns
vectors in input order, not a ranked list. Use BM25 for ordinary keyword
search. Use a trained embedder for meaning-based retrieval.

Processor API v1 service `local.hashing`. Run `make dev` and open
<http://localhost:8085/docs>. It returns deterministic, normalized 384D token
and bigram hashing vectors with model identity `osii-local-hashing-v1`.

Semantic embedding is supplied by an optional model-provider bridge. Changing
providers or models requires rebuilding the selected semantic index.
