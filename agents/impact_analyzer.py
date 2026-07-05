"""
Impact Analyzer Agent
======================
Classifies each obligation coming out of the Translator agent as NEW, AMENDS,
SUPERSEDES, or NO_CHANGE relative to the existing compliance knowledge graph (per the
updated tech stack: "LLM + Rule Comparison + Diff Engine"), and resolves which concrete
intermediaries it applies to.

Pipeline position: second stage, between TranslatorAgent and SentinelAgent. Feed it
obligations one at a time as they come out of the Translator; call index_confirmed()
once an obligation is actually accepted into the graph so later circulars diff against
it too.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from agents.llm_client import LLMClient, LLMError
from agents.vector_store import VectorStore
from graph.schema import ChangeType, ImpactResult, Intermediary, Obligation

logger = logging.getLogger("anupalan.impact_analyzer")

DIFF_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "change_type": {"type": "string", "enum": ["NEW", "AMENDS", "SUPERSEDES", "NO_CHANGE"]},
        "reasoning": {"type": "string"},
    },
    "required": ["change_type", "reasoning"],
}

SYSTEM_PROMPT = """You are the Impact Analyzer agent in Anupalan. Given a NEW obligation \
extracted from a circular and the CLOSEST existing obligation already in the compliance \
knowledge graph, decide the relationship between them:

- SUPERSEDES: the new clause explicitly or functionally replaces the old mechanism \
(e.g. DDPI replacing POA as the client-authorisation instrument).
- AMENDS: the new clause modifies part of the old obligation (deadline, scope, \
threshold, applicable segment) but does not fully replace it.
- NO_CHANGE: this is a restatement of an obligation that already exists, with no \
substantive difference.
- NEW: this is not a restatement or modification of the candidate at all - treat the \
candidate as a negative control.

Return ONLY the JSON object described by the schema, with reasoning that cites the \
specific textual difference (or lack of one) - not a generic summary."""

# Below this similarity score there's no plausible existing match, so skip the LLM
# call entirely and call it NEW - saves a model call on the common case.
SIMILARITY_FLOOR = 0.55


@dataclass
class DiffCandidate:
    obligation_id: str
    obligation_text: str
    similarity: float


class ImpactAnalyzerAgent:
    def __init__(self, llm_client: Optional[LLMClient] = None,
                 vector_store: Optional[VectorStore] = None):
        self.llm = llm_client or LLMClient()
        if vector_store is not None:
            self.vector_store = vector_store
        else:
            try:
                self.vector_store = VectorStore(collection_name="anupalan_obligations")
            except RuntimeError:
                logger.warning("Vector store unavailable - every obligation will be treated as NEW.")
                self.vector_store = None

    def analyze(self, obligation: Obligation) -> ImpactResult:
        """Diffs `obligation` against the confirmed-obligation index. Does NOT mutate
        the graph or the index - call index_confirmed() afterwards if you accept it."""
        candidate = self._find_closest_existing(obligation)
        if candidate is None:
            return ImpactResult(
                obligation=obligation, change_type=ChangeType.NEW,
                matched_obligation_id=None, similarity_score=0.0,
                reasoning="No sufficiently similar existing obligation in the graph.",
                affected_intermediaries=[],
            )

        change_type, reasoning = self._classify(obligation, candidate)
        return ImpactResult(
            obligation=obligation, change_type=change_type,
            matched_obligation_id=candidate.obligation_id,
            similarity_score=candidate.similarity, reasoning=reasoning,
            affected_intermediaries=[],
        )

    def resolve_applicability(self, obligation: Obligation,
                               intermediary_directory: list[Intermediary]) -> list[Intermediary]:
        """
        Maps an obligation's free-text `applies_to` tags (from the Translator) onto
        concrete intermediary records, matching on category and, where mentioned,
        segment (e.g. "Qualified Stock Broker").
        """
        applies_to_lower = [tag.lower() for tag in obligation.applies_to]
        matched = []
        for intermediary in intermediary_directory:
            category = intermediary.category.lower()
            category_hit = any(tag in category or category in tag for tag in applies_to_lower)
            segment_hit = bool(intermediary.segment) and any(
                intermediary.segment.lower() in tag for tag in applies_to_lower
            )
            if category_hit or segment_hit:
                matched.append(intermediary)
        return matched

    def index_confirmed(self, obligation: Obligation) -> None:
        """
        Call this once an obligation has been accepted into the knowledge graph (i.e.
        persisted via graph.store.GraphStore), so future circulars get diffed against
        it too.

        This is a deliberate, separate step rather than auto-indexing inside analyze():
        auto-indexing would let a new obligation get compared against sibling
        obligations from the very same extraction batch before any of them are
        confirmed, which isn't the comparison you want.
        """
        if self.vector_store is None:
            return
        self.vector_store.upsert(
            obligation.obligation_id, obligation.obligation_text,
            metadata={"source_circular": obligation.source_circular,
                      "risk_weight": obligation.risk_weight.value},
        )

    def _find_closest_existing(self, obligation: Obligation) -> Optional[DiffCandidate]:
        if self.vector_store is None:
            return None
        matches = self.vector_store.query(obligation.obligation_text, top_k=1)
        if not matches:
            return None
        top = matches[0]
        if top["id"] == obligation.obligation_id:
            return None  # defensive - shouldn't occur given index_confirmed()'s ordering
        if top["similarity"] is None or top["similarity"] < SIMILARITY_FLOOR:
            return None
        return DiffCandidate(obligation_id=top["id"], obligation_text=top["text"],
                              similarity=top["similarity"])

    def _classify(self, obligation: Obligation, candidate: DiffCandidate) -> tuple[ChangeType, str]:
        user_prompt = (
            f"NEW obligation:\n\"\"\"\n{obligation.obligation_text}\n\"\"\"\n\n"
            f"CLOSEST existing obligation (similarity={candidate.similarity:.2f}):\n"
            f"\"\"\"\n{candidate.obligation_text}\n\"\"\""
        )
        try:
            result = self.llm.extract_json(SYSTEM_PROMPT, user_prompt, DIFF_JSON_SCHEMA)
            return ChangeType(result["change_type"].upper()), result["reasoning"]
        except (LLMError, KeyError, ValueError):
            logger.exception("Diff classification failed for %s - flagging for manual review",
                              obligation.obligation_id)
            return ChangeType.AMENDS, "LLM classification failed; flagged for manual review."
