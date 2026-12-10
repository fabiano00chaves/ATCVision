from __future__ import annotations

import io
from datetime import datetime
from typing import List, Tuple

import pymupdf as fitz
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.db.models import Occurrence, OccurrenceComment, PdfDocument
from tests.conftest import TestSessionLocal


def _build_sap_pdf_bytes(
    *,
    period_start: str = "08.12.2026 06:00:00",
    period_end: str = "09.12.2026 05:59:59",
    records: List[Tuple[str, str, str, str, int]],
    blank_text: bool = False,
) -> bytes:
    """Builds a real PDF byte buffer containing N SAP PM occurrences (or 0 if blank_text=True)."""
    doc = fitz.open()
    pg = doc.new_page(width=595, height=842)
    pg.insert_text((42, 24), f"ArcelorMittal  09.12.2026 06:05:00", fontsize=8.5)
    pg.insert_text((42, 36), f"Relatório de turno :  Data : {period_start} - {period_end}", fontsize=8.5)

    if blank_text or not records:
        pg.insert_text((42, 60), "Documento sem registros operacionais no período.", fontsize=8.5)
    else:
        y = 58.0
        for nota, ordem, titulo, pf, conf_min in records:
            if y > 690:
                pg = doc.new_page(width=595, height=842)
                y = 42.0
            pg.insert_text((42, y), f"Manut.Corr.-Mau func {nota} {titulo}", fontsize=8.5)
            pg.insert_text((42, y + 12), f"Manutenção Corr. - {ordem} {titulo}", fontsize=8.5)
            pg.insert_text((42, y + 24), "Ordem Planejada Ordem Confirmada", fontsize=8.5)
            pg.insert_text((42, y + 36), "Data da abertura: 08.12.2026  Grupo de planejamento : 058 / AT00", fontsize=8.5)
            pg.insert_text((42, y + 48), "Creation Time : 10:15:00  Reportado por : STGEET01", fontsize=8.5)
            pg.insert_text((42, y + 60), f"Posição funcional : {pf}", fontsize=8.5)
            pg.insert_text((42, y + 72), "Confirmações", fontsize=8.5)
            pg.insert_text(
                (42, y + 84),
                f"08.12.2026 11:00:00 TURNO ELET ACIA 50019041 TECNICO UPLOAD {conf_min} MIN",
                fontsize=8.5,
            )
            y += 108.0

    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


@pytest.mark.asyncio
async def test_upload_alerts_zero_low_records_and_exact_duplicate(client: AsyncClient):
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
        headers={"X-ATC-Client": "web"},
    )
    assert login_resp.status_code == 200
    cookies = login_resp.cookies
    headers = {"X-ATC-Client": "web"}

    # 1. PDF with 0 records -> zero_records warning
    zero_bytes = _build_sap_pdf_bytes(records=[], blank_text=True)
    r_zero = await client.post(
        "/api/v1/documents/upload",
        data={"conflict_mode": "ask"},
        files=[("files", ("zero_records_alert.pdf", zero_bytes, "application/pdf"))],
        cookies=cookies,
        headers=headers,
    )
    assert r_zero.status_code == 200
    it_zero = r_zero.json()["results"][0]
    assert it_zero["status"] == "created"
    assert it_zero["occurrences_extracted"] == 0
    assert it_zero["alert_level"] == "warning"
    assert "zero_records" in it_zero["alert_codes"]
    assert any("Nenhum registro SAP PM" in a for a in it_zero["alerts"])

    # 2. PDF with 3 records (< 10) -> low_records warning
    low_records = [
        (f"90000591000{i}", f"90004091000{i}", f"TESTE LOW REC {i}", "BT-ST-SLM1-01-02-01", 60)
        for i in range(1, 4)
    ]
    low_bytes = _build_sap_pdf_bytes(
        period_start="07.12.2026 06:00:00",
        period_end="08.12.2026 05:59:59",
        records=low_records,
    )
    r_low = await client.post(
        "/api/v1/documents/upload",
        data={"conflict_mode": "ask"},
        files=[("files", ("low_records_alert.pdf", low_bytes, "application/pdf"))],
        cookies=cookies,
        headers=headers,
    )
    assert r_low.status_code == 200
    it_low = r_low.json()["results"][0]
    assert it_low["status"] == "created"
    assert it_low["occurrences_extracted"] == 3
    assert it_low["alert_level"] == "warning"
    assert "low_records" in it_low["alert_codes"]
    assert any("apenas 3 registro(s) (< 10)" in a for a in it_low["alerts"])

    # 3. Exact SHA-256 duplicate -> duplicate + duplicate_of populated
    r_dup = await client.post(
        "/api/v1/documents/upload",
        data={"conflict_mode": "ask"},
        files=[("files", ("low_records_copy.pdf", low_bytes, "application/pdf"))],
        cookies=cookies,
        headers=headers,
    )
    assert r_dup.status_code == 200
    it_dup = r_dup.json()["results"][0]
    assert it_dup["status"] == "duplicate"
    assert it_dup["alert_level"] == "warning"
    assert "exact_duplicate" in it_dup["alert_codes"]
    assert it_dup["duplicate_of"] is not None
    assert it_dup["duplicate_of"]["filename"] == "low_records_alert.pdf"
    assert it_dup["duplicate_of"]["occurrences_count"] == 3


@pytest.mark.asyncio
async def test_upload_conflict_detection_and_resolution_keep_old_keep_new_merge(client: AsyncClient):
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
        headers={"X-ATC-Client": "web"},
    )
    assert login_resp.status_code == 200
    cookies = login_resp.cookies
    headers = {"X-ATC-Client": "web"}

    # Upload initial full 10-record PDF (clean "none" alert level)
    base_records = [
        (f"9000059200{i:02d}", f"9000409200{i:02d}", f"FALHA BASE {i}", "BT-ST-BOF1-01-02-01", 60)
        for i in range(1, 11)
    ]
    v1_bytes = _build_sap_pdf_bytes(
        period_start="09.12.2026 06:00:00",
        period_end="10.12.2026 05:59:59",
        records=base_records,
    )
    r_v1 = await client.post(
        "/api/v1/documents/upload",
        data={"conflict_mode": "ask"},
        files=[("files", ("turno_conflict_test.pdf", v1_bytes, "application/pdf"))],
        cookies=cookies,
        headers=headers,
    )
    assert r_v1.status_code == 200
    it_v1 = r_v1.json()["results"][0]
    assert it_v1["status"] == "created"
    assert it_v1["occurrences_extracted"] == 10
    assert it_v1["alert_level"] == "none"
    v1_doc_id = it_v1["document"]["id"]

    # Add human ATC annotations & comment to record #1 before conflict replacement
    async with TestSessionLocal() as db:
        occ_res = await db.execute(
            select(Occurrence).where(Occurrence.unique_sap_key == "900040920001")
        )
        occ1 = occ_res.scalar_one()
        occ1.flag_analisar = True
        occ1.flag_relevante = True
        occ1.flag_destaque_reuniao = True
        occ1.status_atc = "EM_ANALISE"
        occ1.prioridade_atc = "CRITICA"
        occ1.tags_customizadas = ["prioritario", "revisar"]
        occ1.jump_status = "RETIRADO"
        occ1.jump_retirado_em = datetime(2026, 12, 9, 14, 0, 0)
        db.add(
            OccurrenceComment(
                occurrence_id=occ1.id,
                author_name="Eng. Auditor",
                comment_text="Parecer ATC preservado na substituição.",
                is_action_item=True,
            )
        )
        await db.commit()

    # Build v2 with SAME filename & period, changed record #1 (titulo + 180 MIN), removed #10, added #11
    v2_records = [
        ("900005920001", "900040920001", "FALHA BASE 1 CORRIGIDA", "BT-ST-BOF1-01-02-01", 180),
        *base_records[1:9],
        ("900005920011", "900040920011", "NOVA OCORRENCIA 11", "BT-ST-BOF1-01-02-01", 90),
    ]
    v2_bytes = _build_sap_pdf_bytes(
        period_start="09.12.2026 06:00:00",
        period_end="10.12.2026 05:59:59",
        records=v2_records,
    )

    # A) Upload v2 -> returns conflict without altering DB
    r_conf = await client.post(
        "/api/v1/documents/upload",
        data={"conflict_mode": "ask"},
        files=[("files", ("turno_conflict_test.pdf", v2_bytes, "application/pdf"))],
        cookies=cookies,
        headers=headers,
    )
    assert r_conf.status_code == 200
    it_conf = r_conf.json()["results"][0]
    assert it_conf["status"] == "conflict"
    assert it_conf["alert_level"] == "warning"
    assert "data_conflict" in it_conf["alert_codes"]
    conf_data = it_conf["conflict"]
    assert conf_data is not None
    assert conf_data["existing_documents"][0]["document_id"] == v1_doc_id
    assert conf_data["diff_summary"]["added_count"] == 1
    assert conf_data["diff_summary"]["changed_count"] == 1
    assert conf_data["diff_summary"]["only_in_old_count"] == 1
    changed_item = conf_data["diff_summary"]["changed_items"][0]
    assert changed_item["unique_sap_key"] == "900040920001"
    changed_field_names = {ch["field"] for ch in changed_item["changed_fields"]}
    assert {"titulo", "hh_total_minutos"}.issubset(changed_field_names)

    # Path-traversal rejection on resolve-conflict
    r_bad_pid = await client.post(
        "/api/v1/documents/resolve-conflict",
        json={"pending_id": "../evil", "decision": "keep_old"},
        cookies=cookies,
        headers=headers,
    )
    assert r_bad_pid.status_code == 400

    # B) Resolve with keep_old -> discarded, DB unchanged (900040920011 NOT present)
    r_keep_old = await client.post(
        "/api/v1/documents/resolve-conflict",
        json={"pending_id": conf_data["pending_id"], "decision": "keep_old"},
        cookies=cookies,
        headers=headers,
    )
    assert r_keep_old.status_code == 200
    assert r_keep_old.json()["status"] == "discarded"
    async with TestSessionLocal() as db:
        assert (
            await db.execute(select(Occurrence).where(Occurrence.unique_sap_key == "900040920011"))
        ).scalar_one_or_none() is None

    # C) Upload v2 again and resolve with keep_new -> replaces v1, preserves ATC flags & comments!
    r_conf2 = await client.post(
        "/api/v1/documents/upload",
        data={"conflict_mode": "ask"},
        files=[("files", ("turno_conflict_test.pdf", v2_bytes, "application/pdf"))],
        cookies=cookies,
        headers=headers,
    )
    pending_2 = r_conf2.json()["results"][0]["conflict"]["pending_id"]

    r_keep_new = await client.post(
        "/api/v1/documents/resolve-conflict",
        json={"pending_id": pending_2, "decision": "keep_new"},
        cookies=cookies,
        headers=headers,
    )
    assert r_keep_new.status_code == 200
    res_new = r_keep_new.json()
    assert res_new["status"] == "created"
    assert res_new["occurrences_extracted"] == 10
    v2_doc_id = res_new["document"]["id"]
    assert v2_doc_id != v1_doc_id

    async with TestSessionLocal() as db:
        # Old document removed, exclusive #10 removed, new #11 created
        assert (await db.execute(select(PdfDocument).where(PdfDocument.id == v1_doc_id))).scalar_one_or_none() is None
        assert (await db.execute(select(Occurrence).where(Occurrence.unique_sap_key == "900040920010"))).scalar_one_or_none() is None
        assert (await db.execute(select(Occurrence).where(Occurrence.unique_sap_key == "900040920011"))).scalar_one_or_none() is not None

        # Check updated SAP data + preserved ATC data on 900040920001
        occ1_new = (
            await db.execute(
                select(Occurrence)
                .options(selectinload(Occurrence.comments))
                .where(Occurrence.unique_sap_key == "900040920001")
            )
        ).scalar_one()
        assert occ1_new.titulo == "FALHA BASE 1 CORRIGIDA"
        assert occ1_new.hh_total_minutos == 180
        assert occ1_new.flag_analisar is True
        assert occ1_new.flag_relevante is True
        assert occ1_new.flag_destaque_reuniao is True
        assert occ1_new.status_atc == "EM_ANALISE"
        assert occ1_new.prioridade_atc == "CRITICA"
        assert "prioritario" in occ1_new.tags_customizadas
        assert occ1_new.jump_status == "RETIRADO"
        assert len(occ1_new.comments) == 1
        assert "Parecer ATC preservado" in occ1_new.comments[0].comment_text

    # D) Upload v3 (new occurrence #12 + same filename) -> resolve with merge -> keeps v2 AND v3!
    v3_bytes = _build_sap_pdf_bytes(
        period_start="09.12.2026 06:00:00",
        period_end="10.12.2026 05:59:59",
        records=[
            *v2_records[:9],
            ("900005920012", "900040920012", "OCORRENCIA MERGE 12", "BT-ST-BOF1-01-02-01", 45),
        ],
    )
    r_conf3 = await client.post(
        "/api/v1/documents/upload",
        data={"conflict_mode": "ask"},
        files=[("files", ("turno_conflict_test.pdf", v3_bytes, "application/pdf"))],
        cookies=cookies,
        headers=headers,
    )
    assert r_conf3.json()["results"][0]["status"] == "conflict"
    pending_3 = r_conf3.json()["results"][0]["conflict"]["pending_id"]

    r_merge = await client.post(
        "/api/v1/documents/resolve-conflict",
        json={"pending_id": pending_3, "decision": "merge"},
        cookies=cookies,
        headers=headers,
    )
    assert r_merge.status_code == 200
    assert r_merge.json()["status"] == "created"
    v3_doc_id = r_merge.json()["document"]["id"]
    async with TestSessionLocal() as db:
        assert (await db.execute(select(PdfDocument).where(PdfDocument.id == v2_doc_id))).scalar_one_or_none() is not None
        assert (await db.execute(select(PdfDocument).where(PdfDocument.id == v3_doc_id))).scalar_one_or_none() is not None
        assert (await db.execute(select(Occurrence).where(Occurrence.unique_sap_key == "900040920012"))).scalar_one_or_none() is not None
