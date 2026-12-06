"""Provision a pilot organization from a file or a read-only ERP snapshot."""

import argparse
import os
from getpass import getpass
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from pydantic import Field, StringConstraints
from sqlalchemy import create_engine, insert, text, update
from sqlalchemy.exc import SQLAlchemyError

from app.industrial import tables as tbl
from app.industrial.contracts import SyncReport
from app.industrial.data_gateway import FileDataConnector, RestErpConnector, Source, save_erp_cursor
from app.industrial.erp_contract import BusinessDate, ERPBatch, Input, Key, Label, Positive, RejectedBatch
from app.industrial.smtp_imap import EMAIL
from app.industrial.erp_files import MAX_BYTES, ExcelCSVConnector
from app.industrial.ingestion import persist_batch
from app.industrial.store import now
from app.industrial.sync import save_status


class Request(Input):
    material_id: Key
    quantity: Positive
    deadline: BusinessDate
    destination: Label
    certificate: Annotated[Label, Field(max_length=80)]
    supplier_ids: Annotated[list[Key], Field(min_length=1, max_length=30)]


class Pilot(Input):
    slug: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,49}$")]
    name: Label
    location: Label
    username: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._@-]{2,79}$")]
    display_name: Annotated[Label, Field(max_length=100)]
    request: Request
    opportunity: Request | None = None
    verified_supplier_emails: dict[Key, str] = Field(default_factory=dict)


def onboard(owner_url: str, pilot: Pilot, batch: ERPBatch, password: str,
            *, source: Source = "excel_csv", cursor: str | None = None):
    if not 16 <= len(password.encode()) <= 72:
        raise ValueError("Parola 16–72 bayt olmalı.")
    if source == "erp_live" and not cursor:
        raise ValueError("ERP başlangıç konumu eksik.")
    available = {supplier.id for supplier in batch.suppliers}
    as_of = max(row.as_of for row in batch.inventory)
    lanes = [("search", pilot.request)]
    if pilot.opportunity:
        if len(pilot.opportunity.supplier_ids) != 2 or not set(pilot.opportunity.supplier_ids) <= set(pilot.verified_supplier_emails):
            raise ValueError("Alım fırsatı için doğrulanmış iki farklı aday gerekli.")
        lanes.append(("opportunity", pilot.opportunity))
    for _, request in lanes:
        supplier_ids = set(request.supplier_ids)
        material = next((row for row in batch.materials if row.id == request.material_id), None)
        if (len(supplier_ids) != len(request.supplier_ids) or not supplier_ids <= available
            or material is None or not any(row.id == request.material_id for row in batch.inventory)):
            raise ValueError("Talebin malzemesi, stok bakiyesi ve seçilen tedarikçileri dosyada bulunmalı.")
        if request.deadline < as_of or (material.unit == "adet" and request.quantity % 1):
            raise ValueError("Talep miktarını ve termin tarihini kontrol edin.")
    if not set(pilot.verified_supplier_emails) <= available or any(
        len(email) > 254 or not EMAIL.fullmatch(email) for email in pilot.verified_supplier_emails.values()
    ):
        raise ValueError("Doğrulanmış tedarikçi adreslerini kontrol edin.")
    org_id, user_id = uuid4(), uuid4()
    timestamp = now()
    org = dict(id=org_id, slug=pilot.slug, name=pilot.name, location=pilot.location,
               as_of=as_of, revision=0, dataset="live", updated_at=timestamp)
    engine = create_engine(owner_url, hide_parameters=True)
    try:
        with engine.begin() as conn:
            conn.execute(insert(tbl.organizations).values(**org))
            secret = conn.scalar(
                text("SELECT industrial.crypt(:password, industrial.gen_salt('bf', 12))"),
                {"password": password},
            )
            conn.execute(insert(tbl.users).values(
                id=user_id, username=pilot.username, name=pilot.display_name,
                password_hash=secret, active=True, demo=False,
            ))
            conn.execute(insert(tbl.memberships).values(
                user_id=user_id, organization_id=org_id, role="planner", active=True,
            ))
            changes = persist_batch(conn, org, batch, source)
            for supplier_id, email in pilot.verified_supplier_emails.items():
                conn.execute(text("""
                    INSERT INTO industrial.live_mail_contacts(organization_id,id,email,verified_at)
                    VALUES(:org,:supplier,:address,:at)
                    """), {"org": org_id, "supplier": supplier_id, "address": email.lower(), "at": timestamp})
            save_status(conn, org_id, source, SyncReport(changes=changes))
            if source == "erp_live":
                save_erp_cursor(conn, org_id, cursor)
            for lane, request in lanes:
                save_request(conn, org_id, request, lane)
            conn.execute(update(tbl.organizations).where(tbl.organizations.c.id == org_id).values(revision=1))
        return org_id
    finally:
        engine.dispose()


def save_request(conn, org_id, request: Request, lane: str = "search"):
    identifier = str(uuid4())
    timestamp = now()
    conn.execute(insert(tbl.purchase_requests).values(
        organization_id=org_id, id=identifier, material_id=request.material_id,
        quantity=request.quantity, deadline=request.deadline, destination=request.destination,
        required_certificate=request.certificate, created_at=timestamp,
    ))
    conn.execute(insert(tbl.rfq_campaigns).values(
        organization_id=org_id, id=identifier, request_id=identifier,
        status="draft", created_at=timestamp, lane=lane,
    ))
    conn.execute(insert(tbl.campaign_suppliers), [
        dict(organization_id=org_id, id=f"{identifier}:{index}", campaign_id=identifier, supplier_id=supplier)
        for index, supplier in enumerate(request.supplier_ids, 1)
    ])
    return identifier


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--file", type=Path)
    sources.add_argument("--erp", action="store_true")
    args = parser.parse_args()
    owner_url = os.environ.get("PUSULA_PILOT_OWNER_DATABASE_URL")
    if not owner_url:
        parser.error("PUSULA_PILOT_OWNER_DATABASE_URL gerekli.")
    try:
        if args.manifest.stat().st_size > MAX_BYTES:
            raise ValueError("File too large")
        pilot = Pilot.model_validate_json(args.manifest.read_bytes())
        if args.erp:
            url = os.environ.get("INDUSTRIAL_ERP_URL")
            token = os.environ.get("INDUSTRIAL_ERP_TOKEN")
            if not url or not token:
                parser.error("INDUSTRIAL_ERP_URL ve INDUSTRIAL_ERP_TOKEN gerekli.")
            connector = RestErpConnector(url, token)
        else:
            kind = args.file.suffix.lower().removeprefix(".")
            if kind not in ("csv", "xlsx") or args.file.stat().st_size > MAX_BYTES:
                raise ValueError("Invalid import file")
            connector = FileDataConnector(ExcelCSVConnector(kind, args.file.read_bytes()))
        snapshot = connector.fetch(None)
        if args.erp:
            print("ERP başlangıç aktarımı " + ", ".join(
                f"{name}={len(records)}" for name, records in snapshot.batch.model_dump().items() if records
            ))
            if input("Kurulumu onaylamak için EVET yazın: ").strip() != "EVET":
                return 1
        password = getpass("İlk planlamacı parolası: ")
        identifier = onboard(owner_url, pilot, snapshot.batch, password,
                             source=connector.source, cursor=snapshot.next_cursor)
    except OSError:
        print("Kurulum dosyaları okunamadı. Dosya yollarını ve okuma izinlerini kontrol edin.")
        return 1
    except EOFError:
        print("Hesap açılışı için parola girilmesi gerekiyor.")
        return 1
    except SQLAlchemyError:
        print("Veritabanı kurulumu doğrulanamadı. Bağlantıyı, uygulanmış geçişleri ve hesabın benzersizliğini kontrol edin.")
        return 1
    except (ValueError, RejectedBatch):
        print("Manifest veya veri paketi doğrulanamadı. Alanları, talep tarihini ve kaynak kayıtlarını kontrol edin.")
        return 1
    print(f"Canlı organizasyon oluşturuldu: {identifier}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
