"""Read models for directory evidence. Commercial terms belong to delivered replies."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.industrial.erp_contract import Input


class DiscoveryApproval(Input):
    action: Literal["approve_discovery"]
    snapshot: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    expiresAt: AwareDatetime | None = None


class MatchEvidence(BaseModel):
    name: str
    category: str
    kind: str
    brand: str | None
    source: str
    asOf: date
    city: str
    region: str
    channel: str
    matched: list[str]
    missing: list[str]
    conflicts: list[str]
    certificate: bool
    localOrders: int
    existingParticipant: bool
    reason: str


class Candidate(BaseModel):
    supplier_id: str
    revision: int
    technical_status: Literal["compatible", "verify", "incompatible"]
    contact_eligible: bool
    evidence: MatchEvidence


def candidates(conn: Connection, org: UUID, campaign: str) -> list[Candidate]:
    rows = conn.execute(
        text("""
      SELECT supplier_id,revision,technical_status,contact_eligible,evidence FROM procurement.discovery_candidates
      WHERE organization_id=:org AND campaign_id=:c AND revision=(
        SELECT max(revision) FROM procurement.authorizations WHERE organization_id=:org AND campaign_id=:c
        AND policy_version=2 AND revoke_reason='discovery_finished')
      ORDER BY supplier_id
    """),
        {"org": org, "c": campaign},
    ).mappings()
    return [Candidate.model_validate(row) for row in rows]
