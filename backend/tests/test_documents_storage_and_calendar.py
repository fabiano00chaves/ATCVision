from __future__ import annotations

import shutil
import tempfile
from collections import namedtuple
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import settings
from app.db.models import Occurrence, OccurrencePdfMapping, PdfDocument
from tests.conftest import TestSessionLocal


_DiskUsage = namedtuple("_DiskUsage", ["total", "used", "free"])


@pytest.mark.asyncio
async def test_storage_diagnostics_quota_thresholds_and_zero_auto_deletion(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
        headers={"X-ATC-Client": "web"},
    )
    assert login_resp.status_code == 200
    cookies = login_resp.cookies
    headers = {"X-ATC-Client": "web"}

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        orig_file = tmp_path / "orig_doc.pdf"
        ocr_file = tmp_path / "ocr_doc.pdf"
        orig_bytes = b"%PDF-1.4\n" + (b"A" * 600_000)
        ocr_bytes = b"%PDF-1.4\n" + (b"B" * 400_000)
        orig_file.write_bytes(orig_bytes)
        ocr_file.write_bytes(ocr_bytes)

        async with TestSessionLocal() as db:
            doc_active = PdfDocument(
                filename="doc_ativo.pdf",
                file_hash_sha256="hash_active_diag_001",
                storage_path=str(orig_file),
                ocr_storage_path=str(ocr_file),
                page_count=5,
                ocr_applied=True,
                report_period_start=datetime(2026, 12, 1, 6, 0),
            )
            doc_purged = PdfDocument(
                filename="doc_expurgado.pdf",
                file_hash_sha256="hash_purged_diag_002",
                storage_path=str(tmp_path / "missing_purged.pdf"),
                ocr_storage_path=None,
                page_count=2,
                ocr_applied=False,
                report_period_start=datetime(2026, 11, 20, 6, 0),
            )
            db.add_all([doc_active, doc_purged])
            await db.commit()

        # 1. Invalid threshold validation on PUT /settings (critical <= warning)
        r_bad = await client.put(
            "/api/v1/settings",
            json={"storage_warning_pct": 85, "storage_critical_pct": 80},
            cookies=cookies,
            headers=headers,
        )
        assert r_bad.status_code == 422

        # 2. Unreadable host disk + no quota -> health_status == "unknown", disk_readable == False
        def _raise_disk_err(_path):
            raise OSError("LXC statvfs restricted")

        monkeypatch.setattr(shutil, "disk_usage", _raise_disk_err)

        r_unknown = await client.get("/api/v1/documents/stats", cookies=cookies)
        assert r_unknown.status_code == 200
        d_unknown = r_unknown.json()
        assert d_unknown["total_documents"] >= 2
        assert d_unknown["total_with_binary_documents"] >= 1
        assert d_unknown["total_purged_documents"] >= 1
        assert d_unknown["original_storage_bytes"] == len(orig_bytes)
        assert d_unknown["ocr_storage_bytes"] == len(ocr_bytes)
        assert d_unknown["total_storage_bytes"] == len(orig_bytes) + len(ocr_bytes)
        assert d_unknown["disk_readable"] is False
        assert d_unknown["capacity_source"] == "unknown"
        assert d_unknown["health_status"] == "unknown"
        assert d_unknown["diagnostic_message"]

        # 3. Host disk readable -> warning/critical thresholds evaluated from disk_usage
        monkeypatch.setattr(
            shutil,
            "disk_usage",
            lambda _p: _DiskUsage(total=1000 * 1024 * 1024, used=820 * 1024 * 1024, free=180 * 1024 * 1024),
        )
        r_host_warn = await client.get("/api/v1/documents/stats", cookies=cookies)
        assert r_host_warn.status_code == 200
        d_hw = r_host_warn.json()
        assert d_hw["disk_readable"] is True
        assert d_hw["capacity_source"] == "host_disk"
        assert d_hw["used_percent"] == pytest.approx(82.0, abs=0.2)
        assert d_hw["health_status"] == "warning"

        # 4. Configured storage_quota_mb overrides unreadable disk -> warning & critical (NEVER auto-deletes!)
        monkeypatch.setattr(shutil, "disk_usage", _raise_disk_err)

        # ~1,000,000 bytes PDFs; with 1 MB quota (1,048,576 bytes) -> ~95.4%+ => critical (>= 90%)
        r_set_crit = await client.put(
            "/api/v1/settings",
            json={
                "storage_quota_mb": 1,
                "storage_warning_pct": 75,
                "storage_critical_pct": 90,
            },
            cookies=cookies,
            headers=headers,
        )
        assert r_set_crit.status_code == 200
        assert r_set_crit.json()["storage_quota_mb"] == 1

        r_quota_crit = await client.get("/api/v1/documents/stats", cookies=cookies)
        assert r_quota_crit.status_code == 200
        d_qc = r_quota_crit.json()
        assert d_qc["disk_readable"] is False
        assert d_qc["capacity_source"] == "configured_quota"
        assert d_qc["effective_capacity_bytes"] == 1 * 1024 * 1024
        assert d_qc["used_percent"] is not None and d_qc["used_percent"] >= 90.0
        assert d_qc["health_status"] == "critical"
        assert d_qc["diagnostic_message"] and "Limpeza Inteligente" in d_qc["diagnostic_message"]

        # Confirm ZERO auto-deletion of stored binaries or DB documents
        assert orig_file.exists() and ocr_file.exists()
        async with TestSessionLocal() as db:
            rem_docs = (await db.execute(select(PdfDocument))).scalars().all()
            assert len(rem_docs) >= 2

        # With 50 MB quota -> healthy "ok"
        r_set_ok = await client.put(
            "/api/v1/settings",
            json={
                "storage_quota_mb": 50,
                "storage_warning_pct": 75,
                "storage_critical_pct": 90,
            },
            cookies=cookies,
            headers=headers,
        )
        assert r_set_ok.status_code == 200
        r_quota_ok = await client.get("/api/v1/documents/stats", cookies=cookies)
        assert r_quota_ok.status_code == 200
        assert r_quota_ok.json()["health_status"] == "ok"


@pytest.mark.asyncio
async def test_documents_annual_calendar_all_four_day_states(client: AsyncClient):
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
        headers={"X-ATC-Client": "web"},
    )
    assert login_resp.status_code == 200
    cookies = login_resp.cookies

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        bin_complete = tmp_path / "complete_2025.pdf"
        bin_pdf_only = tmp_path / "pdf_only_2025.pdf"
        bin_complete.write_bytes(b"%PDF-1.4\nCOMPLETE")
        bin_pdf_only.write_bytes(b"%PDF-1.4\nEMPTY_PDF")

        async with TestSessionLocal() as db:
            # Day 2025-05-10: COMPLETE (stored PDF binary + 2 occurrences)
            doc_comp = PdfDocument(
                filename="sap_2025_05_10.pdf",
                file_hash_sha256="cal_hash_complete_2025",
                storage_path=str(bin_complete),
                page_count=3,
                report_period_start=datetime(2025, 5, 10, 6, 0),
                emitted_at=datetime(2025, 5, 11, 6, 0),
            )
            # Day 2025-05-12: RECORDS_WITHOUT_PDF (purged PDF + occurrence)
            doc_purged = PdfDocument(
                filename="sap_2025_05_12_purged.pdf",
                file_hash_sha256="cal_hash_purged_2025",
                storage_path=str(tmp_path / "already_purged.pdf"),
                page_count=2,
                report_period_start=datetime(2025, 5, 12, 6, 0),
            )
            # Day 2025-05-14: PDF_WITHOUT_RECORDS (stored PDF binary with 0 occurrences)
            doc_pdf_only = PdfDocument(
                filename="sap_2025_05_14_empty.pdf",
                file_hash_sha256="cal_hash_pdf_only_2025",
                storage_path=str(bin_pdf_only),
                page_count=1,
                report_period_start=datetime(2025, 5, 14, 6, 0),
            )
            db.add_all([doc_comp, doc_purged, doc_pdf_only])
            await db.flush()

            occ1 = Occurrence(
                unique_sap_key="CAL-2025-01",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="940000000001",
                titulo="CAL COMP 1",
                data_abertura=date(2025, 5, 10),
                abertura_timestamp=datetime(2025, 5, 10, 8, 0),
            )
            occ2 = Occurrence(
                unique_sap_key="CAL-2025-02",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="940000000002",
                titulo="CAL COMP 2",
                data_abertura=date(2025, 5, 10),
                abertura_timestamp=datetime(2025, 5, 10, 14, 0),
            )
            occ_purged = Occurrence(
                unique_sap_key="CAL-2025-03",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="940000000003",
                titulo="CAL PURGED PDF OCC",
                data_abertura=date(2025, 5, 12),
                abertura_timestamp=datetime(2025, 5, 12, 9, 0),
            )
            # Day 2025-05-15: RECORDS_WITHOUT_PDF (orphan occurrence with 0 PDFs)
            occ_orphan = Occurrence(
                unique_sap_key="CAL-2025-04",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="940000000004",
                titulo="CAL ORPHAN NO PDF",
                data_abertura=date(2025, 5, 15),
                abertura_timestamp=datetime(2025, 5, 15, 11, 0),
            )
            db.add_all([occ1, occ2, occ_purged, occ_orphan])
            await db.flush()

            db.add_all(
                [
                    OccurrencePdfMapping(occurrence_id=occ1.id, pdf_document_id=doc_comp.id, start_page=1, end_page=1),
                    OccurrencePdfMapping(occurrence_id=occ2.id, pdf_document_id=doc_comp.id, start_page=2, end_page=2),
                    OccurrencePdfMapping(
                        occurrence_id=occ_purged.id, pdf_document_id=doc_purged.id, start_page=1, end_page=1
                    ),
                ]
            )
            await db.commit()

        r_cal = await client.get("/api/v1/documents/calendar", params={"year": 2025}, cookies=cookies)
        assert r_cal.status_code == 200
        cal = r_cal.json()
        assert cal["year"] == 2025
        assert 2025 in cal["available_years"]

        days_map = {d["date"]: d for d in cal["days"]}

        # Complete day
        d_comp = days_map["2025-05-10"]
        assert d_comp["status"] == "complete"
        assert d_comp["occurrence_count"] == 2
        assert d_comp["pdf_count"] == 1
        assert d_comp["pdf_with_binary_count"] == 1
        assert d_comp["pdf_purged_count"] == 0
        assert d_comp["documents"][0]["filename"] == "sap_2025_05_10.pdf"
        assert d_comp["documents"][0]["has_binary"] is True
        assert d_comp["documents"][0]["occurrence_count"] == 2

        # Records without stored PDF (purged PDF binary)
        d_purged = days_map["2025-05-12"]
        assert d_purged["status"] == "records_without_pdf"
        assert d_purged["occurrence_count"] == 1
        assert d_purged["pdf_count"] == 1
        assert d_purged["pdf_with_binary_count"] == 0
        assert d_purged["pdf_purged_count"] == 1
        assert d_purged["documents"][0]["has_binary"] is False

        # PDF without records
        d_pdf_only = days_map["2025-05-14"]
        assert d_pdf_only["status"] == "pdf_without_records"
        assert d_pdf_only["occurrence_count"] == 0
        assert d_pdf_only["pdf_count"] == 1
        assert d_pdf_only["pdf_with_binary_count"] == 1

        # Records without any PDF
        d_orphan = days_map["2025-05-15"]
        assert d_orphan["status"] == "records_without_pdf"
        assert d_orphan["occurrence_count"] == 1
        assert d_orphan["pdf_count"] == 0
        assert d_orphan["pdf_with_binary_count"] == 0

        # Empty days gap check (2025 has 365 days, 4 active days -> 361 empty days)
        assert cal["summary"]["total_days_in_year"] == 365
        assert cal["summary"]["days_complete"] == 1
        assert cal["summary"]["days_records_without_pdf"] == 2
        assert cal["summary"]["days_pdf_without_records"] == 1
        assert cal["summary"]["days_empty_to_today"] == 361

        # Add 2026-01-05 Nota opened 312 days before 2026-11-13 execution in 13_11_2026.pdf
        async with TestSessionLocal() as db:
            pdf_nov = PdfDocument(
                filename="SAP_TNA_13_11_2026.pdf",
                file_hash_sha256="cal_hash_div_2026_nov13",
                storage_path=str(bin_complete),
                page_count=4,
                report_period_start=datetime(2026, 11, 13, 6, 0),
                emitted_at=datetime(2026, 11, 14, 6, 0),
            )
            db.add(pdf_nov)
            await db.flush()
            occ_div = Occurrence(
                unique_sap_key="CAL-2026-DIV-312",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="900004416133",
                numero_ordem="900035258031",
                titulo="OBS DATA DIVERGENTE 312D",
                data_abertura=date(2026, 1, 5),
                abertura_timestamp=datetime(2026, 1, 5, 12, 24),
                ultima_confirmacao_em=datetime(2026, 11, 13, 15, 14),
            )
            db.add(occ_div)
            await db.flush()
            db.add(
                OccurrencePdfMapping(
                    occurrence_id=occ_div.id,
                    pdf_document_id=pdf_nov.id,
                    start_page=1,
                    end_page=1,
                )
            )
            await db.commit()

        r_cal_26 = await client.get("/api/v1/documents/calendar", params={"year": 2026}, cookies=cookies)
        assert r_cal_26.status_code == 200
        days_26 = {d["date"]: d for d in r_cal_26.json()["days"]}
        jan5 = days_26["2026-01-05"]
        assert jan5["status"] == "complete"
        assert jan5["divergent_date_count"] == 1
        assert jan5["note"] and "+312d" in jan5["note"] and "SAP_TNA_13_11_2026.pdf" in jan5["note"]

