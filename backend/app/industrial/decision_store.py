"""Read model for decisions drawn from authenticated, tenant-scoped evidence."""

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.industrial.decision_engine import (
    REVIEWABLE,
    WEIGHTS,
    History,
    Offer,
    Profile,
    TermsEvidence,
    day,
    evaluate,
    rank,
)
from app.industrial.outreach_reader import DeliveredMessage, Thread, threads
from app.industrial.procurement import Campaign, campaign_view


class OfferRecord(Offer):
    sources: list[DeliveredMessage]
    original_fields: dict[str, TermsEvidence]
    supplier_total: Decimal | None = None


class Draft(BaseModel):
    id: str
    approved_by: UUID
    created_at: datetime
    status: str
    profile: Profile
    selected: OfferRecord
    quantity: Decimal
    total: Decimal


class Decision(BaseModel):
    token: str
    status: str
    revision: int
    cursor: int
    quantity: Decimal
    deadline: date
    as_of: date
    sku: str
    unit: str
    specification: str
    certificate: str
    profile: Profile
    weights: dict[str, int]
    can_manage: bool
    offers: list[OfferRecord]
    ranked: list[str]
    recommended: str | None
    provisional: bool
    draft: Draft | None
    comparison: str | None
    cost_difference: Decimal | None
    depletion_date: date | None
    delivery_buffer_days: int | None


def _offer(
    thread: Thread, catalog: dict, history: History | None, reviews: dict
) -> OfferRecord:
    quote = thread.quotes[-1] if thread.quotes else None
    handoff_message = next(
        (
            m
            for m in thread.messages
            if thread.review and m.id == thread.review.message_id and m.model_analysis
        ),
        None,
    )
    model_only = handoff_message is not None and (
        quote is None or quote.message_id != handoff_message.id
    )
    source = (
        handoff_message.id
        if model_only and handoff_message
        else quote.message_id
        if quote
        else None
    )
    version = quote.version if quote and not model_only else 0
    evidence = catalog.get("evidence", {})
    original: dict[str, TermsEvidence] = {}
    if quote and not model_only:
        original = {
            name: TermsEvidence(
                value=field.value,
                status=field.status,
                message_id=field.sourceId,
                source_type=field.sourceType or "message",
            )
            for name, field in quote.fields.items()
            if field.sourceId
        }
    if model_only and handoff_message and handoff_message.model_analysis:
        fields = handoff_message.model_analysis.fields
        # Model observations still need review. Only directly equivalent terms are projected.
        names = {
            "code": "code",
            "unitPrice": "unitPrice",
            "unit": "unit",
            "priceUnit": "priceUnit",
            "currency": "currency",
            "paymentDays": "paymentDays",
            "quantity": "offered",
            "delivery": "delivery",
            "subtotal": "declaredNet",
            "total": "declaredTotal",
            "freight": "freight",
            "vatPct": "vatPct",
            "discountPct": "discountPct",
            "validUntil": "validUntil",
        }
        original = {
            target: TermsEvidence(
                value=str(fields[key]),
                status="reported",
                message_id=handoff_message.id,
                source_type="image" if handoff_message.mime == "image/png" else "audio",
            )
            for key, target in names.items()
            if key in fields
        }
    reviewed = reviews.get((thread.id, source, version), {})
    fields_for_decision = original.copy()
    if reviewed and source:
        for name, value in reviewed["reviewed_values"].items():
            base = original.get(name)
            fields_for_decision[name] = TermsEvidence(
                value=value,
                status="human_reviewed",
                message_id=base.message_id if base else source,
                source_type=base.source_type if base else "message",
            )
    reason = thread.review.reason if thread.review else thread.reason
    if model_only and not reason:
        reason = "model_review"
    message_ids = {field.message_id for field in fields_for_decision.values()} | {
        source
    }
    offer = OfferRecord(
        id=thread.id,
        supplier_id=thread.supplier_id,
        supplier=thread.name,
        source_message=source,
        version=version,
        technical_status=catalog.get("technical_status"),
        certificate=evidence.get("certificate"),
        catalog_as_of=day(evidence.get("asOf")),
        catalog_source=evidence.get("source"),
        history=history,
        review_allowed=bool(source)
        and (not reason or reason in REVIEWABLE)
        and (
            not model_only
            or bool(
                handoff_message
                and handoff_message.model_analysis
                and handoff_message.model_analysis.status == "review"
            )
        ),
        review_id=str(reviewed["id"]) if reviewed else None,
        review_reason=reviewed.get("reason"),
        sources=[
            m for m in thread.messages if m.sender == "supplier" and m.id in message_ids
        ],
        original_fields=original,
        fields=fields_for_decision,
        supplier_total=quote.total_try if quote and not model_only else None,
    )
    return offer


def read_decision(
    conn: Connection,
    org: UUID,
    campaign_id: str,
    profile: Profile,
    *,
    campaign: Campaign | None = None,
    conversation_rows: list[Thread] | None = None,
) -> Decision:
    campaign = campaign or campaign_view(conn, org, campaign_id)
    p = campaign.parameters
    args = {
        "o": org,
        "c": campaign_id,
        "rev": campaign.revision,
        "material": p.material,
    }
    today = conn.execute(
        text("SELECT (clock_timestamp() AT TIME ZONE 'Europe/Istanbul')::date")
    ).scalar_one()
    material = conn.execute(
        text(
            "SELECT sku,unit FROM industrial.materials WHERE (organization_id,id)=(:o,:material)"
        ),
        args,
    ).one()
    sku = p.technical.get("code") or material.sku
    catalog = {
        row.supplier_id: dict(row._mapping)
        for row in conn.execute(
            text("""
        SELECT d.supplier_id,d.technical_status,d.evidence FROM procurement.discovery_candidates d
        JOIN procurement.authorizations a ON (a.organization_id,a.campaign_id)=(d.organization_id,d.campaign_id)
        WHERE (a.organization_id,a.campaign_id,a.revision)=(:o,:c,:rev)
          AND a.policy_version=3 AND d.revision=(a.parameters->>'discoveryRevision')::bigint
        """),
            args,
        )
    }
    history = {
        row["supplier_id"]: History.model_validate(row)
        for row in conn.execute(
            text("""
        SELECT DISTINCT ON (p.supplier_id) p.supplier_id,p.id,p.source,p.period_start,p.period_end,p.orders,
               p.defect_percent,p.on_time_percent
        FROM industrial.supplier_performance p JOIN industrial.campaign_suppliers s
          ON (s.organization_id,s.supplier_id)=(p.organization_id,p.supplier_id)
        WHERE (s.organization_id,s.campaign_id)=(:o,:c) AND p.orders>0 AND p.period_end<=:today
        ORDER BY p.supplier_id,p.period_end DESC,p.id
        """),
            {**args, "today": today},
        ).mappings()
    }
    reviews = {
        (row["conversation_id"], row["source_message"], row["offer_version"]): dict(row)
        for row in conn.execute(
            text("""
        SELECT DISTINCT ON (conversation_id,source_message,offer_version)
          id,conversation_id,source_message,offer_version,reviewed_values,reason
        FROM industrial.offer_reviews WHERE (organization_id,campaign_id,revision)=(:o,:c,:rev)
        ORDER BY conversation_id,source_message,offer_version,reviewed_at DESC,id DESC
        """),
            args,
        ).mappings()
    }
    offers = []
    for thread in (
        conversation_rows
        if conversation_rows is not None
        else threads(conn, org, campaign_id, campaign.revision)
    ):
        offer = _offer(
            thread,
            catalog.get(thread.supplier_id, {}),
            history.get(thread.supplier_id),
            reviews,
        )
        handoff = thread.review.reason if thread.review else thread.reason
        original_finance = offer.original_fields.get("declaredNet")
        if (
            original_finance
            and original_finance.status == "conflicting"
            and not offer.value("declaredNet")
        ):
            offer.unresolved.append("financial_conflict")
        if offer.version == 0 and offer.source_message:
            for key in ("unit", "priceUnit"):
                if offer.value(key) != material.unit:
                    offer.unresolved.append(key)
        evaluate(
            offer,
            quantity=p.quantity,
            deadline=p.deadline,
            today=today,
            sku=sku,
            certificate_required=bool(p.certificate),
            handoff=handoff
            or (
                "model_review" if offer.version == 0 and offer.source_message else None
            ),
        )
        if (
            offer.status == "eligible"
            and not offer.review_id
            and offer.supplier_total is not None
            and (offer.amounts is None or offer.amounts.total != offer.supplier_total)
        ):
            offer.unresolved.append("financial_conflict")
            offer.status = "review"
            offer.requirements.commercial = None
        offers.append(offer)
    ranked = rank(offers, profile)
    first = ranked[0] if ranked else None
    alternatives = [
        (offer.amounts.total, offer.supplier) for offer in ranked[1:] if offer.amounts
    ]
    alternative = min(alternatives, default=None)
    depletion = conn.scalar(
        text("""
        SELECT (result->>'out_date')::date FROM industrial.stock_forecasts
        WHERE (organization_id,id)=(:o,:material)
    """),
        args,
    )
    delivery = day(first.value("delivery")) if first else None
    provisional = bool(
        first
        and first.score_lower is not None
        and (
            campaign.status not in {"ready_for_evaluation", "completed"}
            or first.score_lower != first.score_upper
            or any(
                other.score_upper is not None and first.score_lower <= other.score_upper
                for other in ranked[1:]
            )
        )
    )
    row = (
        conn.execute(
            text("""
        SELECT id,approved_by,created_at,status,decision_snapshot->>'profile' AS profile,
               decision_snapshot->'selected' AS selected,quantity,total
        FROM industrial.purchase_drafts WHERE (organization_id,campaign_id)=(:o,:c)
    """),
            args,
        )
        .mappings()
        .one_or_none()
    )
    draft = Draft.model_validate(row) if row else None
    canonical = [
        campaign.version,
        campaign.revision,
        today.isoformat(),
        profile,
        [offer.model_dump(mode="json") for offer in offers],
    ]
    token = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, ensure_ascii=True).encode()
    ).hexdigest()
    return Decision(
        token=token,
        status=campaign.status,
        revision=campaign.revision,
        cursor=campaign.cursor,
        quantity=p.quantity,
        deadline=p.deadline,
        as_of=today,
        sku=sku,
        unit=material.unit,
        specification=p.specification,
        certificate=p.certificate,
        profile=profile,
        weights=WEIGHTS[profile],
        can_manage=campaign.canManage,
        offers=offers,
        ranked=[offer.id for offer in ranked],
        recommended=first.id if first else None,
        provisional=provisional,
        draft=draft,
        comparison=alternative[1] if alternative else None,
        cost_difference=first.amounts.total - alternative[0]
        if first and first.amounts and alternative
        else None,
        depletion_date=depletion,
        delivery_buffer_days=(depletion - delivery).days
        if depletion and delivery
        else None,
    )
