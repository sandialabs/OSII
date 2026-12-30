# Search

Find passages across the library or within one collection. Search reads
saved text; an inventory of filenames is not enough. Keyword search uses
BM25 and needs no model. Semantic search needs a compatible index and an
embedding provider for the query. Hybrid combines wording and similarity.

**Try it:** search the NIST sample for “on-demand self-service” and open
the match. With an index, try “getting resources without staff assistance”.
Compare the passages, not the numeric scores across modes. Check scope,
saved text and index freshness before concluding that something is absent.
A saved result can describe an earlier state; rerun to check the live library.

See [Search index](../library/README.md) and [the search page](pages/SearchPage.tsx).
