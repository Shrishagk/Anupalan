<div align="center">

# 🧭 Anupalan
### Agentic Compliance OS for India's Securities Market

*अनुपालन — Hindi for "compliance" / "adherence"*

**From regulatory text to continuous, auditable compliance — automatically.**

Built for the **SEBI Securities Market TechSprint 2026** · Problem Statement 2 — *Agentic Compliance: From Regulatory Text to Operational Action*

[![Hackathon](https://img.shields.io/badge/SEBI%20Securities%20Market%20TechSprint-2026-6f42c1)](https://www.globalfintechfest.com/gff-hackathons/sebi-techsprint)
[![Track](https://img.shields.io/badge/track-PS2%20Agentic%20Compliance-orange)]()
[![Status](https://img.shields.io/badge/status-prototype-blue)]()
[![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)]()
[![License](https://img.shields.io/badge/license-MIT-green)]()

[Overview](#overview) • [Architecture](#architecture) • [Tech stack](#tech-stack) • [Demo](#demo) • [Getting started](#getting-started)

</div>

---

## Table of contents

- [Overview](#overview)
- [The problem](#the-problem)
- [Proposed solution](#proposed-solution)
- [Why not just a compliance chatbot](#why-not-just-a-compliance-chatbot)
- [Architecture](#architecture)
- [Concrete regulatory scenario](#concrete-regulatory-scenario)
- [Evaluation methodology](#evaluation-methodology)
- [Tech stack](#tech-stack)
- [Key features](#key-features)
- [Business model & commercial potential](#business-model--commercial-potential)
- [Evaluation criteria alignment](#evaluation-criteria-alignment)
- [Demo](#demo)
- [Getting started](#getting-started)
- [Repository structure](#repository-structure)
- [Roadmap](#roadmap)
- [Team](#team)
- [Acknowledgements](#acknowledgements)
- [License](#license)

---

## Overview

**Anupalan** turns SEBI's regulatory text into structured, machine-actionable compliance logic — automatically, and with a verifiable audit trail.

Every time SEBI issues or amends a circular, Anupalan's agent pipeline reads it, extracts the individual obligations it creates, works out which intermediaries and departments are affected, and updates a live compliance graph. From that point on, a second half of the pipeline continuously checks the intermediary's actual evidence against every obligation, flags gaps before they become findings, and keeps a tamper-evident record of everything that happened — ready to hand to an auditor, or to SEBI itself.

**Target users:** stock brokers and investment advisers, starting from SEBI's Master Circulars for each category — the corpus this prototype is built and evaluated on — and architecturally extensible to depositories, AMCs, RTAs, and market infrastructure institutions.

---

## The problem

SEBI's regulatory framework exists as continuously evolving, unstructured text — circulars, master circulars, notifications — while the compliance systems meant to operationalise it need structured, machine-readable rules. That gap creates two distinct pain points:

1. **Dynamic regulatory translation** — interpreting a new or amended requirement, mapping it to affected operational processes, and updating workflows. Today this is manual, circular-by-circular, and produces uneven, delayed, and inconsistent implementation across similarly situated intermediaries.
2. **Ongoing compliance management** — tracking existing obligations, mapping each one to evidence of fulfilment, maintaining audit trails, and catching gaps before they become regulatory findings. This burden falls hardest on smaller intermediaries with thin compliance teams.

Anupalan addresses both with one shared architecture, because both problems share the same root cause: regulatory intent trapped in prose instead of expressed as programmable, auditable logic.

---

## Proposed solution

Anupalan is a four-agent pipeline sitting on top of one shared **compliance knowledge graph** — a single source of truth instead of four disconnected tools:

| Sub-problem (from the brief) | Agent | What it does |
|---|---|---|
| Dynamic regulatory translation | **Translator agent** | Parses circular text, extracts atomic obligations, tags applicable entities and departments |
| Dynamic regulatory translation | **Impact analyzer agent** | Diffs new text against the existing graph — is this a new, amended, or superseded obligation? — and resolves which intermediaries it affects |
| Ongoing compliance management | **Sentinel agent** | Watches deadlines, validates submitted evidence against what an obligation actually requires, flags gaps |
| Ongoing compliance management | **Audit agent** | Turns the graph's history into compliance scores, evidence bundles, and regulator-ready reports |

Everything downstream — the dashboard, the audit trail, the compliance score — is a *view* over the same graph.

---

## Why not just a compliance chatbot

The obvious version of this project is a RAG chatbot you can ask questions about circulars. That's search, not compliance — it produces an answer, not an obligation a system can track, schedule, or audit.

The brief is explicit that the real gap is regulatory intent becoming *programmable, auditable logic*. So the one non-negotiable design choice in Anupalan is that the Translator agent's output is always a structured object — never a chat response:

```json
{
  "obligation_id": "OBL-2025-0114",
  "source_circular": "SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/90 (17 Jun 2025)",
  "change_type": "SUPERSEDES",
  "obligation_text": "Use DDPI, not POA, for client authorisation to debit demat account for delivery/pledging",
  "applies_to": ["Stock Broker", "Depository Participant"],
  "frequency": "one_time_per_client",
  "evidence_required": "Signed DDPI on file per client",
  "risk_weight": "high",
  "confidence_score": 0.94
}
```

Every field here is something a dashboard can render, a deadline engine can schedule, and an auditor can trace back to its source clause. A chat answer can't do any of that.

---

## Architecture

### End-to-end flow

```mermaid

flowchart TD
    IN[("📥 Input sources<br/>Circulars, master circulars,<br/>notifications, amendments")]

    subgraph PIPE["Agentic pipeline"]
        direction TB
        TA["🤖 Translator agent<br/>Extracts obligations, entities<br/>and departments"]
        IA["🔎 Impact analyzer agent<br/>Diffs vs. existing rules, maps<br/>affected intermediaries"]
        SE["🛰️ Sentinel agent<br/>Validates evidence, tracks<br/>deadlines, flags gaps"]
        TA --> IA --> SE
    end

    IN --> TA

    KG[("🧠 Compliance knowledge graph<br/>Circular → Obligation → Role →<br/>Evidence → Status → Audit trail")]

    TA -.-> KG
    IA -.-> KG
    SE -.-> KG
    EXT[("🗄️ External systems<br/>Document storage, SSO, ticketing")] -.-> KG

    AA["📑 Audit agent<br/>Compliance score, evidence<br/>bundles, regulator-ready reports"]
    KG --> AA

    DASH["📊 Dashboard and compliance portal"]
    AA --> DASH

    classDef io fill:#e6f4ea,stroke:#2e7d4f,color:#1b4332,stroke-width:1.5px
    classDef agent fill:#e8f0fe,stroke:#3b5bdb,color:#1c2e6b,stroke-width:1.5px
    classDef graph_node fill:#f2e9fb,stroke:#7048a8,color:#3d1f66,stroke-width:1.5px
    classDef out fill:#fdf1e6,stroke:#d97a1f,color:#6b3d0a,stroke-width:1.5px

    class IN,EXT io
    class TA,IA,SE,AA agent
    class KG graph_node
    class DASH out
```

- **Translator agent** — parses circular/notification text (PDF or HTML), segments it into clause-level chunks, and extracts obligations into the schema above using an LLM with structured/function-calling output, backed by a vector index of the corpus for retrieval.
- **Impact analyzer agent** — runs a semantic diff of the new extraction against the current knowledge graph to classify each obligation as `NEW`, `AMENDS`, `SUPERSEDES`, or `NO_CHANGE`, and resolves which intermediary categories, segments (e.g. Qualified Stock Brokers), and departments it applies to.
- **Compliance knowledge graph** — the shared source of truth: circulars, obligations, applicable roles, evidence, status, and the audit trail, versioned so nothing is ever silently overwritten.
- **Sentinel agent** — for every active obligation, tracks its deadline, ingests submitted evidence, and uses an LLM-based evidence classifier to check the evidence actually *satisfies* what the obligation requires — not just that something was uploaded.
- **Audit agent** — rolls the graph's history into a compliance score, an evidence bundle, and a regulator-ready report, and hash-chains every state change so the trail is tamper-evident.
- **Dashboard & compliance portal** — the human-facing layer: live checklist, deadline calendar, gap alerts, and (roadmap) an aggregated, permissioned view for SEBI itself.
- Low-confidence or high-severity extractions are queued for **human review** before they go live as binding rules — compliance officers stay in the loop, which is what makes this deployable in a legal context rather than just a demo.

### Compliance knowledge graph — data model

```mermaid
erDiagram
    CIRCULAR ||--o{ OBLIGATION : contains
    OBLIGATION }o--o{ INTERMEDIARY : applies_to
    OBLIGATION ||--o{ EVIDENCE : requires
    OBLIGATION ||--|| STATUS : has
    OBLIGATION ||--o{ AUDIT_ENTRY : logs

    CIRCULAR {
        string circular_id
        date issued_date
        string source_url
        string supersedes
    }
    OBLIGATION {
        string obligation_id
        string obligation_text
        string frequency
        string deadline_logic
        string risk_weight
        float confidence_score
    }
    INTERMEDIARY {
        string intermediary_id
        string category
        string segment
    }
    EVIDENCE {
        string evidence_id
        string evidence_type
        string file_ref
        date submitted_on
    }
    STATUS {
        string status_id
        string state
        date last_checked
    }
    AUDIT_ENTRY {
        string entry_id
        string event_type
        string prev_hash
        string curr_hash
        datetime timestamp
    }
```

---

## Concrete regulatory scenario

Anupalan is built and evaluated on SEBI's **Master Circular for Stock Brokers**, using two real, dated editions as a before/after pair:

- **Baseline:** Master Circular dated 9 August 2024
- **Update:** Master Circular dated 17 June 2025 (Ref. `SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/90`), which consolidated over 130 prior circulars and formally superseded the August 2024 edition.

Feeding both editions through the Translator and Impact Analyzer agents surfaces real, verifiable changes, including:

- The **Demat Debit and Pledge Instruction (DDPI)** replacing the **Power of Attorney (POA)** as the mechanism for client authorisation of delivery obligations and securities pledging — a clean `SUPERSEDES` case.
- **Enhanced monitoring for Qualified Stock Brokers (QSBs)** on cybersecurity, investor services, and governance — a new, segment-scoped obligation.
- **Real-time margin verification and client fund tracking** via system alerts and bank/demat account tagging, and a **compulsory annual system audit** requirement — both clean, periodic, evidence-bound obligations, ideal for exercising the Sentinel agent.
- **Grievance redressal and arbitration** obligations, carried forward from the consolidated framework — good for testing applicability mapping against investor-facing processes.

```mermaid
sequenceDiagram
    participant S as SEBI
    participant T as Translator agent
    participant I as Impact analyzer agent
    participant KG as Knowledge graph
    participant CO as Compliance officer

    S->>T: Master Circular for Stock Brokers, 17 Jun 2025
    T->>T: Extract obligations (DDPI, QSB monitoring, audits, ...)
    T->>I: Structured obligation objects
    I->>KG: Compare against 09 Aug 2024 baseline
    I->>I: Detect - POA clause superseded by DDPI
    I->>KG: Write diff (NEW / AMENDS / SUPERSEDES)
    KG->>CO: Alert - "DDPI replaces POA, action needed"
    CO->>KG: Acknowledge, evidence pending
```

This pair of real circulars doubles as the evaluation set described below — both are historically real and publicly verifiable, so this scenario can be checked by anyone, including a judge, against SEBI's own published documents.

---

## Evaluation methodology

Extraction quality is reported, not assumed:

1. Hand-tag every obligation in one chapter of the Master Circular for Stock Brokers (ground truth).
2. Run the Translator agent over the same text.
3. Report **precision**, **recall**, and **F1** against the ground truth, with a breakdown by `confidence_score` bucket — low-confidence extractions should correlate with actual errors, since that's what routes them to human review.
4. Report diff-classification accuracy (`NEW` / `AMENDS` / `SUPERSEDES` / `NO_CHANGE`) on the Aug 2024 → Jun 2025 pair above.

> Fill this section in with your actual measured numbers before submission. A judge will trust a reported "87% recall, 91% precision on 40 hand-tagged obligations" far more than an unqualified "high accuracy" claim.

---

## Tech stack

| Layer | Technology | Purpose |
|---|---|---|
| LLM orchestration | LangChain + OpenAI / Anthropic API | Structured extraction and function-calling against the obligation schema |
| Vector store | Pinecone | Clause-level semantic retrieval over the circular corpus |
| Backend / API | Python, FastAPI | Agent orchestration, REST endpoints |
| Dashboard | Streamlit (MVP) → React (production) | Compliance checklist, gap alerts, audit view |
| Knowledge graph store | PostgreSQL (+ optional Neo4j) | Structured obligation objects, relationships, versioning |
| Audit trail | SHA-256 hash-chained log (MVP) → permissioned DLT (roadmap) | Tamper-evident audit trail |
| Document ingestion | PyMuPDF / pdfplumber | Circular PDF parsing and clause segmentation |
| Evaluation | Custom precision/recall harness | Quantifies extraction and diff-classification quality |

---

## Key features

- 🔍 Clause-level extraction of obligations from unstructured circular text, with confidence scoring
- 🔁 Automated diffing between circular versions — `NEW` / `AMENDS` / `SUPERSEDES` / `NO_CHANGE`
- 🧭 Applicability mapping to intermediary category, segment, and department
- ✅ Continuous evidence validation — checked against what the obligation actually requires, not just presence
- ⏰ Deadline tracking with automatic gap escalation
- 🔗 Tamper-evident, hash-chained audit trail
- 📊 Live compliance dashboard with a compliance health score
- 🧑‍⚖️ Human-in-the-loop review for low-confidence or high-severity rules
- 🗣️ Plain-language compliance co-pilot for smaller intermediaries with thin compliance teams

---

## Business model & commercial potential

**Who pays:**

1. **Intermediaries (direct SaaS).** Tiered subscription by category and scale — a lighter tier for small investment advisers and sub-brokers, the segment the brief explicitly flags as most resource-constrained, scaling up for Qualified Stock Brokers and larger AMCs that need deeper integrations.
2. **RegTech / compliance consulting firms (B2B2B).** License the extraction-and-diff engine as an API that existing compliance platforms plug into, rather than competing head-on with them. This category already exists commercially in India — legal-tech vendors already build compliance-tracking software around these exact circulars, which validates both the demand and the raw-data pipeline.
3. **SEBI / market infrastructure institutions (strategic).** An aggregated, permissioned supervisory dashboard, offered at low or no direct cost, gives SEBI portfolio-level visibility into compliance posture across intermediary categories — "free for the regulator, paid for the regulated."

**Indicative market size:** industry-compiled estimates as of 2025 put registered stockbrokers at roughly 4,900 and registered investment advisers at under 1,000 — before counting depositories, AMCs, RTAs, and MIIs, which the same architecture extends to.

> These are third-party estimates, not SEBI's own published count. Verify current figures against SEBI's live registries before quoting externally: [registered stock brokers](https://www.sebi.gov.in/sebiweb/other/OtherAction.do?doRecognisedFpi=yes&intmId=30) · [registered investment advisers](https://www.sebi.gov.in/sebiweb/other/OtherAction.do?doRecognisedFpi=yes&intmId=13).

**Go-to-market:** start narrow — the Stock Broker master circular, one or two obligation categories, a handful of design-partner brokers — prove extraction accuracy and time-to-compliance improvement, then widen by intermediary category and by regulatory corpus.

---

## Evaluation criteria alignment

| Criterion | How Anupalan addresses it |
|---|---|
| **Market impact** | Directly targets *compliance*, named explicitly in the brief, and *accessibility* — the guided co-pilot mode lowers the resource bar for small intermediaries. Indirectly strengthens *investor protection* by closing gaps before they cause harm, and *market efficiency* by removing divergent, delayed interpretation across similarly situated intermediaries. |
| **Technology stack** | LLM-based structured extraction and diffing (not a chatbot), a graph-structured knowledge base, a hash-chained/blockchain-anchorable audit trail, and a roadmap path to DPI integrations (DigiLocker, Account Aggregator) for automated evidence capture. |
| **Feasibility** | Runs entirely on a public corpus — SEBI's own master circulars — with no dependency on data or system access the team doesn't control. Human-in-the-loop review keeps legal risk bounded, and the RegTech category already has commercial precedent in India. |
| **Scalability** | Marginal cost per new circular is fixed — extraction happens once, reused by every affected intermediary. Marginal cost per new intermediary is near-zero — it reuses the existing rule base. Evidence-checking is embarrassingly parallel. The same schema generalises to every intermediary category SEBI regulates. |
| **Alignment with SEBI's mandate** | *Supervision* — SEBI's own relationship with intermediaries is what's being instrumented. *Market development* — lowers compliance cost and uncertainty, especially for smaller players. *Investor protection* — faster, more consistent compliance and earlier gap detection reduce the chance investor-facing failures go unnoticed. |

---

## Demo

- 🎥 **Demo video (≤3 min):** `add your link here`
- 🖥️ **Live dashboard (if deployed):** `add your link here`
- 🖼️ **Screenshots:** add a before/after view of the Aug 2024 → Jun 2025 diff — it's the single strongest screenshot for this submission, since it's a real, checkable regulatory change.

---

## Getting started

### Prerequisites
- Python 3.11+
- An OpenAI or Anthropic API key
- A Pinecone API key (or swap in any vector store of your choice)
- (Optional) PostgreSQL for the knowledge graph store

### Installation

```bash
git clone https://github.com/<your-org>/anupalan.git
cd anupalan
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### Configuration

Create a `.env` file:

```env
OPENAI_API_KEY=...
PINECONE_API_KEY=...
PINECONE_ENV=...
DATABASE_URL=postgresql://...
```

### Run

```bash
# Ingest a circular and build/update the knowledge graph
python -m anupalan.ingest --file data/master_circular_stock_brokers_jun_2025.pdf

# Launch the dashboard
streamlit run dashboard/app.py
```

<details>
<summary>Running the evaluation harness</summary>

```bash
python -m anupalan.eval --ground-truth data/eval/stock_brokers_ch3_ground_truth.json
```

Outputs precision, recall, F1, and a confidence-vs-error breakdown to `eval/report.json`.

</details>

---

## Repository structure

```
anupalan/
├── agents/
│   ├── translator.py         # Circular parsing + obligation extraction
│   ├── impact_analyzer.py    # Diffing + applicability mapping
│   ├── sentinel.py           # Evidence validation + gap detection
│   └── audit.py              # Compliance scoring + report generation
├── graph/
│   ├── schema.py              # Obligation / evidence / status models
│   └── store.py                # Knowledge graph persistence layer
├── ledger/
│   └── hash_chain.py          # Tamper-evident audit trail
├── dashboard/
│   └── app.py                  # Streamlit compliance portal
├── data/
│   ├── circulars/               # Source PDFs (Aug 2024, Jun 2025, ...)
│   └── eval/                     # Hand-tagged ground truth sets
├── eval/
│   └── harness.py                # Precision / recall / F1 scoring
├── requirements.txt
└── README.md
```

---

## Roadmap

**Built for this submission**
- [x] Translator + Impact analyzer agents on the Stock Broker Master Circular (Aug 2024 → Jun 2025 diff)
- [x] Compliance knowledge graph schema and store
- [x] Sentinel agent with evidence classification
- [x] Hash-chained audit log
- [x] Streamlit dashboard
- [x] Evaluation harness

**Near-term**
- [ ] Investment Adviser Master Circular corpus
- [ ] API integrations for automatic evidence capture (intermediary systems, DigiLocker, Account Aggregator)
- [ ] SEBI-facing aggregated supervisory dashboard

**Longer-term**
- [ ] Depositories, AMCs, RTAs, and MII corpora
- [ ] Permissioned DLT audit trail shared across SEBI, exchanges, and intermediaries
- [ ] Extension to other regulators (RBI, IRDAI) on the same schema

---

## Team

*Add your team's names and roles before submission:*

- **[Name]** — [Role]
- **[Name]** — [Role]

---

## Acknowledgements

Built for the **SEBI Securities Market TechSprint 2026**, part of Global Fintech Fest 2026 — Problem Statement 2: *Agentic Compliance, From Regulatory Text to Operational Action*.

Built on SEBI's publicly available Master Circular for Stock Brokers.

---

## License

MIT — see [LICENSE](LICENSE). Swap for whatever license fits your submission.
