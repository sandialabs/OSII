# Intake queue reliability

An intake run is a batch with a result for each file and each requested stage.
A failed source read should leave that file visible in Activity. A failed
summary or enrichment should independently leave the extracted text available
for browsing and search.

## Recovery available now

- **Retry reading** repeats failed source reads and extraction and reuses completed
  extraction where possible. For a synced file that cannot be read, first make
  it available offline or select an accessible local copy.
- **Build embeddings from saved text** recovers a run that stopped before
  indexing. It uses the file results and chunking settings already saved in
  that run. Inspect Activity for any files it could not read or summarize.
- **Retry embeddings** resumes a failed embedding stage with its saved chunk
  checkpoints. The published index stays available while a run is retried.
  Changing the embedding model calls for an explicit index rebuild.
- After restarting OSII, open **Queue & activity**. The worker reclaims
  interrupted runs once the previous worker's heartbeat expires. **Recover
  interrupted runs** checks for abandoned work without touching active workers.
- Open a failed run to see its stage, affected files, and copyable diagnostics.
  If an original moved or you need a different flow, **Review files for a new
  run** opens Advanced Intake with the affected paths. You can revise the
  selection before queueing it.

**Files → Library health** shows how many saved files have text and summaries.
The attention count reflects unresolved file failures in recent processing
runs. Use the run page for exact stage retries when the original paths and flow
are still valid.

## Local queue stages

The worker saves the source identity and text fingerprint before releasing work
that uses the text. An embedding thread can submit ready text while synthesis
or enrichment is active. It groups waiting files in bounded batches, uses the
existing index writer lock, and publishes checkpoints and index snapshots
through the existing embedding implementation. The SQLite job store keeps
embedding receipts separate from per-file processing receipts, so a progress
write from one stage cannot overwrite the other.

**Queue & activity** shows stage counts. Open a run for per-file status,
prior diagnostics, and retries for reading, summaries, enrichment, or embeddings.
A retry skips successful stages for the same saved text. If reading produces a
different text revision, its dependent stages run against that revision.

## Validation

Test mixed-format batches, unreadable originals, provider outages, and worker
restarts during OCR and indexing. Verify that completed text and published
vectors remain available and that retries resume at the failed stage. Run the
checks against both the Windows and macOS packages and each storage backend.
