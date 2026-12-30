# Extend Core RAG strategies

Use this guide for custom retrieval, query decomposition, reranking, context
selection, or iterative question answering. These extend **Core RAG**, not the
processor modules. Start in OSII-local; the same contracts transfer to the hosted server.

## Boundaries and code locations

Processor modules contain exactly four OSII processor kinds: **extractor, synthesizer,
enricher, embedder**. A reranker is an optional step in a RAG process. It is not
a fifth kind and does not need a Processor SDK descriptor or registration in
the Services processor list. A RAG pipeline may consume the outputs of those four
components without becoming a processor itself.

| Location under `osii-core/osii/rag/strategies/` | Responsibility |
| --- | --- |
| `contracts.py` | Questions, evidence, scope, limits, decisions, results, and optional reranking contracts |
| `haystack.py` | Bounded single-pass and iterative reference pipelines |
| `reranking.py` | Validate candidate scores and select unchanged original evidence |
| `selected_passages.py` | Find topic words and rank passages within one selected document |
| `comprehensive.py` | Review full saved text in sections and combine findings with checked citations |
| `profiles.py` | Versioned retrieval, reranking, and loop budgets |
| `experiments.py` | Run a profile over explicit adapters; capture candidate/selected IDs and ranking scores |
| `decisions.py` | Shared JSON decision prompt and parser, independent of model transport |
| `adapters.py` | Explicit Core HTTP retrieval and compatible chat endpoint clients |
| `__main__.py` | Offline demonstration and opt-in Core-API experiments |

Keep a reusable new strategy in this package, with focused tests under
`osii-core/rag-tests/`. An external Python project can instead import these
contracts and supply callables; it does not need the dashboard, a new service,
or a copy of the OSII store. Keep framework-specific imports behind optional
adapters. The contracts and reranking helper use only the Python standard library.

Storage, identity, and model-hosting concerns belong in adapters. An already
scope-bound retriever supplies candidates to the strategy. PostgreSQL, sidecar,
and volume implementations remain separate; no strategy guesses the active store
or falls back to another store. A local function and a client of an existing
remote reranking service can satisfy the same RAG contract. Remote compute does
not make that client a processor.

## Strategy contract

The reference runner accepts `Question`, an authorized `Retriever`, a `Decider`,
`Limits`, and a strategy ID (`single-pass` or `iterative`). A custom strategy can
use the same typed inputs/results in its own orchestrator. The reference runner
is not currently a dynamic plugin registry; adding a new strategy ID there is
an explicit code/test change.

- `Retriever(query, top_k=...)` returns `Evidence` already filtered to the caller's
  permitted root, folder, object, or collection. Models cannot replace that scope.
- `Decider(Context)` returns a `Decision`: retrieve with one follow-up query,
  answer with supporting evidence IDs, or abstain. It does not return SQL, file
  paths to open, arbitrary tools, or a new provider to invoke.
- `Evidence.id` must identify a stable passage and representation/version.
  Preserve file identity, text representation, source path, character spans,
  page/region geometry, and available corpus revision. Character offsets belong
  to the identified representation, not an interchangeable OCR/text-layer string.
- `Result` includes the answer, cited and retrieved evidence, steps, stop reason,
  retrieval/decision call counts, and elapsed time. Treat it as an experiment
  record, not proof that the answer is factually correct.

Configure explicit limits and endpoint/model choices. Never implement silent
fallback from a free/unmetered model to a paid one. Keep adapter timeouts and
usage accounting explicit. The reference runner's `max_model_calls` counts
**decider calls**, not arbitrary model calls made inside custom retrieval or
reranking adapters. Its deadline is cooperative between stages; it cannot kill
an in-flight HTTP request. A composite strategy must account for its additional
calls and set appropriate adapter timeouts.

## Optional reranking contract

```python
from osii.rag.strategies import (
    Evidence, RankedEvidence, RerankRequest, RerankResult, Reranker,
)
from osii.rag.strategies.reranking import rerank_evidence
```

`RerankRequest` contains one query, an immutable tuple of authorized candidate
`Evidence`, and `top_k`. It accepts at most 50 unique candidates, 64,000 candidate
text characters, a 4,000-character query, and `top_k` from 1 to 50. Empty candidates
are allowed and do not invoke a reranker. These are initial contract ceilings,
not recommended settings for every dataset.

A `Reranker` is a callable taking that request and returning at most `top_k`
`RankedEvidence(evidence_id, score)` records. It may return fewer, including none.
Scores must be finite numbers, with higher meaning more relevant. They need not
be probabilities or fall between zero and one. An endpoint adapter must map its
native score direction and identifiers to this contract.

Core's `rerank_evidence` helper:

1. gives the callable isolated copies of the candidate data;
2. rejects unknown IDs, duplicate IDs, invalid records, and excessive results;
3. sorts scores descending, preserving input order for ties; and
4. returns the corresponding **original** evidence objects and validated ranking.

The ranker cannot supply replacement source text, new documents, rewritten spans,
or canonical writes through this interface. Nested provenance changes to its
input copies do not affect Core's originals. This contract is not a sandbox for
untrusted Python code.

Passing no reranker explicitly preserves candidate order and selects the first
`top_k`. An endpoint failure propagates; the helper does not silently disable
reranking or choose another model. A broader strategy may implement a declared,
traceable failure policy. An empty ranking is an explicit result, not a reason
to restore discarded candidates silently.

## Replace the Document Q&A passage ranker

For a single file or a one-off selection, Core uses the planner’s search
terms or derives them from the question. It searches the scoped lexical
index once per distinct query. If a selected file has no index hits, Core
chunks its preferred saved text in memory. A topic-free overview can still
use samples. No extra model connection or index build is required.

The default `rank_passages` scores matching terms and adjacent pairs.
Replace it with a callable that implements the existing `Reranker` contract.
For example, an application that imports OSII can register an alternative
before serving requests.

```python
from osii.api.document_qa import passage_ranker
from osii.main import app
from osii.rag.strategies import RankedEvidence, RerankRequest

def custom_rank(request: RerankRequest) -> list[RankedEvidence]:
    # Illustrative term coverage. Replace this score with your own method.
    terms = set(request.query.casefold().split())
    scored = [RankedEvidence(item.id, len(terms.intersection(item.text.casefold().split())))
              for item in request.candidates]
    return sorted(scored, key=lambda item: -item.score)[:request.top_k]

app.dependency_overrides[passage_ranker] = lambda: custom_rank
```

Serve this entry module’s `app` with the usual OSII environment. Removing
the override restores the default. For an in-tree implementation, the
provider in `osii/api/document_qa.py` can return the new callable directly.
Use a local scorer unless the application explicitly authorizes sharing
candidates with another service.

Each call receives candidates from one authorized file. Long files use
batches of at most 50 passages, with the previous winners included in the
next batch. Core validates the returned IDs and scores, keeps the original
passages, and takes one hit per document before taking a second. A question
has room for up to 32 passages shared across distinct reads. The results
flag incomplete coverage. Source selection, storage, citations, model
routing and processor contracts stay in Core.

Run `osii-core/rag-tests/test_selected_passages.py` and
`osii-core/tests/test_qa_sources.py` to check scoring, replacement, coverage,
and scope isolation.

## Replace comprehensive question review

**Examine every file** runs a Core RAG strategy over saved extractor output.
It needs a chat connection. Embeddings and passage ranking are optional
elsewhere and cannot exclude text from this review. The four processor
kinds and their service contracts stay unchanged.

The composition point is `osii.rag.strategies.comprehensive.DEFAULT`.
To change the prompts or grouping, supply a new `ReviewStrategy` there.
To change how evidence is read or combined, implement its `examine`
and `combine` methods. Give every behavior change a new `version`.
Keep model calls behind the supplied `ask` callback, which binds the
approved connection and checkpoints validated replies. An examiner must
return an explicit list for each section, including an empty list when
no evidence qualifies. Keep exact source offsets and use only citations
from the current group when combining findings.

The default reviews sections of up to 16,000 characters and retains up
to four cited findings per section. It combines groups of up to six,
then combines their answers until one remains. An answer can omit detail.
The stored evidence table retains all validated findings and includes
files without findings or readable text. Core computes coverage from the
section boundaries, independently of the model's answer.

`domain/document_qa/comprehensive.py` owns approval, input verification
and the Queue lifecycle. `coverage.py` owns per-file accounting, table
revision publication and paged views. Exercise changes with
`osii-core/tests/test_qa_comprehensive.py`, including scope isolation,
interruption and retries. The dashboard uses the same API for all methods.

## Small standalone example

This deterministic scorer demonstrates composition; it is not a recommended
relevance model. No model, endpoint, corpus, or credentials are needed.

```python
from osii.rag.strategies import Evidence, RankedEvidence, RerankRequest
from osii.rag.strategies.reranking import rerank_evidence

candidates = (
    Evidence("overview:0", "overview", "A report about several detectors."),
    Evidence("calibration:0", "calibration", "The calibration source is 241Am."),
)

def score(request):
    ranked = [
        RankedEvidence(item.id, float("241Am" in item.text))
        for item in request.candidates
    ]
    return sorted(ranked, key=lambda item: -item.score)[:request.top_k]

result = rerank_evidence(RerankRequest("Which isotope?", candidates, top_k=1), score)
assert result.applied
assert result.evidence[0] is candidates[1]
assert result.ranking[0].evidence_id == "calibration:0"
```

To experiment with the current Haystack runner, compose this step inside an
already-authorized retrieval callable:

```python
# scoped_retrieve is an adapter you have already bound to one authorized scope.
def retrieve_for_rag(query, *, top_k):
    candidates = tuple(scoped_retrieve(query, top_k=40))
    request = RerankRequest(query, candidates, top_k=top_k)
    return rerank_evidence(request, score).evidence
```

Then pass `retrieve_for_rag` to `haystack.run(..., retrieve=retrieve_for_rag)`.
For profile execution and ranking traces, use `run_profile` instead:

```python
from osii.rag.strategies import Decision, Question, Scope
from osii.rag.strategies.profiles import get_profile
from osii.rag.strategies.experiments import run_profile

def retrieve(query, *, top_k):
    return candidates[:top_k]  # In real use, bind this adapter to an authorized scope.

def decide(context):
    if not context.evidence:
        return Decision("abstain")
    item = context.evidence[0]
    return Decision("answer", answer=item.text, citation_ids=(item.id,))

experiment = run_profile(
    Question("Which isotope?", Scope("collection", "example")),
    get_profile("hybrid-reranked-v1"), retrieve=retrieve, decide=decide, reranker=score,
)
assert experiment.retrieval[0].reranker_called
```

This example uses the deterministic candidates/scorer above. Its retrieval
callable illustrates the interface; it does not implement hybrid search or
authenticate the collection. The caller owns those adapter responsibilities.

## Profiles and local comparison

| Profile ID | Retrieval | Selection | Maximum rounds |
| --- | --- | --- | --- |
| `lexical-v1` | Keyword/BM25 | Up to 8 passages | 1 |
| `hybrid-v1` | Keyword + vector | Up to 8 passages | 1 |
| `hybrid-reranked-v1` | Hybrid | Up to 40 candidates, rerank to 8 | 1 |
| `iterative-v1` | Hybrid and focused follow-up queries | Up to 8 per search, 24 retained | 3 |

Profiles change query behavior, not ingestion or the selected embedding model.
The reference runner also caps context at 24,000 characters and uses a 90-second
cooperative deadline. Whole passages are retained or omitted; they are never
silently truncated with unchanged source offsets. The ranking stage is bounded
to 64,000 candidate-text characters. A required but missing reranker fails before
retrieval. Changing an existing profile's meaning requires a new versioned ID.
To try your own budgets, construct a `Profile` in Python; to expose a supported
profile in the dashboard, add it explicitly to `PROFILES` and test it.

`Experiment` wraps the normal `Result` with retrieval events: candidate IDs,
selected IDs, validated ranking scores, and whether the ranker ran. `Result`
retains evidence, citations, decisions, usage, stopping reason, and elapsed time.
Decider calls are distinct from actual HTTP chat calls and from reranker calls.
Custom adapters must account for any additional usage they incur.

OSII-local's Chat page exposes the profiles and a two/three-mode comparison.
`osii.rag.local_experiments` composes sidecar retrieval and configured chat over
the shared runner; `/api/chat/profiles`, `/api/chat` with `profile_id`, and
`/api/chat/compare` are thin transport boundaries. The configured/default chat
path retains its prior behavior. The experiment path calls only the selected
primary model and accepts strict JSON decisions; provider failures or malformed
decisions are explicit errors, without another model being chosen automatically.
With extractive-only settings, keyword/hybrid baselines work without chat calls;
iterative planning is unavailable until a chat model is selected.

The optional Core callable is `app.state.rag_reranker`. Deployment configuration
can create it using the [independent endpoint settings](../operations/model-endpoints.md),
or a Python composition root can supply a `Reranker` callable. The dashboard
renders strategy metadata and execution records from Core. Core owns retrieval,
model decisions, and the fixed source references shown in the guide.
The CLI still selects `--strategy` and `--mode`; it has no profile flag.

Comparisons capture question, scope, history, and chat settings once. Each mode
performs its own retrieval; sequential execution, provider variability, and warm
search caches can affect elapsed times. The local adapter reads full indexed
passage text, not the 400-character search preview, preserving its representation
and extraction ID when available. Read guards detect observed index/config,
scope membership, and selected document changes and reject a mixed comparison.
This is **not a transactional snapshot** or a guarantee that the current index is
up to date with every source file. Avoid processing/editing during comparisons.
The older HTTP search adapter still consumes the API's preview contract; a remote
full-passage adapter is separate work.

In **Chat → Chat options**, the question mark beside **RAG strategy** opens
the strategy guide. Its flow explains the planned stages for every strategy,
including Configured chat and strategies with missing prerequisites. Under
**Python source**, open the installed implementation at its definition or copy
the local path and line for your editor.

**Inspect agent trace** opens the actual execution timeline for each answer
or comparison result. Select a step to see its inputs, outputs, evidence,
and exclusions. Follow a document in **Evidence lineage** or use **Open
source** to navigate to its passage. Iterative runs record each follow-up query
and the accumulated context. A failed execution can retain the steps captured
before it stopped.

The local dashboard requests traces with `include_trace: true`. Direct API
clients can use the same flag on chat and comparison requests. Traces live
with the current response and can be downloaded as JSON. Exports can contain
prompts and document excerpts. Experimental chat reports token usage when
the provider supplies it. Configured chat reports provider attempts and timings.

## Tests and review expectations

Run the shared contract/strategy tests from the repository root:

```bash
uv run --package osii --extra rag-haystack --extra dev python -m pytest osii-core/rag-tests -q
```

A custom strategy should demonstrate scope isolation, unchanged evidence and
geometry, bounded calls/context, explicit stopping/abstention, and truthful
failure/usage traces. Rerankers additionally need tests for foreign and duplicate
IDs, score validity, ties, and absent/failed endpoints. Test with deterministic
adapters first. Once real data exists, compare strategies on the same collection
revision and labelled questions; synthetic examples verify plumbing, not quality.

Run `python -m osii.rag.strategies --demo` with the `rag-haystack` extra for
a deterministic offline example. See [architecture](../concepts/architecture.md)
for storage and frontend boundaries.
