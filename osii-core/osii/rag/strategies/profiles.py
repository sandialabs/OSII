"""Versioned query-time profiles. Selecting one never rebuilds a corpus/index."""
from dataclasses import dataclass
from pathlib import Path

from .contracts import StrategyError


@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    description: str
    retrieval: str
    strategy: str = "single-pass"
    rerank: bool = False
    candidates: int = 8
    evidence: int = 8
    rounds: int = 1

    def __post_init__(self):
        if not self.id or len(self.id) > 100 or not self.name:
            raise StrategyError("A profile requires a bounded ID and name")
        if self.retrieval not in {"lexical", "hybrid", "semantic"} or self.strategy not in {"single-pass", "iterative"}:
            raise StrategyError("Unsupported profile retrieval or strategy")
        if not 1 <= self.evidence <= self.candidates <= 50 or not 1 <= self.rounds <= 8:
            raise StrategyError("Profile budgets exceed the supported limits")
        if self.strategy == "single-pass" and self.rounds != 1:
            raise StrategyError("Single-pass profiles use exactly one round")


PROFILES = (
    Profile("lexical-v1", "Keyword baseline", "One keyword retrieval followed by a grounded answer.", "lexical"),
    Profile("hybrid-v1", "Hybrid baseline", "Keyword and vector retrieval; actual retrieval fallback is reported.", "hybrid"),
    Profile("hybrid-reranked-v1", "Hybrid + reranker", "Retrieve up to 40 passages; rerank and retain up to 8.", "hybrid", rerank=True, candidates=40),
    Profile("iterative-v1", "Iterative hybrid", "Up to three focused searches and chat decisions within the same scope.", "hybrid", strategy="iterative", rounds=3),
)

# Fixed source references shared by the guide and the read-only source endpoint.
STRATEGY_SOURCE = {
    "configured": ("rag/service.py", "def answer_question("),
    "generation": ("rag/generation.py", "def run_chat_completion("),
    "profiles": ("rag/strategies/profiles.py", "PROFILES ="),
    "runner": ("rag/strategies/experiments.py", "def run_profile("),
    "local-run": ("rag/local_experiments.py", "    def run("),
    "pipeline": ("rag/strategies/haystack.py", "def run("),
    "decisions": ("rag/strategies/decisions.py", "def decision_messages("),
    "search": ("domain/services/search.py", "def dashboard_search("),
    "postgres-search": ("domain/storage/postgres_library.py", "    def _search("),
    "reranking": ("rag/strategies/reranking.py", "def rerank_evidence("),
}


def strategy_source(source_id: str) -> dict:
    relative_path, anchor = STRATEGY_SOURCE[source_id]
    path = Path(__file__).resolve().parents[2] / relative_path
    source = path.read_text(encoding="utf-8")
    line = next((i for i, text in enumerate(source.splitlines(), 1) if text.startswith(anchor)), 1)
    return {"path": f"osii-core/osii/{relative_path}", "local_path": str(path), "line": line, "source": source}


def strategy_guide(profile: Profile | None, *, postgres: bool) -> dict:
    search = "postgres-search" if postgres else "search"
    sources = {search: "Retrieve passages"}
    if profile is None:
        steps = [
            ("Search the chosen scope", "Use the configured search mode and return a ranked set of passages."),
            ("Prepare evidence", "Build source excerpts and citation links for the answer."),
            ("Answer", "Try the configured providers in order. An extractive fallback can return source excerpts."),
        ]
        sources["configured"] = "Configured chat"
        sources["generation"] = "Answer generation"
    else:
        search_detail = (
            "Rank passages by keyword matches."
            if profile.retrieval == "lexical" else
            "Combine keyword and semantic ranks when compatible vectors are available. The trace shows the mode actually used."
        )
        steps = [("Search the chosen scope", f"{search_detail} Request up to {profile.candidates} candidates per search.")]
        if profile.rerank:
            steps.append(("Rerank", f"Ask the configured reranker to score candidates and retain up to {profile.evidence}."))
        steps.extend([
            ("Assemble context", "Remove duplicate passages and keep complete evidence within the context budget."),
            ("Decide", "Answer with citations, abstain, or request a focused follow-up."
             if profile.strategy == "iterative" else "Answer with citations or abstain if the evidence is insufficient."),
        ])
        if profile.strategy == "iterative":
            steps.append(("Repeat if needed", f"Keep prior evidence and search again in the same scope, up to {profile.rounds} searches total."))
        for key, label in (("profiles", "Profile settings"), ("local-run", "OSII-local adapters"), ("runner", "Candidate selection"),
                           ("pipeline", "Haystack pipeline"), ("decisions", "Model decision and prompt")):
            sources[key] = label
        if profile.rerank:
            sources["reranking"] = "Reranker contract"
    return {
        "id": profile.id if profile else "default",
        "name": profile.name if profile else "Configured chat",
        "steps": [{"label": label, "detail": detail} for label, detail in steps],
        "sources": [{"id": key, "label": label, "path": f"osii-core/osii/{STRATEGY_SOURCE[key][0]}"}
                    for key, label in sources.items()],
    }


def get_profile(identifier: str) -> Profile:
    for profile in PROFILES:
        if profile.id == identifier:
            return profile
    raise StrategyError("Unknown RAG profile")
