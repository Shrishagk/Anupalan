"""
Sentinel Agent
==============
Continuously watches every active obligation: tracks its deadline, ingests submitted
evidence, and checks - via a rule engine plus an LLM evidence classifier - whether the
evidence actually satisfies what the obligation requires, not just that something was
uploaded.

Per the updated tech stack ("LangGraph Agent + Rule Engine"), this is implemented as a
small LangGraph state machine, so the checks are explicit, inspectable steps rather
than one opaque LLM call:

    check_deadline --(no evidence)--> decide
                   --(has evidence)--> run_rules --> classify_evidence --> decide

Pipeline position: runs continuously/on a schedule against obligations already in the
graph (post Impact-Analyzer), independent of new-circular ingestion.
"""
from __future__ import annotations

import logging
import uuid
from datetime import date
from typing import Optional, TypedDict

from agents.llm_client import LLMClient, LLMError
from graph.schema import ComplianceState, ComplianceStatus, Evidence, Obligation

logger = logging.getLogger("anupalan.sentinel")

EVIDENCE_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "satisfies_obligation": {"type": "boolean"},
        "confidence": {"type": "number"},
        "reasoning": {"type": "string"},
    },
    "required": ["satisfies_obligation", "confidence", "reasoning"],
}

SYSTEM_PROMPT = """You are the Sentinel agent in Anupalan. You are given an obligation, \
the evidence it requires, and evidence actually submitted by an intermediary. Decide \
whether the evidence, on its face, satisfies the requirement - not merely whether a \
file exists. Be strict: a wrong document type, an expired document, or a document that \
doesn't cover the required scope should be marked as NOT satisfying the obligation.

Return ONLY the JSON object described by the schema."""


class RuleEngine:
    """
    Deterministic, cheap checks that don't need an LLM call. These run before the LLM
    evidence classifier so obviously-missing or obviously-mismatched evidence is caught
    without spending a model call on it.
    """

    def __init__(self):
        self._rules = [
            self._rule_evidence_present,
            self._rule_evidence_type_matches,
            self._rule_not_dated_in_future,
        ]

    def run(self, obligation: Obligation, evidence: list[Evidence], today: date) -> list[dict]:
        return [rule(obligation, evidence, today) for rule in self._rules]

    @staticmethod
    def _rule_evidence_present(obligation: Obligation, evidence: list[Evidence], today: date) -> dict:
        passed = len(evidence) > 0
        detail = f"{len(evidence)} item(s) on file." if passed else "No evidence submitted."
        return {"rule": "evidence_present", "passed": passed, "detail": detail}

    @staticmethod
    def _rule_evidence_type_matches(obligation: Obligation, evidence: list[Evidence], today: date) -> dict:
        if not evidence:
            return {"rule": "evidence_type_matches", "passed": False, "detail": "No evidence to check."}
        # Heuristic substring match - deliberately simple; the LLM classifier below is
        # what actually judges whether the evidence *content* satisfies the obligation.
        expected = obligation.evidence_required.lower()
        hit = any(ev.evidence_type.lower() in expected or expected in ev.evidence_type.lower()
                  for ev in evidence)
        detail = ("Evidence type matches expectation." if hit else
                  f"Submitted type(s) {[ev.evidence_type for ev in evidence]} don't obviously "
                  f"match expected '{obligation.evidence_required}'.")
        return {"rule": "evidence_type_matches", "passed": hit, "detail": detail}

    @staticmethod
    def _rule_not_dated_in_future(obligation: Obligation, evidence: list[Evidence], today: date) -> dict:
        if not evidence:
            return {"rule": "not_dated_in_future", "passed": True, "detail": "No evidence to check."}
        future = [ev for ev in evidence if ev.submitted_on > today]
        passed = not future
        detail = "OK" if passed else f"{len(future)} item(s) have a future submission date."
        return {"rule": "not_dated_in_future", "passed": passed, "detail": detail}


class SentinelState(TypedDict):
    obligation: Obligation
    evidence: list[Evidence]
    intermediary_id: str
    today: date
    rule_results: list[dict]
    llm_verdict: Optional[dict]
    final_status: Optional[ComplianceState]
    notes: list[str]


def _check_deadline(state: SentinelState) -> dict:
    obligation = state["obligation"]
    notes = list(state["notes"])
    notes.append(f"Deadline logic: {obligation.deadline_logic or 'none specified'}")
    return {"notes": notes}


def _route_after_deadline_check(state: SentinelState) -> str:
    return "continue" if state["evidence"] else "no_evidence"


def _run_rules(state: SentinelState) -> dict:
    results = RuleEngine().run(state["obligation"], state["evidence"], state["today"])
    return {"rule_results": results}


def _classify_evidence(state: SentinelState, llm: LLMClient) -> dict:
    obligation, evidence = state["obligation"], state["evidence"]
    evidence_summary = "\n".join(
        f"- type={ev.evidence_type}, submitted_on={ev.submitted_on}, ref={ev.file_ref}"
        + (f", notes={ev.raw_text}" if ev.raw_text else "")
        for ev in evidence
    )
    user_prompt = (
        f"Obligation: {obligation.obligation_text}\n"
        f"Evidence required: {obligation.evidence_required}\n\n"
        f"Submitted evidence:\n{evidence_summary}"
    )
    try:
        verdict = llm.extract_json(SYSTEM_PROMPT, user_prompt, EVIDENCE_JSON_SCHEMA)
    except LLMError:
        logger.exception("Evidence classification failed for %s", obligation.obligation_id)
        verdict = {"satisfies_obligation": False, "confidence": 0.0,
                   "reasoning": "LLM classification failed; routed to manual review."}
    return {"llm_verdict": verdict}


def _decide(state: SentinelState) -> dict:
    if not state["evidence"]:
        # No evidence at all: OVERDUE if this obligation has a deadline concept,
        # otherwise just an open GAP.
        status = ComplianceState.OVERDUE if state["obligation"].deadline_logic else ComplianceState.GAP
        return {"final_status": status, "notes": state["notes"] + ["No evidence submitted."]}

    rules_passed = all(r["passed"] for r in state["rule_results"])
    verdict = state["llm_verdict"] or {}
    llm_confidence = verdict.get("confidence", 0.0)
    llm_ok = bool(verdict.get("satisfies_obligation")) and llm_confidence >= 0.6

    if rules_passed and llm_ok:
        status = ComplianceState.COMPLIANT
    elif llm_confidence < 0.6:
        status = ComplianceState.UNDER_REVIEW
    else:
        status = ComplianceState.GAP

    notes = state["notes"] + [f"Rules passed: {rules_passed}", f"LLM verdict: {verdict}"]
    return {"final_status": status, "notes": notes}


class SentinelAgent:
    def __init__(self, llm_client: Optional[LLMClient] = None):
        self.llm = llm_client or LLMClient()
        self._graph = self._build_graph()

    def _build_graph(self):
        try:
            from langgraph.graph import END, StateGraph
        except ImportError as exc:
            raise RuntimeError("langgraph not installed - pip install langgraph") from exc

        workflow = StateGraph(SentinelState)
        workflow.add_node("check_deadline", _check_deadline)
        workflow.add_node("run_rules", _run_rules)
        workflow.add_node("classify_evidence", lambda s: _classify_evidence(s, self.llm))
        workflow.add_node("decide", _decide)

        workflow.set_entry_point("check_deadline")
        workflow.add_conditional_edges(
            "check_deadline", _route_after_deadline_check,
            {"no_evidence": "decide", "continue": "run_rules"},
        )
        workflow.add_edge("run_rules", "classify_evidence")
        workflow.add_edge("classify_evidence", "decide")
        workflow.add_edge("decide", END)
        return workflow.compile()

    def evaluate(self, obligation: Obligation, evidence: list[Evidence],
                 intermediary_id: str, today: Optional[date] = None) -> ComplianceStatus:
        initial_state: SentinelState = {
            "obligation": obligation, "evidence": evidence,
            "intermediary_id": intermediary_id, "today": today or date.today(),
            "rule_results": [], "llm_verdict": None, "final_status": None, "notes": [],
        }
        result = self._graph.invoke(initial_state)
        return ComplianceStatus(
            status_id=f"STA-{uuid.uuid4().hex[:10].upper()}",
            obligation_id=obligation.obligation_id,
            intermediary_id=intermediary_id,
            state=result["final_status"],
            last_checked=today or date.today(),
            notes="; ".join(result["notes"]),
        )
