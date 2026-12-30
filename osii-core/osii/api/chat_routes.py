"""HTTP adapter for grounded chat owned by OSII Core."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from osii.rag import (
    ChatRequest,
    ChatResponse,
    RagGenerationError,
    RagRetrievalError,
    answer_question,
)

from osii.rag.models import CompareRequest, ComparisonResponse
from osii.rag.local_experiments import answer_experiment, compare_profiles, profile_catalog, CorpusChanged
from osii.rag.strategies import StrategyError
from osii.rag.strategies.profiles import strategy_source


router = APIRouter(prefix="/api", tags=["chat"])
source_router = APIRouter(prefix="/api", tags=["chat"])


@source_router.get("/chat/strategy-source/{source_id}")
def source(source_id: str):
    try:
        return strategy_source(source_id)
    except (KeyError, OSError) as exc:
        raise HTTPException(404, "Strategy source is unavailable") from exc


@router.get("/chat/health")
def chat_health() -> dict[str, str]:
    return {"status": "ok", "service": "osii-core-chat"}


@router.post("/chat", response_model=ChatResponse)
def chat(request: Request, payload: ChatRequest):
    try:
        if payload.profile_id != "default":
            return answer_experiment(request.app.state.osii_root.resolve(), payload,
                                     reranker=getattr(request.app.state, "rag_reranker", None))
        from osii.rag.catalog_answer import index_answer
        root = request.app.state.osii_root.resolve()
        return index_answer(root, payload) or answer_question(root, payload)
    except CorpusChanged as exc:
        raise HTTPException(409, str(exc)) from exc
    except StrategyError as exc:
        return chat_error(exc, 422, str(exc))
    except RagRetrievalError as exc:
        return chat_error(exc, 502, f"Failed to retrieve grounded evidence: {exc}")
    except RagGenerationError as exc:
        return chat_error(exc, 502, f"Failed to generate chat response: {exc}")


def chat_error(exc: Exception, status: int, detail: str):
    trace = getattr(exc, "agent_trace", None)
    return JSONResponse(status_code=status, content={
        "detail": detail, **({"agent_trace": trace} if trace else {}),
    })


@router.get("/chat/profiles")
def profiles(request: Request):
    return profile_catalog(request.app.state.osii_root.resolve(), getattr(request.app.state, "rag_reranker", None))


@router.post("/chat/compare", response_model=ComparisonResponse)
def compare(request: Request, payload: CompareRequest):
    try:
        return compare_profiles(request.app.state.osii_root.resolve(), payload,
                                reranker=getattr(request.app.state, "rag_reranker", None))
    except CorpusChanged as exc:
        raise HTTPException(409, str(exc)) from exc
    except StrategyError as exc:
        raise HTTPException(422, str(exc)) from exc
