"""
Shared data models for the Anupalan compliance knowledge graph.

These are plain Pydantic models rather than a graph-database-specific schema, so the
same objects flow unchanged through every agent, the store, and the API - whether the
backing store ends up being Neo4j, Postgres, or an in-memory dict during tests.

Mirrors the ER diagram in the README:
    CIRCULAR ||--o{ OBLIGATION : contains
    OBLIGATION }o--o{ INTERMEDIARY : applies_to
    OBLIGATION ||--o{ EVIDENCE : requires
    OBLIGATION ||--|| STATUS : has
    OBLIGATION ||--o{ AUDIT_ENTRY : logs
"""
from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class ChangeType(str, Enum):
    """Output of the Impact Analyzer agent's diff against the existing graph."""

    NEW = "NEW"
    AMENDS = "AMENDS"
    SUPERSEDES = "SUPERSEDES"
    NO_CHANGE = "NO_CHANGE"


class RiskWeight(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ComplianceState(str, Enum):
    """Output of the Sentinel agent's evaluation of one obligation for one intermediary."""

    PENDING = "PENDING"
    COMPLIANT = "COMPLIANT"
    GAP = "GAP"
    OVERDUE = "OVERDUE"
    UNDER_REVIEW = "UNDER_REVIEW"


class Circular(BaseModel):
    circular_id: str
    issued_date: date
    source_url: Optional[str] = None
    supersedes: Optional[str] = None
    title: Optional[str] = None


class Obligation(BaseModel):
    """
    The Translator agent's structured output - see the README's "Why not just a
    compliance chatbot" section. `change_type` is provisional (always NEW) when the
    Translator first creates it; the Impact Analyzer agent resolves the real value.
    """

    obligation_id: str
    source_circular: str
    change_type: ChangeType
    obligation_text: str
    applies_to: list[str] = Field(default_factory=list)
    frequency: str
    evidence_required: str
    risk_weight: RiskWeight
    confidence_score: float
    deadline_logic: Optional[str] = None
    clause_ref: Optional[str] = None
    extracted_at: datetime = Field(default_factory=datetime.utcnow)


class Intermediary(BaseModel):
    intermediary_id: str
    name: Optional[str] = None
    category: str
    segment: Optional[str] = None


class Evidence(BaseModel):
    evidence_id: str
    obligation_id: str
    intermediary_id: str
    evidence_type: str
    file_ref: Optional[str] = None
    submitted_on: date
    raw_text: Optional[str] = None  # short description/extract used by the LLM classifier


class ComplianceStatus(BaseModel):
    status_id: str
    obligation_id: str
    intermediary_id: str
    state: ComplianceState
    last_checked: date
    notes: Optional[str] = None


class AuditEntry(BaseModel):
    entry_id: str
    event_type: str
    payload: dict
    prev_hash: str
    curr_hash: str
    timestamp: datetime


class ImpactResult(BaseModel):
    """Result of ImpactAnalyzerAgent.analyze() - see agents/impact_analyzer.py."""

    obligation: Obligation
    change_type: ChangeType
    matched_obligation_id: Optional[str] = None
    similarity_score: float = 0.0
    reasoning: str = ""
    affected_intermediaries: list[str] = Field(default_factory=list)
