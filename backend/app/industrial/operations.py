"""Authenticated campaign operations projection built from one database snapshot."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.industrial.decision_store import Decision, read_decision
from app.industrial.outreach_reader import Thread, threads
from app.industrial.procurement import Campaign, campaign_view
from app.industrial.supplier_discovery import Candidate, candidates


class Operations(BaseModel):
    campaign: Campaign
    directory: list[Candidate]
    conversations: list[Thread]
    decision: Decision
    scope: Literal["internal", "discovery", "outreach"] | None


def read_operations(conn: Connection, org: UUID, identifier: str) -> Operations:
    campaign = campaign_view(conn, org, identifier)
    conversations = threads(conn, org, identifier, campaign.revision)
    policy = conn.scalar(
        text("""
        SELECT policy_version FROM procurement.authorizations
        WHERE (organization_id,campaign_id,revision)=(:org,:campaign,:revision)
    """),
        {"org": org, "campaign": identifier, "revision": campaign.revision},
    )
    return Operations(
        campaign=campaign,
        directory=candidates(conn, org, identifier),
        conversations=conversations,
        decision=read_decision(
            conn,
            org,
            identifier,
            "urgent",
            campaign=campaign,
            conversation_rows=conversations,
        ),
        scope={1: "internal", 2: "discovery", 3: "outreach"}.get(policy),
    )
