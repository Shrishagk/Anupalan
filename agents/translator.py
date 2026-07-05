"""
Translator Agent
================
Parses SEBI circular / master circular text (PDF or plain text), segments it into
clause-level chunks, and extracts atomic, machine-actionable obligations using an LLM
with structured output - never a chat response, always the Obligation schema (see the
README's "Why not just a compliance chatbot" section).

Pipeline position: this is the first stage. Its output feeds ImpactAnalyzerAgent
(agents/impact_analyzer.py), which resolves change_type and applicability.
"""
from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from typing import Optional

from agents.llm_client import LLMClient, LLMError
from agents.vector_store import VectorStore
from graph.schema import ChangeType, Obligation, RiskWeight

logger = logging.getLogger("anupalan.translator")

OBLIGATION_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "obligations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "obligation_text": {"type": "string"},
                    "applies_to": {"type": "array", "items": {"type": "string"}},
                    "frequency": {"type": "string"},
                    "evidence_required": {"type": "string"},
                    "risk_weight": {"type": "string", "enum": ["low", "medium", "high"]},
                    "confidence_score": {"type": "number"},
                    "deadline_logic": {"type": "string"},
                },
                "required": ["obligation_text", "applies_to", "frequency",
                             "evidence_required", "risk_weight", "confidence_score"],
            },
        }
    },
    "required": ["obligations"],
}

SYSTEM_PROMPT = """You are the Translator agent in Anupalan, a compliance system for \
India's securities market. You read SEBI circular text and extract ATOMIC, \
machine-actionable obligations - never a summary, never a chat answer.

Rules:
- Each obligation must be a single, independently checkable requirement.
- Split compound clauses ("shall do X and Y") into separate obligations if X and Y are \
independently checkable.
- applies_to must use SEBI intermediary categories (e.g. "Stock Broker", \
"Depository Participant", "Qualified Stock Broker", "Investment Adviser").
- confidence_score reflects how unambiguous the clause is (1.0 = explicit and \
unambiguous, below 0.6 = inferred or vague - these get routed to human review \
downstream, so do not inflate this).
- If a clause creates no obligation (preamble, definitions, repealed text), do not \
invent one - return an empty list for it.

Return ONLY the JSON object described by the schema. No preamble, no markdown fences."""


@dataclass
class Clause:
    clause_ref: str
    text: str


class CircularLoader:
    """Loads raw text out of a circular, whatever its source format."""

    @staticmethod
    def from_pdf(path: str) -> str:
        try:
            import fitz  # PyMuPDF
        except ImportError as exc:
            raise RuntimeError("PyMuPDF not installed - pip install pymupdf") from exc
        text_parts = []
        with fitz.open(path) as doc:
            for page in doc:
                text_parts.append(page.get_text())
        return "\n".join(text_parts)

    @staticmethod
    def from_text_file(path: str) -> str:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()


class ClauseSegmenter:
    """
    Splits circular text into clause-level chunks.

    SEBI circulars number fairly consistently (1., 1.1, 1.1.1, (a), (i), ...). This is
    a heuristic segmenter, not a full legal-document parser: it's deliberately
    conservative, folding short/unparented fragments (stray sub-headings, etc.) into
    the previous clause rather than sending context-less noise to the LLM.
    """

    CLAUSE_PATTERN = re.compile(r"^\s*(\d+(?:\.\d+)*\.?|\([a-z]\)|\([ivx]+\))\s+", re.MULTILINE)

    def segment(self, text: str, min_len: int = 40) -> list[Clause]:
        text = re.sub(r"\r\n?", "\n", text)
        matches = list(self.CLAUSE_PATTERN.finditer(text))
        if not matches:
            return [Clause(clause_ref="1", text=text.strip())] if text.strip() else []

        clauses: list[Clause] = []
        for idx, match in enumerate(matches):
            start = match.start()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
            chunk = text[start:end].strip()
            ref = match.group(1).strip().rstrip(".")
            if len(chunk) < min_len and clauses:
                clauses[-1] = Clause(clauses[-1].clause_ref, clauses[-1].text + " " + chunk)
                continue
            clauses.append(Clause(clause_ref=ref, text=chunk))
        return clauses


class TranslatorAgent:
    def __init__(self, llm_client: Optional[LLMClient] = None,
                 vector_store: Optional[VectorStore] = None,
                 segmenter: Optional[ClauseSegmenter] = None,
                 context_top_k: int = 2, context_similarity_floor: float = 0.75):
        self.llm = llm_client or LLMClient()
        self.segmenter = segmenter or ClauseSegmenter()
        self.context_top_k = context_top_k
        self.context_similarity_floor = context_similarity_floor
        if vector_store is not None:
            self.vector_store = vector_store
        else:
            try:
                self.vector_store = VectorStore(collection_name="anupalan_clauses")
            except RuntimeError:
                logger.warning("Vector store unavailable - continuing without corpus retrieval.")
                self.vector_store = None

    def translate_circular(self, source_circular: str, text: Optional[str] = None,
                            pdf_path: Optional[str] = None) -> list[Obligation]:
        """
        Extracts obligations from one circular.

        Provide either `text` directly or `pdf_path` to a circular PDF.
        `source_circular` should be the human-readable reference used across the
        system, e.g. "SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/90 (17 Jun 2025)".
        """
        if text is None:
            if pdf_path is None:
                raise ValueError("Provide either `text` or `pdf_path`.")
            text = CircularLoader.from_pdf(pdf_path)

        clauses = self.segmenter.segment(text)
        logger.info("Segmented %s into %d clauses", source_circular, len(clauses))

        obligations: list[Obligation] = []
        for clause in clauses:
            context = self._retrieve_similar_context(clause.text)
            obligations.extend(self._extract_from_clause(clause, source_circular, context))
            if self.vector_store:
                self.vector_store.upsert(
                    f"clause-{uuid.uuid4().hex[:10]}", clause.text,
                    metadata={"source_circular": source_circular, "clause_ref": clause.clause_ref},
                )
        return obligations

    def _retrieve_similar_context(self, clause_text: str) -> list[str]:
        """Pulls similar clauses seen in earlier circulars, for extraction consistency.
        Optional enhancement - failure or absence of a vector store just means no
        few-shot context, not a failed extraction."""
        if self.vector_store is None:
            return []
        try:
            matches = self.vector_store.query(clause_text, top_k=self.context_top_k)
        except Exception:
            logger.exception("Context retrieval failed - continuing without it.")
            return []
        return [m["text"] for m in matches
                if m["similarity"] is not None and m["similarity"] >= self.context_similarity_floor]

    def _extract_from_clause(self, clause: Clause, source_circular: str,
                              context: list[str]) -> list[Obligation]:
        context_block = ""
        if context:
            joined = "\n---\n".join(context)
            context_block = (
                f"\n\nSimilar clauses seen in earlier circulars (for consistency of "
                f"phrasing/categorisation only - the clause below is the source of truth):\n{joined}"
            )
        user_prompt = (
            f"Circular: {source_circular}\nClause {clause.clause_ref}:\n\"\"\"\n{clause.text}\n\"\"\""
            f"{context_block}\n\nExtract every atomic obligation this clause creates."
        )
        try:
            result = self.llm.extract_json(SYSTEM_PROMPT, user_prompt, OBLIGATION_JSON_SCHEMA)
        except LLMError:
            logger.exception("Extraction failed for clause %s of %s", clause.clause_ref, source_circular)
            return []

        obligations = []
        for item in result.get("obligations", []):
            try:
                obligations.append(Obligation(
                    obligation_id=f"OBL-{uuid.uuid4().hex[:10].upper()}",
                    source_circular=source_circular,
                    change_type=ChangeType.NEW,  # provisional - ImpactAnalyzerAgent resolves this
                    obligation_text=item["obligation_text"],
                    applies_to=item.get("applies_to", []),
                    frequency=item.get("frequency", "unspecified"),
                    evidence_required=item.get("evidence_required", ""),
                    risk_weight=RiskWeight(str(item.get("risk_weight", "medium")).lower()),
                    confidence_score=float(item.get("confidence_score", 0.5)),
                    deadline_logic=item.get("deadline_logic"),
                    clause_ref=clause.clause_ref,
                ))
            except Exception:
                logger.exception("Skipping malformed obligation from clause %s", clause.clause_ref)
        return obligations
