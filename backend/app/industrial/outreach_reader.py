"""Tenant-scoped projections of delivered messages and immutable field-level evidence."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.industrial.contracts import OutreachCounts


def outreach_counts(conn: Connection, org: UUID, campaign: str) -> OutreachCounts:
    counts = (
        conn.execute(
            text("""
        WITH scope AS (
            SELECT v.id,v.status FROM industrial.conversations v JOIN industrial.campaign_suppliers p
              ON (p.organization_id,p.id)=(v.organization_id,v.participant_id)
            WHERE (p.organization_id,p.campaign_id)=(:org,:campaign) AND v.revision=(
              SELECT max(revision) FROM procurement.authorizations WHERE organization_id=:org AND campaign_id=:campaign AND policy_version=3))
        SELECT count(*) AS conversations,count(*) FILTER (WHERE status='quote_ready') AS ready,
          (SELECT count(*) FROM industrial.messages m JOIN scope s ON s.id=m.conversation_id
             WHERE organization_id=:org AND sender='buyer') AS sent,
          (SELECT count(DISTINCT m.conversation_id) FROM industrial.messages m JOIN scope s ON s.id=m.conversation_id
             WHERE organization_id=:org AND sender='supplier') AS answered,
          (SELECT count(*) FROM procurement.handoffs h JOIN scope s ON s.id=h.conversation_id
             WHERE organization_id=:org AND resolution IS NULL) AS "openReviews" FROM scope
        """),
            {"org": org, "campaign": campaign},
        )
        .mappings()
        .one()
    )
    return OutreachCounts.model_validate(counts)


class ModelAnalysis(BaseModel):
    origin: Literal["live", "offline_test"]
    status: Literal["review", "failed"]
    fields: dict[str, str | int]
    action: (
        Literal[
            "extract_quote",
            "request_missing_information",
            "flag_technical_mismatch",
            "request_human_review",
        ]
        | None
    ) = None
    missingField: str | None = None
    actionStatus: Literal["valid", "rejected", "not_evaluated"] | None = None
    model: str | None = None
    finance: Literal["matched", "incomplete", "conflicting"] | None = None
    transcript: str | None = None
    missing: list[str] = Field(default_factory=list)


class DeliveredMessage(BaseModel):
    model_analysis: ModelAnalysis | None = None
    id: str
    sender: Literal["buyer", "supplier"]
    body: str
    created_at: datetime
    delivery_status: Literal["pending", "acknowledged", "unknown", "reconciled"]
    mime: Literal["image/png", "audio/wav"] | None
    transcript: str | None


class FieldEvidence(BaseModel):
    status: Literal["unknown", "reported", "verified", "conflicting"]
    value: str | None
    sourceId: str | None
    sourceType: Literal["message", "image", "audio"] | None


class QuoteVersion(BaseModel):
    version: int
    message_id: str
    fields: dict[str, FieldEvidence]
    total_try: Decimal | None
    requested_quantity: Decimal


class Handoff(BaseModel):
    resolution: Literal["closed", "new_approval", "taken_over"] | None
    reason: str
    message_id: str | None
    action: str


class Thread(BaseModel):
    id: str
    supplier_id: str
    name: str
    status: str
    revision: int
    round: int
    reason: str | None
    messages: list[DeliveredMessage] = Field(default_factory=list)
    quotes: list[QuoteVersion] = Field(default_factory=list)
    review: Handoff | None = None


def threads(
    conn: Connection, org: UUID, campaign: str, revision: int | None = None
) -> list[Thread]:
    args = {"o": org, "c": campaign, "rev": revision}
    scoped = """SELECT v.id,v.status,v.revision,v.round,v.reason,p.supplier_id,s.name FROM industrial.conversations v
      JOIN industrial.campaign_suppliers p ON (p.organization_id,p.id)=(v.organization_id,v.participant_id)
      JOIN industrial.suppliers s ON (s.organization_id,s.id)=(p.organization_id,p.supplier_id)
      WHERE p.organization_id=:o AND p.campaign_id=:c AND v.revision=coalesce(CAST(:rev AS bigint),
      (SELECT max(revision) FROM procurement.authorizations WHERE organization_id=:o AND campaign_id=:c AND policy_version=3))"""
    result = {
        r["id"]: Thread.model_validate(r)
        for r in conn.execute(text(scoped + " ORDER BY p.supplier_id"), args).mappings()
    }
    if not result:
        return []
    ids = list(result)
    params = {"o": org, "c": campaign, "ids": ids}
    for row in conn.execute(
        text("""SELECT m.id,m.conversation_id,m.sender,m.body,m.created_at,m.delivery_status,d.mime,
         CASE WHEN m.model_analysis IS NULL THEN d.transcript ELSE m.model_analysis->>'transcript' END AS transcript,m.model_analysis
       FROM industrial.messages m LEFT JOIN procurement.delivered_media d ON (d.organization_id,d.message_id)=(m.organization_id,m.id)
       WHERE m.organization_id=:o AND m.conversation_id=ANY(:ids) ORDER BY m.created_at,m.id"""),
        params,
    ).mappings():
        result[row["conversation_id"]].messages.append(
            DeliveredMessage.model_validate(row)
        )
    for row in conn.execute(
        text("""SELECT conversation_id,version,message_id,fields,total_try,requested_quantity FROM procurement.quote_versions
       WHERE organization_id=:o AND campaign_id=:c AND conversation_id=ANY(:ids) ORDER BY version"""),
        params,
    ).mappings():
        result[row["conversation_id"]].quotes.append(QuoteVersion.model_validate(row))
    for row in conn.execute(
        text("""SELECT conversation_id,reason,message_id,action,resolution FROM procurement.handoffs WHERE organization_id=:o
       AND campaign_id=:c AND conversation_id=ANY(:ids)"""),
        params,
    ).mappings():
        result[row["conversation_id"]].review = Handoff.model_validate(row)
    return list(result.values())
