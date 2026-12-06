from datetime import datetime, timedelta, timezone
from hmac import compare_digest
from uuid import uuid4

from sqlalchemy import Boolean, Integer, String, create_engine, select, update
from sqlalchemy.dialects.sqlite import JSON, insert
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

from app.domain.documents import InvoiceDraft, confirm_invoice
from app.schemas.domain import AuditRecord, ConfirmedInvoice, InvoiceRecord, Offer

ISTANBUL = timezone(timedelta(hours=3))


class Base(DeclarativeBase):
    pass


class InvoiceRow(Base):
    __tablename__ = "invoices"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    draft: Mapped[dict] = mapped_column(JSON)
    record: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)


class OfferRow(Base):
    __tablename__ = "offers"

    opportunity_id: Mapped[str] = mapped_column(String, primary_key=True)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    record: Mapped[dict] = mapped_column(JSON)


class AuditRow(Base):
    __tablename__ = "audit"

    sequence: Mapped[int] = mapped_column(Integer, primary_key=True)
    record: Mapped[dict] = mapped_column(JSON)


class Database:
    def __init__(self, url: str) -> None:
        options = {"poolclass": StaticPool} if url.endswith(":memory:") else {}
        self.engine = create_engine(url, connect_args={"check_same_thread": False}, **options)
        self.sessions = sessionmaker(self.engine)

    def initialize(self) -> None:
        Base.metadata.create_all(self.engine)

    def store_draft(self, draft: InvoiceDraft) -> InvoiceDraft:
        with self.sessions.begin() as session:
            session.execute(
                insert(InvoiceRow)
                .values(id=draft.invoice.id, draft=draft.model_dump(mode="json"), confirmed=False)
                .on_conflict_do_nothing()
            )
            row = session.get(InvoiceRow, draft.invoice.id)
            assert row is not None
            stored = InvoiceDraft.model_validate(row.draft)
            if stored.workspace is None or stored.workspace != draft.workspace:
                raise PermissionError
            return stored

    def save_invoice(self, invoice: InvoiceRecord, workspace: str) -> ConfirmedInvoice:
        with self.sessions.begin() as session:
            row = session.get(InvoiceRow, invoice.id)
            owner = row.draft.get("workspace") if row is not None else None
            if not isinstance(owner, str) or not compare_digest(owner, workspace):
                raise PermissionError
            confirmed = confirm_invoice(InvoiceDraft.model_validate(row.draft), invoice)
            payload = confirmed.model_dump(mode="json")
            updated = session.execute(
                update(InvoiceRow)
                .where(InvoiceRow.id == invoice.id, InvoiceRow.confirmed.is_(False))
                .values(record=payload, confirmed=True)
            )
            if updated.rowcount:
                action = f"Fatura onayı · {confirmed.supplier}" if confirmed.supplier else "Fatura onayı"
                audit = self.audit_record(action, "Onaylanan fatura")
                session.add(AuditRow(record=audit.model_dump() | {"workspace": workspace}))
            elif session.get(InvoiceRow, invoice.id, populate_existing=True).record != payload:
                raise ValueError("Bu fatura daha önce farklı değerlerle kaydedildi.")
        return confirmed

    def confirmed_invoices(self, workspace: str | None) -> list[InvoiceDraft]:
        if not workspace:
            return []
        with self.sessions() as session:
            rows = session.scalars(select(InvoiceRow).where(
                InvoiceRow.confirmed.is_(True), InvoiceRow.draft["workspace"].as_string() == workspace,
            ))
            return [
                InvoiceDraft(
                    invoice=ConfirmedInvoice.model_validate(row.record),
                    scales=InvoiceDraft.model_validate(row.draft).scales,
                )
                for row in rows
            ]

    def offers(self, opportunity_id: str) -> list[Offer]:
        with self.sessions() as session:
            rows = session.scalars(
                select(OfferRow).where(OfferRow.opportunity_id == opportunity_id).order_by(OfferRow.id)
            )
            return [Offer.model_validate(row.record) for row in rows]

    def save_offer(self, opportunity_id: str, offer: Offer) -> None:
        with self.sessions.begin() as session:
            statement = insert(OfferRow).values(
                opportunity_id=opportunity_id, id=offer.id, record=offer.model_dump(mode="json")
            )
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=[OfferRow.opportunity_id, OfferRow.id],
                    set_={"record": statement.excluded.record},
                )
            )

    @staticmethod
    def audit_record(action: str, source: str, blocked: bool = False) -> AuditRecord:
        return AuditRecord(
            id=uuid4().hex,
            action=action,
            source=source,
            time=datetime.now(ISTANBUL).strftime("%d.%m %H:%M"),
            result="blocked" if blocked else "allowed",
        )

    def append_audit(self, action: str, source: str, blocked: bool = False, workspace: str | None = None) -> None:
        if not workspace:
            return
        with self.sessions.begin() as session:
            audit = self.audit_record(action, source, blocked)
            session.add(AuditRow(record=audit.model_dump() | {"workspace": workspace}))

    def audit_log(self, workspace: str | None) -> list[AuditRecord]:
        if not workspace:
            return []
        with self.sessions() as session:
            rows = session.scalars(
                select(AuditRow).where(AuditRow.record["workspace"].as_string() == workspace)
                .order_by(AuditRow.sequence.desc()).limit(50)
            )
            return [AuditRecord.model_validate({k: v for k, v in row.record.items() if k != "workspace"}) for row in rows]
