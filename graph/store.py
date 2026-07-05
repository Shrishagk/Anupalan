"""
Compliance knowledge graph persistence layer, backed by Neo4j (per the updated tech
stack). This is intentionally a thin, agent-facing interface: agents/*.py never touch
the driver or write Cypher directly, they call methods here.

This is a lightweight starter implementation scoped to what agents/ needs - expand the
Cypher as your real schema and query patterns solidify.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from graph.schema import ComplianceStatus, Evidence, Intermediary, Obligation

logger = logging.getLogger("anupalan.graph.store")


class GraphStore:
    def __init__(self, uri: Optional[str] = None, user: Optional[str] = None,
                 password: Optional[str] = None):
        try:
            from neo4j import GraphDatabase
        except ImportError as exc:
            raise RuntimeError("neo4j package not installed - pip install neo4j") from exc

        uri = uri or os.getenv("NEO4J_URI", "bolt://localhost:7687")
        user = user or os.getenv("NEO4J_USER", "neo4j")
        password = password or os.getenv("NEO4J_PASSWORD", "")
        self._driver = GraphDatabase.driver(uri, auth=(user, password))

    def close(self) -> None:
        self._driver.close()

    def __enter__(self) -> "GraphStore":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # -- Writes -------------------------------------------------------------------

    def upsert_obligation(self, obligation: Obligation) -> None:
        query = """
        MERGE (c:Circular {circular_id: $source_circular})
        MERGE (o:Obligation {obligation_id: $obligation_id})
        SET o += $props
        MERGE (c)-[:CONTAINS]->(o)
        """
        with self._driver.session() as session:
            session.run(query, obligation_id=obligation.obligation_id,
                        source_circular=obligation.source_circular,
                        props=obligation.model_dump(mode="json"))

    def link_intermediary(self, obligation_id: str, intermediary: Intermediary) -> None:
        query = """
        MERGE (i:Intermediary {intermediary_id: $intermediary_id})
        SET i += $props
        WITH i
        MATCH (o:Obligation {obligation_id: $obligation_id})
        MERGE (o)-[:APPLIES_TO]->(i)
        """
        with self._driver.session() as session:
            session.run(query, intermediary_id=intermediary.intermediary_id,
                        props=intermediary.model_dump(mode="json"),
                        obligation_id=obligation_id)

    def record_evidence(self, evidence: Evidence) -> None:
        query = """
        MATCH (o:Obligation {obligation_id: $obligation_id})
        MERGE (e:Evidence {evidence_id: $evidence_id})
        SET e += $props
        MERGE (o)-[:REQUIRES]->(e)
        """
        with self._driver.session() as session:
            session.run(query, obligation_id=evidence.obligation_id,
                        evidence_id=evidence.evidence_id,
                        props=evidence.model_dump(mode="json"))

    def upsert_status(self, status: ComplianceStatus) -> None:
        query = """
        MATCH (o:Obligation {obligation_id: $obligation_id})
        MERGE (s:Status {obligation_id: $obligation_id, intermediary_id: $intermediary_id})
        SET s += $props
        MERGE (o)-[:HAS]->(s)
        """
        with self._driver.session() as session:
            session.run(query, obligation_id=status.obligation_id,
                        intermediary_id=status.intermediary_id,
                        props=status.model_dump(mode="json"))

    # -- Reads --------------------------------------------------------------------

    def get_obligation(self, obligation_id: str) -> Optional[Obligation]:
        query = "MATCH (o:Obligation {obligation_id: $obligation_id}) RETURN o"
        with self._driver.session() as session:
            record = session.run(query, obligation_id=obligation_id).single()
            return Obligation(**dict(record["o"])) if record else None

    def get_obligations_for_intermediary(self, intermediary_id: str) -> list[Obligation]:
        query = """
        MATCH (i:Intermediary {intermediary_id: $intermediary_id})<-[:APPLIES_TO]-(o:Obligation)
        RETURN o
        """
        with self._driver.session() as session:
            records = session.run(query, intermediary_id=intermediary_id)
            return [Obligation(**dict(record["o"])) for record in records]

    def get_statuses_for_intermediary(self, intermediary_id: str) -> list[ComplianceStatus]:
        query = "MATCH (s:Status {intermediary_id: $intermediary_id}) RETURN s"
        with self._driver.session() as session:
            records = session.run(query, intermediary_id=intermediary_id)
            return [ComplianceStatus(**dict(record["s"])) for record in records]

    def get_evidence_for_obligation(self, obligation_id: str) -> list[Evidence]:
        query = """
        MATCH (o:Obligation {obligation_id: $obligation_id})-[:REQUIRES]->(e:Evidence)
        RETURN e
        """
        with self._driver.session() as session:
            records = session.run(query, obligation_id=obligation_id)
            return [Evidence(**dict(record["e"])) for record in records]
