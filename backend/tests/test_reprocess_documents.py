from __future__ import annotations

import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pymupdf as fitz
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.cli import main as cli_main
from app.core.config import settings
from app.core.security import hash_password
from app.db.models import (
    Occurrence,
    OccurrenceComment,
    OccurrencePdfMapping,
    PdfDocument,
    User,
)
from app.services.occurrence_service import ingest_pdf_file
from tests.conftest import TestSessionLocal


def _make_real_sap_pdf(path: Path, nota: str, ordem: str, titulo: str) -> None:
    doc = fitz.open()
    pg = doc.new_page(width=595, height=842)
    pg.insert_text((42.5, 40), f"Manut.Corr.-Mau func {nota} {titulo}", fontsize=8.5)
    pg.insert_text((42.5, 52), "Imediato", fontsize=8.5)
    pg.insert_text((252.2, 62), "A ser processada", fontsize=8.5)
    pg.insert_text((42.5, 74), f"Manutenção Corr. - {ordem} {titulo}", fontsize=8.5)
    pg.insert_text((252.2, 86), "Ordem Planejada Ordem Confirmada", fontsize=8.5)
    pg.insert_text((42.5, 102), "Data da abertura: 07.12.2026  Grupo de planejamento : 058 / AT00", fontsize=8.5)
    pg.insert_text((42.5, 114), "Creation Time : 10:15:00  Reportado por : STGEET01", fontsize=8.5)
    pg.insert_text((42.5, 126), "Turno : Turno A  Reportado por (pessoa) : TECNICO TESTE", fontsize=8.5)
    pg.insert_text((42.5, 142), "Posição funcional : BT-ST-SLM1-02-03-10-02", fontsize=8.5)
    pg.insert_text((42.5, 160), "Descrição longa da notificação", fontsize=8.5)
    pg.insert_text((42.5, 172), "Sensor apresentou falha durante operação.", fontsize=8.5)
    pg.insert_text((42.5, 190), "Confirmações", fontsize=8.5)
    pg.insert_text((42.5, 202), "07.12.2026 11:00:00 TURNO ELET ACIA 50019041 TECNICO TESTE 90 MIN", fontsize=8.5)
    pg.insert_text((99.2, 214), titulo, fontsize=8.5)
    pg.insert_text((42.5, 230), "Objeto :", fontsize=8.5)
    pg.insert_text((42.5, 242), "Defeito : Falha de função", fontsize=8.5)
    pg.insert_text((42.5, 254), "Causa : Fora do padrão", fontsize=8.5)
    pg.insert_text((42.5, 272), "Tarefas", fontsize=8.5)
    pg.insert_text((42.5, 284), "By-pass ou Jump Anormais  JUMPER TEMPORARIO SENSOR", fontsize=8.5)
    pg.insert_text((42.5, 304), "Lista de objetos", fontsize=8.5)
    pg.insert_text((99.2, 316), ":", fontsize=8.5)
    pg.insert_text((99.2, 328), "BT-ST-SLM1-02-03-", fontsize=8.5)
    pg.insert_text((212.6, 328), "SILO DE VACUO 1", fontsize=8.5)
    pg.insert_text((99.2, 338), "10-02", fontsize=8.5)
    doc.save(str(path))
    doc.close()


@pytest.mark.asyncio
async def test_reprocess_single_and_batch_preserves_atc_and_refreshes_sap(client: AsyncClient):
    os.makedirs(settings.STORAGE_DIR, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
        pdf_path = Path(tf.name)
    _make_real_sap_pdf(pdf_path, "900005881122", "900040881122", "VALVULA REPROCESSO TESTE")

    corrupt_path = Path(settings.STORAGE_DIR) / "corrupt_reprocess_test.pdf"
    corrupt_path.write_bytes(b"not-a-valid-pdf")

    try:
        async with TestSessionLocal() as db:
            # Ensure non-admin operator exists
            res_u = await db.execute(select(User).where(User.email == "op_rep@vision.fk.adm.br"))
            if not res_u.scalar_one_or_none():
                db.add(
                    User(
                        email="op_rep@vision.fk.adm.br",
                        hashed_password=hash_password("OperadorPass123!"),
                        name="Operador Reprocess",
                        is_admin=False,
                    )
                )
                await db.commit()

            pdf_doc, c, u, st = await ingest_pdf_file(db, pdf_path, "reprocess_real.pdf", source="TEST")
            assert st == "created" and c == 1 and pdf_doc is not None
            doc_id = pdf_doc.id

            # Simulate stale legacy extraction + ATC human annotations + manual Jump RETIRADO clearance
            occ_res = await db.execute(select(Occurrence).where(Occurrence.numero_ordem == "900040881122"))
            occ = occ_res.scalar_one()
            occ_id = occ.id
            occ.titulo = "Imediato"  # legacy polluted title
            occ.status_ordem = None
            occ.observacoes_objeto = ": BT-ST-SLM1-02-03- SILO DE VACUO 1 10-02"
            occ.texto_confirmacao = "VALVULA REPROCESSO TESTE\nVALVULA REPROCESSO TESTE"
            occ.objetos = [{"ordem": "10", "descricao": "BOGUS"}]
            occ.flag_analisar = True
            occ.flag_relevante = True
            occ.flag_destaque_reuniao = True
            occ.status_atc = "EM_ANALISE"
            occ.prioridade_atc = "ALTA"
            occ.tags_customizadas = ["critico", "reuniao"]
            occ.jump_status = "RETIRADO"
            occ.jump_retirado_em = datetime(2026, 12, 7, 15, 0, 0)

            db.add(
                OccurrenceComment(
                    occurrence_id=occ.id,
                    author_name="Engenheiro ATC",
                    comment_text="Acompanhar válvula na próxima parada.",
                    is_action_item=True,
                )
            )
            # Stale extra mapping on same PDF to verify cleanup
            db.add(
                OccurrencePdfMapping(
                    occurrence_id=occ.id,
                    pdf_document_id=doc_id,
                    start_page=99,
                    end_page=99,
                    field_bboxes={"stale": [{"page": 99, "x0": 0, "y0": 0, "x1": 1, "y1": 1}]},
                )
            )

            # Seed missing-file doc and corrupt-file doc for batch isolation test
            missing_doc = PdfDocument(
                filename="missing_purged.pdf",
                file_hash_sha256="1" * 64,
                storage_path="/nonexistent/purged_file.pdf",
                page_count=1,
            )
            corrupt_doc = PdfDocument(
                filename="corrupt_reprocess_test.pdf",
                file_hash_sha256="2" * 64,
                storage_path=str(corrupt_path),
                page_count=1,
            )
            db.add_all([missing_doc, corrupt_doc])
            await db.commit()
            missing_id = missing_doc.id
            corrupt_id = corrupt_doc.id

        headers = {"X-ATC-Client": "web"}
        # Non-admin -> 403 Forbidden
        op_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "op_rep@vision.fk.adm.br", "password": "OperadorPass123!"},
        )
        assert op_login.status_code == 200
        r_forbid_one = await client.post(f"/api/v1/documents/{doc_id}/reprocess", cookies=op_login.cookies, headers=headers)
        assert r_forbid_one.status_code == 403
        r_forbid_batch = await client.post(
            "/api/v1/documents/reprocess",
            json={"all_documents": True},
            cookies=op_login.cookies,
            headers=headers,
        )
        assert r_forbid_batch.status_code == 403

        # Admin login
        adm_login = await client.post(
            "/api/v1/auth/login",
            json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
        )
        assert adm_login.status_code == 200
        adm_cookies = adm_login.cookies

        # 1. Single reprocess
        r_one = await client.post(f"/api/v1/documents/{doc_id}/reprocess", cookies=adm_cookies, headers=headers)
        assert r_one.status_code == 200
        d_one = r_one.json()
        assert d_one["status"] == "reprocessed"
        assert d_one["occurrences_extracted"] == 1
        assert d_one["updated_count"] == 1

        async with TestSessionLocal() as db:
            refreshed = await db.get(Occurrence, occ_id)
            assert refreshed is not None
            # SAP fields cleanly refreshed (and legacy pollution cleared!)
            assert refreshed.titulo == "VALVULA REPROCESSO TESTE"
            assert refreshed.status_ordem and "Ordem Planejada" in refreshed.status_ordem
            assert refreshed.observacoes_objeto is None
            assert refreshed.texto_confirmacao is None
            assert refreshed.objetos == [
                {
                    "ordem": None,
                    "posicao_funcional": "BT-ST-SLM1-02-03-10-02",
                    "descricao": "SILO DE VACUO 1",
                    "equipamento": None,
                    "description": None,
                }
            ]
            # ATC human fields & comments & manual Jump RETIRADO 100% preserved
            assert refreshed.flag_analisar is True
            assert refreshed.flag_relevante is True
            assert refreshed.flag_destaque_reuniao is True
            assert refreshed.status_atc == "EM_ANALISE"
            assert refreshed.prioridade_atc == "ALTA"
            assert refreshed.tags_customizadas == ["critico", "reuniao"]
            assert refreshed.jump_status == "RETIRADO"
            assert refreshed.jump_retirado_em == datetime(2026, 12, 7, 15, 0, 0)

            cmt_res = await db.execute(select(OccurrenceComment).where(OccurrenceComment.occurrence_id == occ_id))
            cmts = cmt_res.scalars().all()
            assert len(cmts) == 1 and "Acompanhar válvula" in cmts[0].comment_text

            map_res = await db.execute(
                select(OccurrencePdfMapping).where(OccurrencePdfMapping.pdf_document_id == doc_id)
            )
            maps = map_res.scalars().all()
            assert len(maps) == 1
            assert maps[0].start_page == 1
            assert "stale" not in maps[0].field_bboxes
            assert "titulo" in maps[0].field_bboxes

        # 2. Batch reprocess with valid + missing_file + corrupt PDF (isolated per doc)
        r_batch = await client.post(
            "/api/v1/documents/reprocess",
            json={"document_ids": [doc_id, missing_id, corrupt_id]},
            cookies=adm_cookies,
            headers=headers,
        )
        assert r_batch.status_code == 200
        batch_data = r_batch.json()
        assert batch_data["total_requested"] == 3
        assert batch_data["reprocessed_count"] == 1
        assert batch_data["skipped_missing_count"] == 1
        assert batch_data["error_count"] == 1
        assert len(batch_data["items"]) == 3
        by_id = {it["document_id"]: it for it in batch_data["items"]}
        assert by_id[doc_id]["status"] == "reprocessed"
        assert by_id[missing_id]["status"] == "missing_file"
        assert by_id[corrupt_id]["status"] == "error"

        # 3. 404 on unknown doc, 400 on empty payload without all_documents/document_ids
        r_404 = await client.post("/api/v1/documents/nonexistent-id/reprocess", cookies=adm_cookies, headers=headers)
        assert r_404.status_code == 404
        r_400 = await client.post("/api/v1/documents/reprocess", json={}, cookies=adm_cookies, headers=headers)
        assert r_400.status_code == 400
    finally:
        import gc

        gc.collect()
        for p in (pdf_path, corrupt_path):
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass


def test_reprocess_cli_dry_run_and_filename(capsys):
    """Verifies `python -m app.cli reprocess-pdfs --dry-run` against the test session."""
    rc = cli_main(["reprocess-pdfs", "--all", "--dry-run"])
    assert rc == 0
    captured = capsys.readouterr().out
    assert "[DRY-RUN]" in captured


@pytest.mark.asyncio
async def test_reprocess_recovers_partial_ocr_applied_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Simulates a live document where ocr_applied=True from old '--skip-text' OCR
    left page 2 vector-only (0 chars, >10 drawings). Reprocess must detect needs_ocr(),
    re-run selective OCR from orig storage_path, and recover page 2 records.
    """
    from app.services import occurrence_service as occ_srv
    from app.services import pdf_extractor as pe

    orig_pdf = tmp_path / "orig_partial.pdf"
    broken_ocr_pdf = tmp_path / "ocr_orig_partial.pdf"

    # Build broken OCR file: P1 has text, P2 has 0 chars + 15 drawings
    d_broken = fitz.open()
    p1 = d_broken.new_page(width=595, height=842)
    p1.insert_text((42, 40), "Manut .Corr.-Mau func 900005112233 REGISTRO PAG 1", fontsize=8.5)
    p1.insert_text((42, 55), "Data da abertura: 12.03.2026  Grupo de planejamento : 049 / ATOO", fontsize=8.5)
    p1.insert_text((42, 70), "Posição funcional : BT-ST-BOF1-01-01", fontsize=8.5)
    p2 = d_broken.new_page(width=595, height=842)
    for k in range(15):
        p2.draw_line((40, 40 + k * 10), (200, 40 + k * 10))
    d_broken.save(str(broken_ocr_pdf))
    d_broken.save(str(orig_pdf))
    d_broken.close()

    called_sources: list[Path] = []

    def _fake_ensure_text_layer(src: Path, ocr_out: Path, enabled: bool = True, min_chars_per_page: int = 40):
        called_sources.append(src)
        d_fixed = fitz.open(src)
        d_fixed[1].insert_text((42, 40), "Manut.Corr.-Mau func 900005445566 REGISTRO RECUPERADO PAG 2", fontsize=8.5)
        d_fixed[1].insert_text((42, 55), "Data da abertura: 12.03.2026  Grupo de planejamento : 058 / AT00", fontsize=8.5)
        d_fixed[1].insert_text((42, 70), "Posição funcional : BT-ST-SLM1-01-01", fontsize=8.5)
        d_fixed.save(str(ocr_out))
        d_fixed.close()
        return ocr_out, True, []

    monkeypatch.setattr(occ_srv, "ensure_text_layer", _fake_ensure_text_layer)

    async with TestSessionLocal() as db:
        pdf_doc = PdfDocument(
            filename="partial_ocr.pdf",
            file_hash_sha256="partial_ocr_recovery_hash_01",
            storage_path=str(orig_pdf),
            ocr_storage_path=str(broken_ocr_pdf),
            page_count=2,
            ocr_applied=True,
        )
        db.add(pdf_doc)
        await db.commit()
        await db.refresh(pdf_doc)

        res = await occ_srv.reprocess_pdf_document(db, pdf_doc)
        assert res["status"] == "reprocessed"
        assert res["occurrences_extracted"] == 2
        assert called_sources == [orig_pdf]
        assert (await db.execute(select(Occurrence).where(Occurrence.numero_nota == "900005445566"))).scalar_one_or_none() is not None

