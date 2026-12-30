# Libraries, Analyze Library and Search index

- **Libraries** changes which library you are working in. Add a separate
  demo folder here. A collection is a selection *inside* a library.
- **Analyze Library** groups saved records or a scan. Compare modification
  dates with document dates: the first describes a file, the second can be
  inferred from text. Select an author to see the files and recorded source
  of the value. A scan alone does not infer authors from content.
- **Search index** builds or replaces the library-wide vector index from
  saved text. Read all library files first. Check the embedding connection
  before starting: the provider receives passages. Monitor Queue, then
  try a semantic search. A model
  change requires a matching index. Keyword search does not need these vectors.

**Try it:** compare a scan with a processed NIST paper before and after
[Suggest metadata](../files/README.md). Then check the index status before
opening [Explore Topics](../topics/README.md).
