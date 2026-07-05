"""
Audit Agent
===========
Rolls the compliance knowledge graph's history into a risk-weighted compliance score,
an evidence bundle, and a regulator-ready report, relying on the hash-chained ledger so
the trail is tamper-evident. Per the updated tech stack ("FastAPI + Report Generator"),
this exposes both a plain Python class and a FastAPI router that mounts into the main
backend app.

Pipeline position: last stage - reads what Translator/Impact Analyzer/Sentinel have
already written to the graph. It doesn't feed back into the pipeline; everything
downstream of it (dashboard, regulator view) is a read-only view over its output.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from graph.schema import ComplianceState, ComplianceStatus, Obligation, RiskWeight
from graph.store import GraphStore
from ledger.hash_chain import HashChain

logger = logging.getLogger("anupalan.audit")

_RISK_WEIGHTS = {RiskWeight.LOW: 1.0, RiskWeight.MEDIUM: 2.0, RiskWeight.HIGH: 3.0}
_PASSING_STATES = {ComplianceState.COMPLIANT}


class ComplianceScore(BaseModel):
    intermediary_id: str
    score: float  # 0-100, risk-weighted
    total_obligations: int
    compliant: int
    gaps: int
    overdue: int
    under_review: int
    computed_at: datetime


class EvidenceBundle(BaseModel):
    obligation: Obligation
    status: Optional[ComplianceStatus]
    audit_trail: list[dict]


class AuditAgent:
    def __init__(self, hash_chain: Optional[HashChain] = None):
        self.hash_chain = hash_chain or HashChain()

    def compute_compliance_score(self, intermediary_id: str, obligations: list[Obligation],
                                  statuses: list[ComplianceStatus]) -> ComplianceScore:
        """
        Risk-weighted compliance score: each obligation contributes its risk weight to
        the denominator, and only a COMPLIANT status contributes to the numerator. A
        handful of missed high-risk obligations should move the score far more than the
        same number of missed low-risk ones.
        """
        status_by_obligation = {s.obligation_id: s for s in statuses if s.intermediary_id == intermediary_id}
        total_weight = 0.0
        earned_weight = 0.0
        counts = {ComplianceState.COMPLIANT: 0, ComplianceState.GAP: 0,
                  ComplianceState.OVERDUE: 0, ComplianceState.UNDER_REVIEW: 0}

        for obligation in obligations:
            weight = _RISK_WEIGHTS[obligation.risk_weight]
            total_weight += weight
            status = status_by_obligation.get(obligation.obligation_id)
            if status is None:
                continue
            if status.state in counts:
                counts[status.state] += 1
            if status.state in _PASSING_STATES:
                earned_weight += weight

        score = round((earned_weight / total_weight) * 100, 2) if total_weight else 0.0
        return ComplianceScore(
            intermediary_id=intermediary_id, score=score, total_obligations=len(obligations),
            compliant=counts[ComplianceState.COMPLIANT], gaps=counts[ComplianceState.GAP],
            overdue=counts[ComplianceState.OVERDUE], under_review=counts[ComplianceState.UNDER_REVIEW],
            computed_at=datetime.utcnow(),
        )

    def build_evidence_bundle(self, obligation: Obligation,
                               status: Optional[ComplianceStatus]) -> EvidenceBundle:
        trail = self.hash_chain.entries_for(obligation.obligation_id)
        return EvidenceBundle(obligation=obligation, status=status, audit_trail=trail)

    def log_event(self, event_type: str, payload: dict) -> dict:
        """Appends a tamper-evident entry to the ledger for any graph state change -
        call this from wherever obligations/evidence/statuses actually get written."""
        return self.hash_chain.append(event_type=event_type, payload=payload)

    def generate_report(self, intermediary_id: str, obligations: list[Obligation],
                         statuses: list[ComplianceStatus]) -> dict:
        """Regulator-ready report: score + a per-obligation breakdown + open gaps +
        whether the underlying audit trail still verifies as tamper-free."""
        score = self.compute_compliance_score(intermediary_id, obligations, statuses)
        status_by_obligation = {s.obligation_id: s for s in statuses if s.intermediary_id == intermediary_id}

        details = []
        for obligation in obligations:
            status = status_by_obligation.get(obligation.obligation_id)
            details.append({
                "obligation_id": obligation.obligation_id,
                "obligation_text": obligation.obligation_text,
                "source_circular": obligation.source_circular,
                "risk_weight": obligation.risk_weight.value,
                "state": status.state.value if status else ComplianceState.PENDING.value,
                "last_checked": status.last_checked.isoformat() if status else None,
                "notes": status.notes if status else None,
            })
        open_gaps = [d for d in details
                     if d["state"] in (ComplianceState.GAP.value, ComplianceState.OVERDUE.value)]

        return {
            "intermediary_id": intermediary_id,
            "generated_at": datetime.utcnow().isoformat(),
            "score": score.model_dump(),
            "obligations": details,
            "open_gaps": open_gaps,
            "chain_valid": self.hash_chain.verify(),
        }


# --- FastAPI router -------------------------------------------------------------
# Mount with: app.include_router(audit_router, prefix="/audit")

audit_router = APIRouter()
_agent = AuditAgent()


def get_graph_store() -> GraphStore:
    # A fresh driver per request is fine for a hackathon demo; swap this for a
    # lifespan-managed singleton (FastAPI lifespan/app.state) before this goes further.
    return GraphStore()


@audit_router.get("/score/{intermediary_id}", response_model=ComplianceScore)
def get_compliance_score(intermediary_id: str, store: GraphStore = Depends(get_graph_store)) -> ComplianceScore:
    try:
        obligations = store.get_obligations_for_intermediary(intermediary_id)
        statuses = store.get_statuses_for_intermediary(intermediary_id)
    except Exception as exc:  # noqa: BLE001 - surface store/connectivity errors as 502s
        raise HTTPException(status_code=502, detail=f"Graph store error: {exc}") from exc
    return _agent.compute_compliance_score(intermediary_id, obligations, statuses)


@audit_router.get("/report/{intermediary_id}")
def get_report(intermediary_id: str, store: GraphStore = Depends(get_graph_store)) -> dict:
    try:
        obligations = store.get_obligations_for_intermediary(intermediary_id)
        statuses = store.get_statuses_for_intermediary(intermediary_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Graph store error: {exc}") from exc
    return _agent.generate_report(intermediary_id, obligations, statuses)
