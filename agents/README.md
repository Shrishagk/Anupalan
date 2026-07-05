# agents/

Implements the four-agent pipeline from the main README — **Translator → Impact
Analyzer → Sentinel → Audit** — all reading and writing the shared models in
`graph/schema.py`.

## Files

| File | Agent | Responsibility |
|---|---|---|
| `translator.py` | Translator | PDF/text ingestion, clause segmentation, LLM-based obligation extraction |
| `impact_analyzer.py` | Impact Analyzer | Semantic diff vs. the existing graph (`NEW`/`AMENDS`/`SUPERSEDES`/`NO_CHANGE`), applicability mapping |
| `sentinel.py` | Sentinel | LangGraph state machine: deadline check → rule engine → LLM evidence classifier → verdict |
| `audit.py` | Audit | Risk-weighted compliance scoring, evidence bundles, regulator-ready reports, FastAPI router |
| `llm_client.py` | *(shared)* | Provider-agnostic LLM wrapper — OpenAI or Gemini, chosen via env var |
| `vector_store.py` | *(shared)* | ChromaDB wrapper used for clause retrieval and obligation deduplication |

Also included so the above actually runs end to end: `graph/schema.py` (Pydantic
models), `graph/store.py` (minimal Neo4j persistence layer), `ledger/hash_chain.py`
(SHA-256 hash-chained ledger). These three are intentionally lightweight starter
implementations, scoped to what the agents need — swap in your real versions as they
solidify.

## Install

```bash
pip install pydantic fastapi neo4j langgraph chromadb openai google-generativeai pymupdf
```

You won't need all of these at once — every provider/store import is lazy, so e.g.
`translator.py` imports fine even without `chromadb` installed; it just can't do
retrieval until you `pip install chromadb`.

## Configuration (`.env`)

```env
LLM_PROVIDER=openai        # or "gemini"
LLM_MODEL=gpt-4o           # or your Gemini model, or whatever you have access to
OPENAI_API_KEY=...
GEMINI_API_KEY=...

CHROMA_PERSIST_DIR=.chroma

NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=...
```

## Minimal end-to-end example

```python
import datetime

from agents.translator import TranslatorAgent
from agents.impact_analyzer import ImpactAnalyzerAgent
from agents.sentinel import SentinelAgent
from agents.audit import AuditAgent
from graph.schema import ChangeType, Evidence
from graph.store import GraphStore

# 1. Translate a circular into obligations
translator = TranslatorAgent()
obligations = translator.translate_circular(
    source_circular="SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/90 (17 Jun 2025)",
    pdf_path="data/circulars/master_circular_stock_brokers_jun_2025.pdf",
)

# 2. Diff each one against the graph and commit the accepted ones
analyzer = ImpactAnalyzerAgent()
store = GraphStore()
for obligation in obligations:
    impact = analyzer.analyze(obligation)
    obligation.change_type = impact.change_type
    if impact.change_type != ChangeType.NO_CHANGE:
        analyzer.index_confirmed(obligation)   # so future circulars diff against it too
        store.upsert_obligation(obligation)

# 3. Evaluate submitted evidence against an obligation
sentinel = SentinelAgent()
status = sentinel.evaluate(
    obligation=obligations[0],
    evidence=[Evidence(
        evidence_id="EVD-1",
        obligation_id=obligations[0].obligation_id,
        intermediary_id="INT-001",
        evidence_type="Signed DDPI",
        submitted_on=datetime.date.today(),
    )],
    intermediary_id="INT-001",
)
store.upsert_status(status)

# 4. Roll it up into a regulator-ready report
audit = AuditAgent()
report = audit.generate_report(
    "INT-001",
    store.get_obligations_for_intermediary("INT-001"),
    store.get_statuses_for_intermediary("INT-001"),
)
```

To mount the Audit agent's REST endpoints into the main FastAPI app:

```python
from fastapi import FastAPI
from agents.audit import audit_router

app = FastAPI()
app.include_router(audit_router, prefix="/audit")
# GET /audit/score/{intermediary_id}
# GET /audit/report/{intermediary_id}
```

## Design notes / where you'll want to extend this

- **`translator.py`**'s `ClauseSegmenter` is a heuristic regex segmenter, not a full
  legal-document parser — good enough to bootstrap extraction, worth revisiting once
  you're running it over the real Master Circular end to end.
- **`impact_analyzer.py`** keeps "confirmed graph obligations" in a separate vector
  collection from "raw clauses" (translator's collection), and only indexes an
  obligation as confirmed via the explicit `index_confirmed()` call — this avoids a new
  obligation being diffed against sibling obligations from the same extraction batch
  before any of them are actually accepted.
- **`sentinel.py`**'s `RuleEngine._rule_not_dated_in_future` only checks evidence isn't
  dated in the future — resolving `deadline_logic` free text (e.g. "within 7 days of
  onboarding") into a concrete per-intermediary due date is the natural next step, and
  would let `_decide()` distinguish "not yet due" from "overdue" instead of treating any
  missing evidence the same way.
- **`graph/store.py`** and **`ledger/hash_chain.py`** are intentionally lightweight (in
  particular, `HashChain` is in-memory, not persisted) since the ask here was the agents
  themselves — wire in your real Neo4j schema and a persisted ledger when ready.
- All four agents take their dependencies (`LLMClient`, `VectorStore`) as constructor
  args with sensible defaults, so they're easy to unit test by passing in mocks/stubs
  instead of hitting a real LLM or database.
