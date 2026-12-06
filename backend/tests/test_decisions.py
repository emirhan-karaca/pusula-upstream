from datetime import date
from decimal import Decimal
from uuid import uuid4

from test_supplier_outreach import case, drain, open_campaign, pytestmark  # noqa: F401

from app.industrial.decision_engine import Amounts, History, Offer, rank


def test_strategy_switch_can_change_the_recommendation():
    history = History(
        id="erp-sample",
        source="erp",
        period_start=date(2026, 1, 1),
        period_end=date(2026, 6, 30),
        orders=20,
        defect_percent=Decimal("1.25"),
        on_time_percent=Decimal(99),
    )

    def example(name: str, price: int, lead: int, terms: int) -> Offer:
        amount = Decimal(price)
        return Offer(
            id=name,
            supplier_id=name,
            supplier=name,
            source_message="proof",
            version=1,
            status="eligible",
            amounts=Amounts(
                quantity=1,
                unit_price=amount,
                list_subtotal=amount,
                discount=0,
                subtotal=amount,
                freight=0,
                taxable=amount,
                vat_rate=0,
                tax=0,
                total=amount,
            ),
            lead_days=lead,
            payment_days=Decimal(terms),
            deposit_percent=Decimal(0),
            history=history,
        )

    offers = [
        example("lowest-cost", 70, 8, 10),
        example("fastest", 98, 0, 20),
        example("longest-credit", 110, 5, 90),
    ]
    assert [
        rank(offers, strategy)[0].id for strategy in ("cost", "urgent", "cash")
    ] == [
        "lowest-cost",
        "fastest",
        "longest-credit",
    ]


def test_outreach_through_review_and_bound_draft(case):  # noqa: F811
    path = case.path + "/decision"
    assert case.web.get(path).json()["ranked"] == []
    assert drain(open_campaign(case, ["A", "B", "C", "s6", "s8", "s9", "s14"])) > 0
    view = case.web.get(path).json()
    assert view["status"] == "ready_for_evaluation"
    offers = {offer["supplier_id"]: offer for offer in view["offers"]}
    assert {"A", "C"} <= {
        offer["supplier_id"]
        for offer in offers.values()
        if offer["status"] == "eligible"
    }
    assert (
        offers["B"]["status"] == "review" and "technical" in offers["B"]["unresolved"]
    )
    assert {key: offers[key]["status"] for key in ("s6", "s8", "s9", "s14")} == {
        "s6": "excluded",
        "s8": "excluded",
        "s9": "excluded",
        "s14": "review",
    }
    proof = offers["A"]["fields"]["unitPrice"]
    assert proof["source_type"] == "image"
    assert case.web.get(case.path + "/media/" + proof["message_id"]).content.startswith(
        b"\x89PNG"
    )
    other = case.browser("atlas")
    assert other.get(path).status_code == 404
    operations = case.path + "/operations"
    cards = case.web.get(operations).json()
    assert cards["scope"] == "outreach" and len(cards["conversations"]) == 7
    assert other.get(operations).status_code == 404
    review_record = next(
        row for row in cards["conversations"] if row["supplier_id"] == "s14"
    )
    resolve = case.path + "/reviews/" + review_record["id"] + "/resolve"
    takeover = {
        "expectedVersion": cards["campaign"]["version"],
        "resolution": "taken_over",
    }
    receipt = {"Idempotency-Key": str(uuid4())}
    assert other.post(resolve, headers=receipt, json=takeover).status_code == 404
    assert case.web.post(resolve, headers=receipt, json=takeover).status_code == 200
    assert case.web.post(resolve, headers=receipt, json=takeover).status_code == 200
    refreshed = case.web.get(operations).json()
    updated = next(
        row for row in refreshed["conversations"] if row["supplier_id"] == "s14"
    )
    assert updated["review"]["resolution"] == "taken_over"
    assert case.owner.execute(
        "SELECT count(*) FROM procurement.events WHERE campaign_id=%s AND kind='review.taken_over'",
        (case.id,),
    ).fetchone()[0] == 1
    view = case.web.get(path).json()
    headers = {"Idempotency-Key": str(uuid4())}
    reject = {
        "offer": offers["s9"]["id"],
        "profile": "cost",
        "token": view["token"],
        "confirmed": True,
    }
    assert (
        case.web.post(path + "/draft", headers=headers, json=reject).status_code == 409
    )
    picked = offers["C"]
    approval = {
        "offer": picked["id"],
        "profile": "cost",
        "token": view["token"],
        "confirmed": True,
    }
    viewer = case.browser("demirtas-viewer")
    assert (
        viewer.post(path + "/draft", headers=headers, json=approval).status_code == 403
    )

    review = {
        **approval,
        "edits": {"paymentDays": picked["fields"]["paymentDays"]["value"]},
        "reason": "Ödeme vadesi kaynak mesaj üzerinden teyit edildi.",
    }
    reviewed = case.web.post(
        path + "/review", headers={"Idempotency-Key": str(uuid4())}, json=review
    )
    assert reviewed.status_code == 200, reviewed.text
    next_view = reviewed.json()
    new_offer = next(
        offer for offer in next_view["offers"] if offer["id"] == picked["id"]
    )
    assert new_offer["fields"]["paymentDays"]["status"] == "human_reviewed"
    assert (
        new_offer["original_fields"]["paymentDays"] == picked["fields"]["paymentDays"]
    )
    assert (
        case.web.post(path + "/draft", headers=headers, json=approval).status_code
        == 409
    )
    approval["token"] = next_view["token"]
    draft_response = case.web.post(path + "/draft", headers=headers, json=approval)
    assert draft_response.status_code == 200, draft_response.text
    draft = draft_response.json()["draft"]
    assert draft["status"] == "draft" and draft["selected"]["id"] == picked["id"]
    assert Decimal(draft["total"]) == Decimal(picked["amounts"]["total"])
    assert (
        case.web.post(path + "/draft", headers=headers, json=approval).json()["draft"][
            "id"
        ]
        == draft["id"]
    )
    assert case.owner.execute(
        "SELECT status,count(*) FROM industrial.purchase_drafts WHERE campaign_id=%s GROUP BY status",
        (case.id,),
    ).fetchall() == [("draft", 1)]
    assert case.owner.execute(
        "SELECT kind FROM procurement.events WHERE campaign_id=%s AND kind IN ('purchase.draft_created','decision.offer_reviewed') ORDER BY id",
        (case.id,),
    ).fetchall() == [("decision.offer_reviewed",), ("purchase.draft_created",)]
