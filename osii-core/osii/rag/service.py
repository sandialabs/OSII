"""Core RAG orchestration, independent of the HTTP transport."""

from pathlib import Path
from contextlib import nullcontext

from osii.domain.artifacts.text_spans import get_text_context_by_span
from osii.domain.services.search import dashboard_search
from osii.rag.config import get_chat_settings
from osii.rag.generation import run_chat_completion
from osii.rag.models import ChatRequest, ChatResponse, CitationModel
from osii.rag.strategies.tracing import AgentTrace


class RagRetrievalError(RuntimeError):
    """Raised when grounded evidence cannot be retrieved."""


class RagGenerationError(RuntimeError):
    """Raised when every configured answer-generation method fails."""


def _evidence(osii_root: Path, results: list[dict]) -> tuple[list[dict], list[CitationModel]]:
    evidence: list[dict] = []
    citations: list[CitationModel] = []
    for item in results:
        snippet = item.get("snippet")
        if (
            not snippet
            and item.get("file_id")
            and item.get("char_start") is not None
            and item.get("char_end") is not None
        ):
            context = get_text_context_by_span(
                osii_root,
                str(item["file_id"]),
                char_start=int(item["char_start"]),
                char_end=int(item["char_end"]),
                context_chars=300,
            )
            snippet = context.get("match_text") if context else None
        row = {
            "file_id": item.get("file_id"),
            "filename": item.get("filename"),
            "source_relpath": item.get("source_relpath"),
            "snippet": snippet,
            "chunk_id": item.get("chunk_id"),
            "segment_id": item.get("segment_id"),
            "page": item.get("page"),
            "char_start": item.get("char_start"),
            "char_end": item.get("char_end"),
            "source_origin": item.get("source_origin"),
        }
        evidence.append(row)
        citations.append(CitationModel(**row))
    return evidence, citations


def answer_question(osii_root: Path, request: ChatRequest, *, retriever=None) -> ChatResponse:
    trace = AgentTrace("default") if request.include_trace else None
    try:
        return _answer_question(osii_root, request, retriever=retriever, trace=trace)
    except (RagRetrievalError, RagGenerationError) as exc:
        if trace:
            exc.agent_trace = trace.export(stop_reason="error")
        raise


def _answer_question(osii_root, request, *, retriever, trace):
    settings = get_chat_settings(osii_root)
    scope = request.scope.model_dump()
    limit = request.top_k or settings.chat_max_results
    trace_args = {"trace": trace} if trace else {}
    with (trace.span("retrieval", "Search the selected scope", query=request.query, scope=scope,
                     mode=settings.preferred_search_mode, top_k=limit) if trace else nullcontext()) as stage:
        try:
            if retriever is None:
                retrieval_mode, results = dashboard_search(
                    osii_root, query=request.query, mode=settings.preferred_search_mode,
                    top_k=limit, scope=scope, **trace_args)
            else:
                from osii.domain.storage.retrieval import RetrievalRequest
                found = retriever.retrieve(RetrievalRequest(request.query, retriever.scope(scope),
                    settings.preferred_search_mode, limit), **trace_args)
                retrieval_mode, results = found.actual_mode, found.legacy_rows()
        except (RuntimeError, ValueError) as exc:
            # A new OSII installation has no chunk manifest until its first run.
            if "No valid chunk rows found in chunk manifest" in str(exc):
                retrieval_mode, results = "empty", []
            else:
                raise RagRetrievalError(str(exc)) from exc
        except Exception as exc:
            raise RagRetrievalError(str(exc)) from exc
        if stage:
            stage.items = results
            stage.outputs.update(output_count=len(results), retrieval_mode=retrieval_mode)

    with (trace.span("context_selection", "Prepare evidence and citation links",
                     input_count=len(results)) if trace else nullcontext()) as stage:
        evidence, citations = _evidence(osii_root, results)
        if stage:
            stage.items = evidence
            stage.outputs.update(output_count=len(evidence))
    failures: list[str] = []
    calls = 0
    for provider in settings.chat_provider_chain:
        model = settings.chat_model
        if provider == "ollama":
            model = settings.ollama_chat_model
        elif provider == "openai":
            model = settings.openai_chat_model or model
        try:
            label = "Extract source excerpts" if provider == "extractive" else "Ask configured chat model"
            with (trace.span("generation", label, provider=provider, model=model,
                             input_count=len(evidence)) if trace else nullcontext()) as stage:
                calls += provider != "extractive"
                answer = run_chat_completion(
                    provider=provider,
                    settings=settings,
                    model=model,
                    query=request.query,
                    scope={**scope, "retrieval_mode": retrieval_mode},
                    history=[turn.model_dump() for turn in request.history],
                    evidence=evidence,
                    **({"trace_stage": stage} if stage else {}),
                )
                if stage:
                    stage.outputs.update(response=answer[:16000], response_truncated=len(answer) > 16000)
            return ChatResponse(
                answer=answer,
                citations=citations,
                provider=provider,
                fallback_used=provider != settings.chat_provider_chain[0],
                retrieval_mode=retrieval_mode,
                agent_trace=trace.export(stop_reason="completed", chat_calls=calls, scope=scope,
                    usage_scope="Configured chat records provider attempts and timings. Token usage is not reported.",
                    warnings=["A configured provider failed. The fallback produced this response."] if failures else []) if trace else None,
            )
        except Exception as exc:
            failures.append(f"{provider}: {exc}")
    raise RagGenerationError("; ".join(failures))
