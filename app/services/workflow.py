import re
import time
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import text

from app.integrations.embeddings import get_embedder
from app.integrations.llm import get_llm
from app.services.access import check_access
from app.services.answer import (SYSTEM_PROMPT, build_user_prompt, extract_citations,
                                 extractive_answer, normalize_citations, strip_invalid,
                                 verify_citations)
from app.services.graph import expand_with_graph, impact_for_symbol
from app.services.retrieval import hybrid_retrieve, select_evidence, should_abstain
from app.services.textutil import extract_identifiers

INTENTS = {"qa", "trace", "impact", "review"}


class CopilotState(TypedDict, total=False):
    user_id: int
    repository_id: int
    commit_sha: str
    commit_id: int
    question: str
    intent: str
    evidence: list[dict]
    graph_context: list[dict]
    signals: dict
    abstain: bool
    draft: str
    citations_valid: bool
    invalid_citations: list[str]
    attempts: int
    final_answer: str


def classify_intent(question: str) -> str:
    q = question.lower()
    if re.search(r"\b(what calls|who calls|callers?|break|impact|affect|depends on|uses)\b", q):
        return "impact"
    if re.search(r"\b(what happens|flow|trace|execution|lifecycle)\b", q):
        return "trace"
    if re.search(r"\b(review|diff|commit)\b", q):
        return "review"
    return "qa"


def build_workflow(session, embedder, llm):
    def authorize(state: CopilotState) -> dict:
        # Fail closed: access nahi to retrieval se pehle hi exception
        if not check_access(session, state["user_id"], state["repository_id"]):
            raise PermissionError("no access to repository")
        row = session.execute(
            text("SELECT id FROM repository_commits "
                 "WHERE repository_id = :r AND commit_sha = :s AND status = 'ready'"),
            {"r": state["repository_id"], "s": state["commit_sha"]},
        ).first()
        if not row:
            raise LookupError("commit is not indexed (or not ready)")
        return {"commit_id": row[0], "attempts": 0, "abstain": False}

    def route(state: CopilotState) -> dict:
        intent = classify_intent(state["question"])
        return {"intent": intent if intent in INTENTS else "qa"}  # constrained enum

    def retrieve(state: CopilotState) -> dict:
        fused, signals = hybrid_retrieve(session, state["commit_id"], state["question"], embedder)
        if should_abstain(fused, signals):
            sha = state["commit_sha"][:8]
            msg = (f"I could not find enough evidence in this repository (commit {sha}) to answer "
                   "that. Try naming a file, function, route or error message.")
            return {"abstain": True, "final_answer": msg, "evidence": [], "signals": signals,
                    "citations_valid": True, "graph_context": []}
        return {"evidence": fused, "signals": signals}

    def expand(state: CopilotState) -> dict:
        extra, context = expand_with_graph(session, state["commit_id"], state["evidence"][:15])
        evidence = select_evidence(state["evidence"], extra)
        if state["intent"] == "impact":
            for ident in extract_identifiers(state["question"])[:1]:
                impact = impact_for_symbol(session, state["commit_id"], ident)
                if impact.get("found"):
                    for key in ("direct_callers", "inferred_callers", "tests"):
                        for it in impact[key][:8]:
                            context.append({"relation": key, "source": it["symbol"],
                                            "target": ident, "confidence": it["confidence"]})
        return {"evidence": evidence, "graph_context": context}

    def synthesize(state: CopilotState) -> dict:
        if llm is None:
            return {"draft": extractive_answer(state["question"], state["evidence"])}
        prompt = build_user_prompt(state["question"], state["evidence"], state["graph_context"],
                                   state["intent"], strict=state["attempts"] > 0)
        try:
            return {"draft": normalize_citations(llm.generate(SYSTEM_PROMPT, prompt))}
        except Exception as exc:  # noqa: BLE001  (provider down -> graceful fallback)
            return {"draft": extractive_answer(state["question"], state["evidence"],
                                               note=f"LLM unavailable: {type(exc).__name__}")}

    def verify(state: CopilotState) -> dict:
        valid, invalid = verify_citations(state["draft"], state["evidence"])
        return {"citations_valid": valid, "invalid_citations": invalid,
                "attempts": state["attempts"] + 1}

    def respond(state: CopilotState) -> dict:
        if state.get("abstain"):
            return {}
        if state["citations_valid"]:
            return {"final_answer": state["draft"]}
        cleaned = strip_invalid(state["draft"], state.get("invalid_citations", []))
        warning = ("**Warning:** some citations could not be verified against the indexed commit; "
                   "treat this answer with caution.\n\n")
        return {"final_answer": warning + cleaned}

    g = StateGraph(CopilotState)
    for name, fn in [("authorize", authorize), ("route", route), ("retrieve", retrieve),
                     ("expand", expand), ("synthesize", synthesize), ("verify", verify),
                     ("respond", respond)]:
        g.add_node(name, fn)
    g.add_edge(START, "authorize")
    g.add_edge("authorize", "route")
    g.add_edge("route", "retrieve")
    g.add_conditional_edges("retrieve", lambda s: "respond" if s.get("abstain") else "expand",
                            {"respond": "respond", "expand": "expand"})
    g.add_edge("expand", "synthesize")
    g.add_edge("synthesize", "verify")
    # Retry sirf ek baar (attempts < 2), phir uncertainty ke saath respond
    g.add_conditional_edges(
        "verify",
        lambda s: "synthesize" if (not s["citations_valid"] and s["attempts"] < 2) else "respond",
        {"synthesize": "synthesize", "respond": "respond"},
    )
    g.add_edge("respond", END)
    return g.compile()


def run_copilot(session, user_id: int, repository_id: int, commit_sha: str, question: str) -> dict:
    started = time.perf_counter()
    llm = get_llm()
    graph = build_workflow(session, get_embedder(), llm)
    state = graph.invoke({"user_id": user_id, "repository_id": repository_id,
                          "commit_sha": commit_sha, "question": question})
    latency_ms = int((time.perf_counter() - started) * 1000)

    answer = state["final_answer"]
    evidence = state.get("evidence", [])
    citations = []
    for path, s, e in extract_citations(answer):
        chunk = next((c for c in evidence if c["path"] == path
                      and c["start_line"] <= s and e <= c["end_line"]), None)
        citations.append({"path": path, "start_line": s, "end_line": e,
                          "chunk_id": chunk["id"] if chunk else None})

    trace_id = session.execute(
        text("INSERT INTO query_traces (user_id, repository_id, commit_sha, model, intent, "
             "latency_ms, citations_valid) VALUES (:u, :r, :sha, :m, :i, :l, :v) RETURNING id"),
        {"u": user_id, "r": repository_id, "sha": commit_sha,
         "m": llm.name if llm else "extractive", "i": state.get("intent"),
         "l": latency_ms, "v": bool(state.get("citations_valid"))},
    ).scalar_one()
    for c in citations:
        session.execute(
            text("INSERT INTO answer_citations (trace_id, chunk_id, start_line, end_line) "
                 "VALUES (:t, :c, :s, :e)"),
            {"t": trace_id, "c": c["chunk_id"], "s": c["start_line"], "e": c["end_line"]},
        )
    return {"answer": answer, "citations": citations, "trace_id": trace_id,
            "intent": state.get("intent"), "commit_sha": commit_sha,
            "citations_valid": bool(state.get("citations_valid")),
            "abstained": bool(state.get("abstain")), "latency_ms": latency_ms}