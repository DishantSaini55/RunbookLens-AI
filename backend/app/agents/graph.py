"""The agent: a LangGraph state machine with two bounded loops.

* Retrieval loop: weak evidence -> rewrite the query -> retrieve again.
* Generation loop: missing citations or unsupported claims -> write the answer again.

Both loops stop after ``max_retries``. Nodes only return updates, and the routing functions
only read the state, so every decision can be tested on its own.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app.agents import claims as c
from app.agents import prompts
from app.agents.grounding import (
    OVERRULE_SUPPORT,
    QUOTE_SUPPORT,
    build_context,
    finalize_citations,
    is_abstention,
    render_context,
    repair_citations,
    titled_sources,
)
from app.agents.state import (
    AgentState,
    AnswerQuality,
    AnswerResult,
    ClaimVerdict,
    EvidenceAssessment,
    GroundednessCheck,
    QueryClassification,
    RewrittenQuery,
    RoutePlan,
    RunContext,
    StandaloneQuestion,
)
from app.core.errors import QueryTimeoutError
from app.retrieval.bm25_index import tokenize
from app.retrieval.retriever import HybridRetriever
from app.retrieval.types import RetrievedChunk, SearchFilters

logger = logging.getLogger(__name__)

INSUFFICIENT_TEXT = (
    "I could not find enough evidence in the knowledge base to answer this reliably. "
    "Try naming the service, error message or document, or upload a document that covers it."
)
OUT_OF_SCOPE_TEXT = (
    "This question is outside the IT knowledge base, so I have not answered it. "
    "I can help with your runbooks, policies, services and incidents."
)
# An out-of-scope verdict is overruled when the index holds a passage at least this relevant.
SCOPE_OVERRIDE_SCORE = 0.5
# Each pass visits at most 13 nodes. This is a second safety net behind the counters.
RECURSION_LIMIT = 100

# (documents in the library, chunks of one document) supplied by the storage layer.
DocumentCatalog = Callable[[], list[tuple[str, str]]]
DocumentReader = Callable[[str], list[RetrievedChunk]]
NodeOutput = tuple[dict[str, Any], dict[str, Any]]


class AgentWorkflow:
    def __init__(
        self, retriever: HybridRetriever, catalog: DocumentCatalog, read_document: DocumentReader
    ) -> None:
        self._retriever = retriever
        self._catalog = catalog
        self._read_document = read_document
        self.graph = self._build()

    # Wiring -------------------------------------------------------------------------------

    def _build(self):
        graph = StateGraph(AgentState, context_schema=RunContext)
        for name in (
            "classify_query",
            "route_query",
            "retrieve",
            "fuse_results",
            "rerank",
            "grade_documents",
            "assess_evidence",
            "rewrite_query",
            "build_context",
            "generate_answer",
            "validate_citations",
            "check_groundedness",
            "evaluate_answer",
            "finalize",
        ):
            graph.add_node(name, self._traced(name, getattr(self, name)))

        graph.add_edge(START, "classify_query")
        graph.add_edge("classify_query", "route_query")
        graph.add_conditional_edges("route_query", after_route, ["retrieve", "finalize"])
        graph.add_edge("retrieve", "fuse_results")
        graph.add_edge("fuse_results", "rerank")
        graph.add_edge("rerank", "grade_documents")
        graph.add_edge("grade_documents", "assess_evidence")
        graph.add_conditional_edges(
            "assess_evidence", after_assessment, ["build_context", "rewrite_query", "finalize"]
        )
        graph.add_edge("rewrite_query", "retrieve")
        graph.add_edge("build_context", "generate_answer")
        graph.add_conditional_edges(
            "generate_answer",
            after_generation,
            ["validate_citations", "rewrite_query", "finalize"],
        )
        graph.add_conditional_edges(
            "validate_citations", after_citations, ["check_groundedness", "generate_answer"]
        )
        graph.add_conditional_edges(
            "check_groundedness",
            after_groundedness,
            ["evaluate_answer", "generate_answer", "finalize"],
        )
        graph.add_conditional_edges(
            "evaluate_answer", after_evaluation, ["rewrite_query", "finalize"]
        )
        graph.add_edge("finalize", END)
        return graph.compile()

    @staticmethod
    def _traced(name: str, node: Callable[[AgentState, RunContext], NodeOutput]):
        def run(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
            context = runtime.context
            if time.monotonic() > context.deadline:
                raise QueryTimeoutError("The question took longer than the configured time limit.")
            if context.emit:
                context.emit({"type": "node_started", "node": name})
            started = time.perf_counter()
            update, detail = node(state, context)
            step = {
                "node": name,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                "detail": detail,
            }
            if context.emit:
                context.emit({"type": "node_finished", **step})
            return {**update, "trace": [step]}

        return run

    def run(
        self, question: str, context: RunContext, history: list[tuple[str, str]] | None = None
    ) -> AnswerResult:
        final = self.graph.invoke(
            {"question": question, "history": history or []},
            config={"recursion_limit": RECURSION_LIMIT},
            context=context,
        )
        result: AnswerResult = final["result"]
        result.trace = final["trace"]
        result.retrieval_ms = sum(
            step["duration_ms"]
            for step in result.trace
            if step["node"] in ("retrieve", "fuse_results", "rerank")
        )
        return result

    # Understanding the question -----------------------------------------------------------

    def classify_query(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        question = state["question"]
        standalone = question
        if state.get("history"):
            transcript = "\n".join(f"{role}: {text[:600]}" for role, text in state["history"][-6:])
            standalone = ctx.llm.structured(
                [
                    ("system", prompts.CONTEXTUALIZE),
                    ("human", f"Conversation:\n{transcript}\n\nLast question: {question}"),
                ],
                StandaloneQuestion,
            ).question.strip()
        category = ctx.llm.structured(
            [("system", prompts.CLASSIFY), ("human", f"Question: {standalone}")],
            QueryClassification,
        ).category
        return (
            {"standalone_question": standalone, "category": category},
            {"category": category, "standalone_question": standalone},
        )

    def route_query(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        question, category = state["standalone_question"], state["category"]
        top_k = ctx.params.top_k
        detail: dict[str, Any] = {}

        if category == "out_of_scope":
            # Do not trust a single label: ask the index before refusing.
            best = self._best_score(question, ctx)
            if best < SCOPE_OVERRIDE_SCORE:
                return {"plan": RoutePlan(top_k)}, {"route": "refuse", "best_score": best}
            category = "knowledge"
            detail["overruled"] = "The index holds a relevant passage."

        named = self._documents_named_in(question, ctx.filters)
        if category == "summarization" and named:
            plan = RoutePlan(top_k, read_document_ids=tuple(named[:2]))
            route = "read documents"
        elif category == "comparison":
            plan = RoutePlan(top_k + 3, balance_documents=True)
            route = "search across documents"
        elif category in ("incident_analysis", "summarization"):
            plan = RoutePlan(top_k + 2)
            route = "wide search"
        else:
            plan = RoutePlan(top_k)
            route = "search"
        return (
            {"category": category, "plan": plan, "search_query": question, "queries": [question]},
            {"route": route, "category": category, **detail},
        )

    def _best_score(self, question: str, ctx: RunContext) -> float:
        hits = self._retriever.semantic(question, 5, ctx.filters)
        ranked = self._retriever.rerank(question, hits)
        return round(ranked[0].rerank_score or 0.0, 3) if ranked else 0.0

    def _documents_named_in(self, question: str, filters: SearchFilters) -> list[str]:
        """Documents the user selected, or whose full title occurs in the question."""
        if filters.document_ids:
            return list(filters.document_ids)
        words = set(tokenize(question))
        found = []
        for document_id, name in self._catalog():
            title = set(tokenize(re.sub(r"[_\-]", " ", name.rsplit(".", 1)[0])))
            if title and title <= words:
                found.append((len(title), document_id))
        return [document_id for _, document_id in sorted(found, reverse=True)]

    # Retrieval ----------------------------------------------------------------------------

    def retrieve(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        attempt = state.get("retrieval_attempts", 0) + 1
        plan, query = state["plan"], state["search_query"]
        if plan.read_document_ids and attempt == 1:
            chunks = [chunk for d in plan.read_document_ids for chunk in self._read_document(d)]
            return (
                {"vector_hits": chunks, "keyword_hits": [], "retrieval_attempts": attempt},
                {"read_chunks": len(chunks)},
            )
        limit = ctx.params.candidate_k
        vector = self._retriever.semantic(query, limit, ctx.filters)
        keyword = self._retriever.keyword(query, limit, ctx.filters)
        return (
            {"vector_hits": vector, "keyword_hits": keyword, "retrieval_attempts": attempt},
            {
                "query": query,
                "attempt": attempt,
                "semantic_hits": len(vector),
                "keyword_hits": len(keyword),
            },
        )

    def fuse_results(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        if self._reading(state):
            candidates = state["vector_hits"]
        else:
            limit = ctx.params.rerank_k + (5 if state["plan"].balance_documents else 0)
            candidates = self._retriever.fuse([state["vector_hits"], state["keyword_hits"]], limit)
        both = sum(1 for x in candidates if x.vector_rank and x.bm25_rank)
        return {"candidates": candidates}, {"candidates": len(candidates), "found_by_both": both}

    def rerank(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        if self._reading(state) or not ctx.params.rerank_enabled:
            return {}, {"skipped": True}
        ranked = self._retriever.rerank(state["search_query"], state["candidates"])
        top = round(ranked[0].rerank_score or 0.0, 3) if ranked else None
        return {"candidates": ranked}, {"reranked": len(ranked), "top_score": top}

    def grade_documents(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        """Drop passages below the threshold and merge the rest with earlier attempts."""
        if self._reading(state):
            return {"evidence": state["candidates"]}, {"kept": len(state["candidates"])}
        threshold = ctx.params.relevance_threshold
        relevant = [
            chunk
            for chunk in state["candidates"]
            if chunk.rerank_score is None or chunk.rerank_score >= threshold
        ]
        best: dict[str, RetrievedChunk] = {}
        for chunk in [*state.get("evidence", []), *relevant]:
            current = best.get(chunk.id)
            if current is None or _score(chunk) > _score(current):
                best[chunk.id] = chunk
        ranked = sorted(best.values(), key=lambda chunk: (-_score(chunk), chunk.id))
        plan = state["plan"]
        if plan.balance_documents:
            ranked = _interleave_documents(ranked)
        evidence = ranked[: plan.top_k]
        return (
            {"evidence": evidence},
            {
                "graded": len(state["candidates"]),
                "relevant": len(relevant),
                "kept": len(evidence),
                "threshold": threshold,
            },
        )

    def assess_evidence(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        """Ask for a quote instead of an opinion, then check that the quote is real."""
        evidence = state["evidence"]
        if not evidence:
            return (
                {"sufficient": False, "missing": "No relevant passage was found."},
                {"sufficient": False, "reason": "no relevant passage"},
            )
        if self._reading(state) or state.get("sufficient"):
            # Evidence is only ever added, so an earlier positive result still holds.
            return {"sufficient": True, "missing": ""}, {"sufficient": True}
        texts, used, _ = build_context(evidence, ctx.params.max_context_chars)
        verdict = ctx.llm.structured(
            [
                ("system", prompts.ASSESS),
                (
                    "human",
                    f"<sources>\n{render_context(texts, used)}\n</sources>\n\n"
                    f"Question: {state['standalone_question']}",
                ),
            ],
            EvidenceAssessment,
        )
        quote = verdict.supporting_quote.strip()
        verified = any(c.lexical_support(quote, text) >= QUOTE_SUPPORT for text in texts)
        # A made-up quote is a warning sign. A missing one is not: the generator may still
        # abstain, and every claim is checked afterwards.
        sufficient = verdict.coverage != "none" and (verified or not quote)
        return (
            {"sufficient": sufficient, "missing": verdict.missing},
            {
                "sufficient": sufficient,
                "coverage": verdict.coverage,
                "quote": quote[:300],
                "quote_verified": verified,
                "missing": verdict.missing,
            },
        )

    def rewrite_query(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        question, tried = state["standalone_question"], state["queries"]
        attempts = "\n".join(f"- {query}" for query in tried)
        query = " ".join(
            ctx.llm.structured(
                [
                    ("system", prompts.REWRITE),
                    (
                        "human",
                        f"Question: {question}\nQueries already tried:\n{attempts}\n"
                        f"Missing: {state.get('missing') or 'unknown'}",
                    ),
                ],
                RewrittenQuery,
            ).query.split()
        )
        if query.lower() in {item.lower() for item in tried}:
            # The model repeated itself. Bare keywords at least give a different search.
            query = " ".join(dict.fromkeys(tokenize(f"{question} {state.get('missing', '')}")))
        return {"search_query": query, "queries": [query]}, {"query": query}

    @staticmethod
    def _reading(state: AgentState) -> bool:
        return bool(state["plan"].read_document_ids) and state["retrieval_attempts"] == 1

    # Generation ---------------------------------------------------------------------------

    def build_context(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        texts, used, removed = build_context(state["evidence"], ctx.params.max_context_chars)
        warnings = []
        if removed:
            warnings.append(
                "Instruction-like text was found in a source and removed before answering."
            )
        if self._reading(state) and len(used) < len(state["evidence"]):
            warnings.append(
                f"The document is long: {len(used)} of {len(state['evidence'])} passages were read."
            )
        return (
            {
                "context": texts,
                "context_chunks": used,
                "generation_attempts": 0,
                "supported_count": -1,
                "feedback": "",
                "warnings": warnings,
            },
            {"passages": len(used), "characters": sum(map(len, texts)), "removed": removed},
        )

    def generate_answer(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        attempt = state["generation_attempts"] + 1
        messages = prompts.answer_messages(
            state["standalone_question"],
            render_context(state["context"], state["context_chunks"]),
            state["category"],
            state["feedback"],
        )
        if ctx.emit:
            ctx.emit({"type": "draft_started", "attempt": attempt})
            pieces = []
            for piece in ctx.llm.stream(messages):
                pieces.append(piece)
                ctx.emit({"type": "draft_token", "text": piece})
            draft = "".join(pieces).strip()
        else:
            draft = ctx.llm.complete(messages)
        abstained = is_abstention(draft)
        update: dict[str, Any] = {
            "draft": c.normalize_markers(draft),
            "generation_attempts": attempt,
            "model_abstained": abstained,
        }
        if abstained:
            update["sufficient"] = False
            update["missing"] = "The passages found so far do not contain the answer."
        return update, {"attempt": attempt, "characters": len(draft), "abstained": abstained}

    def validate_citations(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        """Every marker must point to a retrieved passage."""
        draft, unknown, added = repair_citations(state["draft"], state["context"])
        cited = len(set(c.markers_in(draft)))
        feedback = (
            ""
            if cited
            else "- No sentence had a source number. Add the number of the supporting source, "
            "such as [1], to every factual sentence."
        )
        return (
            {
                "draft": draft,
                "feedback": feedback,
                "checks": {"invalid_citations_removed": len(unknown), "citations_added": added},
            },
            {"cited_sources": cited, "invalid_removed": len(unknown), "added": added},
        )

    def check_groundedness(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        """Combine exact checks on numbers and commands with the model's reading of meaning.

        A model that lists problems tends to list too many. Each claim it flags is therefore
        checked again on its own, against the sources that the claim cites.
        """
        claims = c.split_claims(state["draft"])
        sources = titled_sources(state["context"], state["context_chunks"])
        if not claims:
            return {"unsupported": [], "needs_correction": True}, {"claims": 0}
        numbered = "\n".join(f"{claim.index}. {claim.text}" for claim in claims)
        verdict = ctx.llm.structured(
            [
                ("system", prompts.GROUNDEDNESS),
                (
                    "human",
                    f"<sources>\n{render_context(state['context'], state['context_chunks'])}"
                    "\n</sources>"
                    f"\n\nClaims:\n{numbered}",
                ),
            ],
            GroundednessCheck,
        )
        flagged = set(verdict.unsupported_claims)
        problems: dict[int, str] = {}
        for claim in claims:
            cited = [sources[m - 1] for m in claim.markers]
            # Values from the question are not invented by the model.
            invented = c.invented_specifics(claim.text, [*sources, state["standalone_question"]])
            support = max((c.lexical_support(claim.text, s) for s in cited or sources), default=0)
            if invented:
                problems[claim.index] = f"not in the sources: {', '.join(invented[:4])}"
            elif (
                claim.index in flagged
                and support < OVERRULE_SUPPORT
                and not self._confirm(claim.text, cited or sources, ctx)
            ):
                problems[claim.index] = "not supported by the sources"
            elif not claim.markers:
                problems[claim.index] = "has no source"
        supported = len(claims) - len(problems)
        detail = {
            "claims": len(claims),
            "supported": supported,
            "problems": list(problems.values()),
        }
        if supported < state["supported_count"]:
            # The correction made it worse. Keep the earlier draft and stop correcting.
            return {**state["best_draft"], "needs_correction": False}, {
                **detail,
                "kept_earlier_draft": True,
            }
        by_index = {claim.index: claim.text for claim in claims}
        best = {
            "draft": state["draft"],
            "unsupported": sorted(problems),
            "checks": {"claims": len(claims), "supported_claims": supported},
        }
        return (
            {
                **best,
                "best_draft": best,
                "supported_count": supported,
                "needs_correction": bool(problems),
                "feedback": "\n".join(
                    f'- "{by_index[i][:160]}": {why}' for i, why in problems.items()
                ),
            },
            detail,
        )

    @staticmethod
    def _confirm(claim: str, sources: list[str], ctx: RunContext) -> bool:
        text, _ = c.remove_unknown_markers("\n\n".join(sources), ())
        verdict = ctx.llm.structured(
            [
                ("system", prompts.CLAIM_CHECK),
                ("human", f"<source>\n{text}\n</source>\n\nClaim: {claim}"),
            ],
            ClaimVerdict,
        )
        return verdict.verdict == "supported"

    def evaluate_answer(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        answer = c.drop_claims(state["draft"], state["unsupported"], c.split_claims(state["draft"]))
        verdict = ctx.llm.structured(
            [
                ("system", prompts.ANSWER_QUALITY),
                ("human", f"Question: {state['standalone_question']}\n\nAnswer:\n{answer}"),
            ],
            AnswerQuality,
        )
        related = verdict.response != "unrelated"
        update: dict[str, Any] = {"addresses_question": related}
        if not related:
            update["missing"] = verdict.reason
        return update, {"response": verdict.response, "reason": verdict.reason}

    def finalize(self, state: AgentState, ctx: RunContext) -> NodeOutput:
        retries = max(state.get("retrieval_attempts", 1) - 1, 0) + max(
            state.get("generation_attempts", 1) - 1, 0
        )
        common = {
            "category": state["category"],
            "standalone_question": state["standalone_question"],
            "queries": state.get("queries", []),
            "retrieved": state.get("evidence", []),
            "context": state.get("context", []),
            "checks": state.get("checks", {}),
            "retries": retries,
        }
        warnings = list(dict.fromkeys(state.get("warnings", [])))
        if state["category"] == "out_of_scope":
            result = AnswerResult("out_of_scope", OUT_OF_SCOPE_TEXT, **common)
        elif not _is_answerable(state):
            result = AnswerResult(
                "insufficient_evidence", INSUFFICIENT_TEXT, warnings=warnings, **common
            )
        else:
            draft = state["draft"]
            if state["unsupported"]:
                draft = c.drop_claims(draft, state["unsupported"], c.split_claims(draft))
                warnings.append(
                    f"{len(state['unsupported'])} statement(s) without support were removed."
                )
            if not state.get("addresses_question", True):
                warnings.append("The sources may answer this question only in part.")
            answer, citations = finalize_citations(draft, state["context_chunks"], state["context"])
            result = AnswerResult(
                "answered", answer, citations=citations, warnings=warnings, **common
            )
        return (
            {"result": result, "status": result.status},
            {"status": result.status, "citations": len(result.citations)},
        )


# Routing decisions: pure functions of the state -------------------------------------------


def _retries_left(state: AgentState, runtime: Runtime[RunContext]) -> bool:
    return state["retrieval_attempts"] <= runtime.context.params.max_retries


def after_route(state: AgentState) -> str:
    return "finalize" if state["category"] == "out_of_scope" else "retrieve"


def after_assessment(state: AgentState, runtime: Runtime[RunContext]) -> str:
    if state["sufficient"]:
        # A new search that found nothing new would only produce the same answer again.
        previous = [chunk.id for chunk in state.get("context_chunks", [])]
        current = [chunk.id for chunk in state["evidence"]]
        return "finalize" if previous and set(current) <= set(previous) else "build_context"
    return "rewrite_query" if _retries_left(state, runtime) else "finalize"


def after_generation(state: AgentState, runtime: Runtime[RunContext]) -> str:
    if not state["model_abstained"]:
        return "validate_citations"
    return "rewrite_query" if _retries_left(state, runtime) else "finalize"


def after_citations(state: AgentState, runtime: Runtime[RunContext]) -> str:
    uncited = not c.markers_in(state["draft"])
    if uncited and state["generation_attempts"] <= runtime.context.params.max_retries:
        return "generate_answer"
    return "check_groundedness"


def after_groundedness(state: AgentState, runtime: Runtime[RunContext]) -> str:
    retry = state["generation_attempts"] <= runtime.context.params.max_retries
    if state["needs_correction"] and retry:
        return "generate_answer"
    return "evaluate_answer" if _is_answerable(state) else "finalize"


def after_evaluation(state: AgentState, runtime: Runtime[RunContext]) -> str:
    if state["addresses_question"] or not _retries_left(state, runtime):
        return "finalize"
    return "rewrite_query"


def _is_answerable(state: AgentState) -> bool:
    """At least half of the claims must hold, and at least one must cite a source."""
    if not state.get("sufficient") or state.get("model_abstained") or not state.get("draft"):
        return False
    claims = c.split_claims(state["draft"])
    kept = [claim for claim in claims if claim.index not in set(state.get("unsupported", []))]
    return any(claim.markers for claim in kept) and len(kept) * 2 >= len(claims)


def _score(chunk: RetrievedChunk) -> float:
    return chunk.rerank_score if chunk.rerank_score is not None else (chunk.rrf_score or 0.0)


def _interleave_documents(chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Round-robin over documents, so a comparison sees more than the best match."""
    groups: dict[str, list[RetrievedChunk]] = {}
    for chunk in chunks:
        groups.setdefault(chunk.document_id, []).append(chunk)
    ordered: list[RetrievedChunk] = []
    while groups:
        for key in list(groups):
            ordered.append(replace(groups[key].pop(0)))
            if not groups[key]:
                del groups[key]
    return ordered
