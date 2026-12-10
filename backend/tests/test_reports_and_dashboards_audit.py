from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, time
import fitz
import openpyxl
import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.db.models import (
    Occurrence,
    OccurrenceComment,
    OccurrenceConfirmation,
    OccurrencePdfMapping,
    PdfDocument,
)
from app.db.session import async_session_factory
from app.services.pdf_extractor import extract_from_document, normalize_turno
from app.services.report_generator import (
    FIELD_DEFINITIONS,
    format_cell_value,
    generate_pdf_report,
    get_grouping_key,
    sanitize_spreadsheet_formula,
)


def test_report_helpers_and_extractor_fixes():
    # 1. Formula sanitizer preserves '-' placeholders while neutralizing formulas
    assert sanitize_spreadsheet_formula("-") == "-"
    assert sanitize_spreadsheet_formula("---") == "---"
    assert sanitize_spreadsheet_formula("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert sanitize_spreadsheet_formula("-1+1") == "'-1+1"

    # 2. Grouping key uses arvore_planta / segment[2] instead of 'BT'
    occ = Occurrence(
        unique_sap_key="REP-01",
        tipo_ocorrencia="CORRETIVA",
        numero_nota="900005000001",
        numero_ordem="900039000001",
        titulo="Teste executantes",
        posicao_funcional="BT-ST-SLM1-21-13-02",
        arvore_planta="SLM1",
        especialidade="ELETRICA",
        hh_total_minutos=90,
        confirmations=[
            OccurrenceConfirmation(nome_executante="CARLOS", duracao_min=45),
            OccurrenceConfirmation(nome_executante="ANA", duracao_min=45),
            OccurrenceConfirmation(nome_executante="CARLOS", duracao_min=0),
        ],
    )
    assert get_grouping_key(occ, "arvore_planta") == "SLM1"
    exec_text = format_cell_value(occ, "executantes_hh")
    assert "90 min" in exec_text
    assert "CARLOS, ANA" in exec_text

    # 3. arvore_completa provides hierarchy rather than duplicating short tag
    tree_text = format_cell_value(occ, "arvore_completa")
    assert "[SLM1]" in tree_text
    assert "BT > BT-ST > BT-ST-SLM1" in tree_text

    # 4. PDF LayoutError safety on long rows across many columns + non-WinAnsi glyphs + Page footer
    long_occ = Occurrence(
        unique_sap_key="REP-LONG",
        tipo_ocorrencia="CORRETIVA",
        numero_nota="900005999111",
        numero_ordem="900040999111",
        posicao_funcional="BT-ST-BOF1-03-12-IC",
        arvore_planta="BOF1",
        titulo="🚨 " + ("Falha extensa em equipamento " * 400),
        descricao_longa_notificacao="Descrição completa da notificação: " + ("detalhe técnico " * 120),
        texto_confirmacao="08.12.2026 05:20:45 50019714\nTexto integral de confirmação sem cortes.",
        defeito="Defeito " * 100,
        causa="Causa " * 100,
        teve_pane=True,
        duracao_pane_min=0.0,
        duracao_avaria_min=42.0,
        tem_jump_force=True,
        jump_status="PENDENTE",
        detalhe_jump_tarefas="By-pass sensor de posição",
        comments=[OccurrenceComment(author_name="ATC", comment_text="🚨 Parecer longo " * 150)],
    )
    pdf_bytes = generate_pdf_report(
        [long_occ],
        [f["key"] for f in FIELD_DEFINITIONS],
        grouping_field="arvore_planta",
    )
    assert pdf_bytes.startswith(b"%PDF-")
    import fitz
    with fitz.open(stream=pdf_bytes, filetype="pdf") as pdf_doc:
        full_pdf_text = "\n".join(pdf_doc[p].get_text("text") for p in range(pdf_doc.page_count))
        assert "Página 1 de" in full_pdf_text
        assert "BT-ST-BOF1-03-12-IC" in full_pdf_text
        assert "900005999111" in full_pdf_text
        assert "900040999111" in full_pdf_text
        assert "Texto integral de confirmação sem cortes." in full_pdf_text

    # 4b. Compact PDF table mode (<= 5 non-narrative fields)
    compact_pdf = generate_pdf_report(
        [occ],
        ["nota_ordem", "posicao_funcional", "titulo_resumo", "pane", "jump"],
        grouping_field="arvore_planta",
    )
    assert compact_pdf.startswith(b"%PDF-")

    # 5. Double "Turno" prefix & Jump RETIRADO detection in pdf_extractor
    assert normalize_turno("Turno Turno B") == "Turno B"
    assert normalize_turno("Turno A") == "Turno A"

    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((36, 60), "900005777777 Bypass sensor nível  Notificação geral", fontsize=9)
    p1.insert_text((36, 75), "Ordem : 900039777777  Turno : Turno Turno B", fontsize=9)
    p1.insert_text((36, 90), "Data da abertura : 26.10.2026  Creation Time : 10:00:00", fontsize=9)
    p1.insert_text((36, 105), "Posição funcional : BT-ST-SLM1-01-01", fontsize=9)
    p1.insert_text((36, 120), "By-pass ou Jumps Anormais : RETIRADO FORCE APOS ABASTECIMENTO/RESET", fontsize=9)

    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((36, 60), "900005888888 Jumper provisório  Notificação geral", fontsize=9)
    p2.insert_text((36, 75), "Ordem : 900039888888  Turno : B", fontsize=9)
    p2.insert_text((36, 90), "Data da abertura : 26.10.2026  Creation Time : 11:00:00", fontsize=9)
    p2.insert_text((36, 105), "Posição funcional : BT-ST-BOF1-01-01", fontsize=9)
    p2.insert_text((36, 120), "By-pass ou Jumps Anormais : Aguardando parada para retirar o jump", fontsize=9)

    res = extract_from_document(doc)
    assert len(res.occurrences) == 2
    o_ret = next(o for o in res.occurrences if o.numero_ordem == "900039777777")
    o_pend = next(o for o in res.occurrences if o.numero_ordem == "900039888888")
    assert o_ret.turno == "Turno B"
    assert o_ret.tem_jump_force is True and o_ret.jump_status == "RETIRADO"
    assert o_pend.tem_jump_force is True and o_pend.jump_status == "PENDENTE"


@pytest.mark.asyncio
async def test_all_report_export_formats_parity_and_no_omission(client: AsyncClient):
    async with async_session_factory() as db:
        doc = PdfDocument(
            filename="shift_audit.pdf",
            file_hash_sha256="fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210",
            page_count=1,
        )
        db.add(doc)
        await db.flush()

        # Seed 18 occurrences (>15 cap!) including 1 relevant, 1 meeting-only, and 1 with executantes_hh
        for i in range(18):
            occ = Occurrence(
                unique_sap_key=f"EXPORT-TEST-{i:02d}",
                tipo_ocorrencia="CORRETIVA" if i % 2 == 0 else "NOTIFICACAO_GERAL",
                numero_nota=f"9000051000{i:02d}",
                numero_ordem=f"9000391000{i:02d}",
                titulo=f"Ocorrência Export {i:02d}",
                descricao_longa_notificacao=f"Descrição longa notificação {i:02d}\nLinha 2 da notificação.",
                texto_confirmacao=f"08.12.2026 05:00:00 50012345\nConfirmação executada item {i:02d}.",
                especialidade="ELETRICA",
                arvore_planta="SLM1" if i < 9 else "BOF1",
                posicao_funcional=f"BT-ST-{'SLM1' if i < 9 else 'BOF1'}-01-{i:02d}",
                data_abertura=date(2026, 11, 10),
                hora_abertura=time(7, i),
                abertura_timestamp=datetime(2026, 11, 10, 7, i),
                teve_pane=(i == 0),
                duracao_pane_min=0.0,
                duracao_avaria_min=35.0 if i == 0 else None,
                tem_jump_force=(i == 1),
                jump_status="PENDENTE" if i == 1 else None,
                detalhe_jump_tarefas="Jump sensor teste" if i == 1 else None,
                flag_relevante=(i == 2),
                flag_destaque_reuniao=(i == 3),
                hh_total_minutos=120 if i == 0 else 0,
            )
            db.add(occ)
            await db.flush()
            if i == 0:
                db.add(OccurrenceConfirmation(occurrence_id=occ.id, nome_executante="TEC AUDITOR", duracao_min=120))
            db.add(OccurrencePdfMapping(occurrence_id=occ.id, pdf_document_id=doc.id, start_page=1, end_page=1))
        await db.commit()
        doc_id = doc.id

    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
    )
    cookies = login_resp.cookies
    headers = {"X-ATC-Client": "web"}

    base_payload = {
        "scope": "all",
        "selected_fields": [
            "nota_ordem",
            "numero_nota",
            "numero_ordem",
            "posicao_funcional",
            "arvore_completa",
            "arvore_planta",
            "titulo_resumo",
            "descricao_notificacao",
            "texto_confirmacao",
            "pane",
            "jump",
            "comentarios_atc",
            "executantes_hh",
            "especialidade",
        ],
        "grouping_field": "arvore_planta",
        "filters": {"document_ids": [doc_id], "sort": "abertura_desc"},
    }

    # 1. CSV: single UTF-8 BOM, no '- placeholder, all 18 rows + header, executantes_hh works
    r_csv = await client.post("/api/v1/reports/generate", json={**base_payload, "format": "csv"}, cookies=cookies, headers=headers)
    assert r_csv.status_code == 200
    assert r_csv.content.startswith(b"\xef\xbb\xbf")
    assert not r_csv.content.startswith(b"\xef\xbb\xbf\xef\xbb\xbf")
    csv_text = r_csv.content.decode("utf-8-sig")
    csv_lines = [ln for ln in csv_text.splitlines() if ln.strip()]
    assert len(csv_lines) == 19  # 1 header + 18 rows
    assert ";'-;" not in csv_lines[1]
    assert "TEC AUDITOR" in csv_text
    assert "Descrição longa notificação 00" in csv_text
    assert "Confirmação executada item 00." in csv_text
    # BOF1 comes before SLM1 when grouped alphabetically, and within BOF1 abertura_desc keeps 17 before 09
    idx_17 = next(i for i, l in enumerate(csv_lines) if "Ocorrência Export 17" in l)
    idx_09 = next(i for i, l in enumerate(csv_lines) if "Ocorrência Export 09" in l)
    assert idx_17 < idx_09

    # 2. XLSX: KPI banner + 18 data rows + freeze_panes + calculated row heights + Resumo KPIs sheet + no '-
    r_xlsx = await client.post("/api/v1/reports/generate", json={**base_payload, "format": "xlsx"}, cookies=cookies, headers=headers)
    assert r_xlsx.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r_xlsx.content))
    assert "Ocorrências" in wb.sheetnames and "Resumo KPIs" in wb.sheetnames
    ws = wb["Ocorrências"]
    assert ws.freeze_panes == "A4"
    assert "Total: 18" in str(ws.cell(row=2, column=1).value)
    assert ws.row_dimensions[4].height and ws.row_dimensions[4].height > 22
    # Empty comment column (comentarios_atc) is 12th selected field
    assert ws.cell(row=4, column=12).value == "-"

    # 3. PDF: succeeds with executantes_hh + Nota/Ordem/Descrição/Confirmações and inline preview option
    r_pdf = await client.post("/api/v1/reports/generate", json={**base_payload, "format": "pdf", "preview": True}, cookies=cookies, headers=headers)
    assert r_pdf.status_code == 200
    assert r_pdf.content.startswith(b"%PDF-")
    assert r_pdf.headers["content-disposition"].startswith("inline;")

    # 4. WhatsApp & Markdown: all 18 items included (no 15 cap, no dropping non-relevant!)
    r_wa = await client.post("/api/v1/reports/generate", json={**base_payload, "format": "whatsapp"}, cookies=cookies, headers=headers)
    assert r_wa.status_code == 200
    wa_data = r_wa.json()
    assert wa_data["count"] == 18
    for i in range(18):
        assert f"Ocorrência Export {i:02d}" in wa_data["text"]
    assert "Descrição longa notificação 00" in wa_data["text"]
    assert "Confirmação executada item 00." in wa_data["text"]
    assert "📁 *Grupo: BOF1*" in wa_data["text"]
    assert "📁 *Grupo: SLM1*" in wa_data["text"]

    r_md = await client.post("/api/v1/reports/generate", json={**base_payload, "format": "markdown"}, cookies=cookies, headers=headers)
    assert r_md.status_code == 200
    md_text = r_md.json()["text"]
    assert md_text.startswith("# ")
    assert "### Grupo: BOF1" in md_text
    assert "**Nota / Ordem:**" in md_text
    assert "**Descrição da Notificação:**" in md_text
    assert "**Textos das Confirmações:**" in md_text

    # 5. HTML & JSON exports
    r_html = await client.post("/api/v1/reports/generate", json={**base_payload, "format": "html", "preview": True}, cookies=cookies, headers=headers)
    assert r_html.status_code == 200
    assert r_html.headers["content-disposition"].startswith("inline;")
    assert "<!DOCTYPE html>" in r_html.text and "Ocorrência Export 17" in r_html.text
    assert "occ-card" in r_html.text and "Descrição longa notificação 17" in r_html.text

    r_json = await client.post("/api/v1/reports/generate", json={**base_payload, "format": "json"}, cookies=cookies, headers=headers)
    assert r_json.status_code == 200
    j_data = json.loads(r_json.text)
    assert j_data["count"] == 18
    assert j_data["kpis"]["pane_count"] == 1
    assert j_data["kpis"]["pane_total_min"] == 35.0
    assert j_data["kpis"]["mttr_min"] == 35.0
    assert j_data["items"][0]["descricao_longa_notificacao"] is not None
    assert j_data["items"][0]["texto_confirmacao"] is not None

    # 6. Meeting scope in WhatsApp must include meeting-only item (flag_relevante=False)
    r_meet = await client.post(
        "/api/v1/reports/generate",
        json={"format": "whatsapp", "scope": "meeting", "filters": {"document_ids": [doc_id]}},
        cookies=cookies,
        headers=headers,
    )
    assert r_meet.status_code == 200
    assert r_meet.json()["count"] == 1
    assert "Ocorrência Export 03" in r_meet.json()["text"]


@pytest.mark.asyncio
async def test_dashboards_consistency_and_confirmacao_window_boundary(client: AsyncClient):
    async with async_session_factory() as db:
        occ_in = Occurrence(
            unique_sap_key="WIN-IN",
            tipo_ocorrencia="CORRETIVA",
            titulo="Confirmada dia 10 sem hora",
            data_abertura=date(2026, 11, 5),
            hora_abertura=time(8, 0),
            abertura_timestamp=datetime(2026, 11, 5, 8, 0),
            arvore_planta="SLM1",
            posicao_funcional="BT-ST-SLM1-10-10",
            teve_pane=True,
            duracao_pane_min=0.0,
            duracao_avaria_min=50.0,
            tem_jump_force=True,
            jump_status=None,  # Legacy null jump_status should count as PENDENTE
            causa="Analise nao realizada",
            primeira_confirmacao_em=datetime(2026, 11, 10, 0, 0),
            ultima_confirmacao_em=datetime(2026, 11, 10, 0, 0),
        )
        occ_next_day = Occurrence(
            unique_sap_key="WIN-NEXT",
            tipo_ocorrencia="CORRETIVA",
            titulo="Confirmada dia 11 sem hora (nao deve vazar para turno 10)",
            data_abertura=date(2026, 11, 5),
            hora_abertura=time(8, 0),
            abertura_timestamp=datetime(2026, 11, 5, 8, 0),
            arvore_planta="SLM1",
            posicao_funcional="BT-ST-SLM1-10-10",
            primeira_confirmacao_em=datetime(2026, 11, 11, 0, 0),
            ultima_confirmacao_em=datetime(2026, 11, 11, 0, 0),
        )
        db.add_all([occ_in, occ_next_day])
        await db.flush()
        db.add(OccurrenceConfirmation(occurrence_id=occ_in.id, data_execucao=date(2026, 11, 10), hora_execucao=None, duracao_min=30))
        db.add(OccurrenceConfirmation(occurrence_id=occ_next_day.id, data_execucao=date(2026, 11, 11), hora_execucao=None, duracao_min=30))
        await db.commit()
        in_id = occ_in.id
        next_id = occ_next_day.id

    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
    )
    cookies = login_resp.cookies
    headers = {"X-ATC-Client": "web"}

    # Confirmacao filter on 10/11 06:00 -> 11/11 06:00 must include occ_in and EXCLUDE occ_next_day
    r_occ = await client.get(
        "/api/v1/occurrences?start=2026-11-10T06:00:00&end=2026-11-11T06:00:00&date_mode=confirmacao",
        cookies=cookies,
    )
    assert r_occ.status_code == 200
    ids = {x["id"] for x in r_occ.json()["items"]}
    assert in_id in ids and next_id not in ids

    # KPIs under date_mode=confirmacao: pane_total_min == 50.0 (consistent with mttr_min=50.0) & by_day bucketed on 2026-11-10
    r_kpi = await client.get(
        "/api/v1/dashboards/kpis?start=2026-11-10T06:00:00&end=2026-11-11T06:00:00&date_mode=confirmacao",
        cookies=cookies,
    )
    assert r_kpi.status_code == 200
    kpis = r_kpi.json()
    assert kpis["pane_total_min"] == 50.0
    assert kpis["mttr_min"] == 50.0
    assert kpis["jump_pendentes"] == 1
    assert any(d["date"] == "2026-11-10" and d["pane_min"] == 50.0 for d in kpis["by_day"])

    # Jumps endpoint matches jump_pendentes=1 and sets same_location_count
    r_jumps = await client.get("/api/v1/dashboards/jumps?jump_status=PENDENTE", cookies=cookies)
    assert r_jumps.status_code == 200
    assert r_jumps.json()["total"] >= 1
    assert any(j["id"] == in_id for j in r_jumps.json()["items"])

    # Bad actors respects explicit start/end window
    r_ba = await client.get(
        "/api/v1/dashboards/bad-actors?start=2026-11-05T00:00:00&end=2026-11-05T23:59:59&min_count=2",
        cookies=cookies,
    )
    assert r_ba.status_code == 200
    assert any(item["posicao_funcional"] == "BT-ST-SLM1-10-10" and item["count"] == 2 for item in r_ba.json()["items"])

    # Failure modes detects 'nao realizada' without tilde
    r_fm = await client.get("/api/v1/dashboards/failure-modes", cookies=cookies)
    assert r_fm.status_code == 200
    assert r_fm.json()["quality"]["analise_nao_realizada"] >= 1

    # Patch jump_status=RETIRADO stores naive datetime
    r_patch = await client.patch(
        f"/api/v1/occurrences/{in_id}",
        json={"jump_status": "RETIRADO"},
        cookies=cookies,
        headers=headers,
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["jump_status"] == "RETIRADO"
    assert r_patch.json()["jump_retirado_em"] is not None


def test_natural_tree_and_posicao_funcional_grouping():
    from app.services.report_generator import _order_occurrences

    occ_2 = Occurrence(
        unique_sap_key="U-2",
        tipo_ocorrencia="CORRETIVA",
        titulo="Item 2",
        arvore_planta="BOF1",
        posicao_funcional="BT-ST-BOF1-2-1",
        descricao_posicao_funcional="Bomba Principal",
        data_abertura=date(2026, 12, 1),
        hora_abertura=time(10, 0),
        abertura_timestamp=datetime(2026, 12, 1, 10, 0),
        numero_ordem="10",
    )
    occ_10_old = Occurrence(
        unique_sap_key="U-10-OLD",
        tipo_ocorrencia="CORRETIVA",
        titulo="Item 10 Old",
        arvore_planta="BOF1",
        posicao_funcional="BT-ST-BOF1-10-1",
        data_abertura=date(2026, 12, 1),
        hora_abertura=time(8, 0),
        abertura_timestamp=datetime(2026, 12, 1, 8, 0),
        numero_ordem="2",
    )
    occ_10_new = Occurrence(
        unique_sap_key="U-10-NEW",
        tipo_ocorrencia="CORRETIVA",
        titulo="Item 10 New",
        arvore_planta="BOF1",
        posicao_funcional="BT-ST-BOF1-10-1",
        data_abertura=date(2026, 12, 2),
        hora_abertura=time(9, 0),
        abertura_timestamp=datetime(2026, 12, 2, 9, 0),
        numero_ordem="20",
    )
    occ_none = Occurrence(
        unique_sap_key="U-NONE",
        tipo_ocorrencia="CORRETIVA",
        titulo="Sem Local",
        arvore_planta=None,
        posicao_funcional=None,
        data_abertura=date(2026, 12, 1),
        hora_abertura=time(12, 0),
        abertura_timestamp=datetime(2026, 12, 1, 12, 0),
        numero_ordem="30",
    )

    assert get_grouping_key(occ_2, "arvore_planta") == "BOF1"
    assert get_grouping_key(occ_2, "posicao_funcional") == "BT-ST-BOF1-2-1 — Bomba Principal"
    assert get_grouping_key(occ_10_old, "posicao_funcional") == "BT-ST-BOF1-10-1"
    assert get_grouping_key(occ_none, "posicao_funcional") == "Sem Local"

    unordered = [occ_none, occ_10_new, occ_10_old, occ_2]
    assert [o.unique_sap_key for o in _order_occurrences(unordered, "nenhum", sort_key="arvore_abertura_asc")] == [
        "U-2",
        "U-10-OLD",
        "U-10-NEW",
        "U-NONE",
    ]
    assert [o.unique_sap_key for o in _order_occurrences(unordered, "nenhum", sort_key="arvore_asc")] == [
        "U-2",
        "U-10-NEW",
        "U-10-OLD",
        "U-NONE",
    ]
    assert [o.unique_sap_key for o in _order_occurrences(unordered, "nenhum", sort_key="data_asc_arvore")] == [
        "U-2",
        "U-10-OLD",
        "U-NONE",
        "U-10-NEW",
    ]
    assert [o.unique_sap_key for o in _order_occurrences(unordered, "nenhum", sort_key="data_desc_arvore")] == [
        "U-10-NEW",
        "U-2",
        "U-10-OLD",
        "U-NONE",
    ]


@pytest.mark.asyncio
async def test_all_7_formats_tree_and_date_sorting_parity(client: AsyncClient):
    async with async_session_factory() as db:
        rows = [
            Occurrence(
                unique_sap_key="TSORT-NOLOC",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="910000000006",
                numero_ordem="105",
                titulo="TREE-NOLOC",
                arvore_planta=None,
                posicao_funcional=None,
                data_abertura=date(2026, 12, 2),
                hora_abertura=time(14, 0),
                abertura_timestamp=datetime(2026, 12, 2, 14, 0),
            ),
            Occurrence(
                unique_sap_key="TSORT-2-10-NEW",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="910000000003",
                numero_ordem="102",
                titulo="TREE-2-10-NEW",
                arvore_planta="BOF1",
                posicao_funcional="BT-ST-BOF1-02-10-1",
                descricao_posicao_funcional="Motor Central",
                data_abertura=date(2026, 12, 3),
                hora_abertura=time(9, 0),
                abertura_timestamp=datetime(2026, 12, 3, 9, 0),
            ),
            Occurrence(
                unique_sap_key="TSORT-SLM1",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="910000000005",
                numero_ordem="104",
                titulo="TREE-SLM1",
                arvore_planta="SLM1",
                posicao_funcional="BT-ST-SLM1-01-1",
                data_abertura=date(2026, 12, 1),
                hora_abertura=time(12, 0),
                abertura_timestamp=datetime(2026, 12, 1, 12, 0),
            ),
            Occurrence(
                unique_sap_key="TSORT-10-B",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="910000000004",
                numero_ordem="103",
                titulo="TREE-10-B",
                arvore_planta="BOF1",
                posicao_funcional="BT-ST-BOF1-10-1-1",
                data_abertura=date(2026, 12, 2),
                hora_abertura=time(7, 0),
                abertura_timestamp=datetime(2026, 12, 2, 7, 0),
            ),
            Occurrence(
                unique_sap_key="TSORT-2-10-OLD",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="910000000002",
                numero_ordem="101",
                titulo="TREE-2-10-OLD",
                arvore_planta="BOF1",
                posicao_funcional="BT-ST-BOF1-02-10-1",
                descricao_posicao_funcional="Motor Central",
                data_abertura=date(2026, 12, 1),
                hora_abertura=time(8, 0),
                abertura_timestamp=datetime(2026, 12, 1, 8, 0),
            ),
            Occurrence(
                unique_sap_key="TSORT-2-A",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="910000000001",
                numero_ordem="100",
                titulo="TREE-2-A",
                arvore_planta="BOF1",
                posicao_funcional="BT-ST-BOF1-02-2-1",
                data_abertura=date(2026, 12, 1),
                hora_abertura=time(10, 0),
                abertura_timestamp=datetime(2026, 12, 1, 10, 0),
            ),
        ]
        db.add_all(rows)
        await db.commit()
        ids = [r.id for r in rows]

    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
    )
    cookies = login_resp.cookies
    headers = {"X-ATC-Client": "web"}

    expected_orders = {
        "arvore_abertura_asc": ["TREE-2-A", "TREE-2-10-OLD", "TREE-2-10-NEW", "TREE-10-B", "TREE-SLM1", "TREE-NOLOC"],
        "arvore_asc": ["TREE-2-A", "TREE-2-10-NEW", "TREE-2-10-OLD", "TREE-10-B", "TREE-SLM1", "TREE-NOLOC"],
        "data_asc_arvore": ["TREE-2-A", "TREE-2-10-OLD", "TREE-SLM1", "TREE-10-B", "TREE-NOLOC", "TREE-2-10-NEW"],
        "data_desc_arvore": ["TREE-2-10-NEW", "TREE-10-B", "TREE-NOLOC", "TREE-2-A", "TREE-2-10-OLD", "TREE-SLM1"],
    }

    def assert_subsequence(haystack: str, markers: list[str], context: str):
        positions = [haystack.index(m) for m in markers]
        assert positions == sorted(positions), f"Order mismatch for {context}: {positions}"

    selected_fields = ["nota_ordem", "posicao_funcional", "titulo_resumo", "data_hora_abertura"]

    for sort_key, expected in expected_orders.items():
        for fmt in ("pdf", "xlsx", "csv", "html", "json", "whatsapp", "markdown"):
            resp = await client.post(
                "/api/v1/reports/generate",
                json={
                    "format": fmt,
                    "occurrence_ids": ids,
                    "filters": {"sort": sort_key},
                    "selected_fields": selected_fields,
                    "grouping_field": "nenhum",
                },
                cookies=cookies,
                headers=headers,
            )
            assert resp.status_code == 200, f"{fmt}/{sort_key} failed: {resp.text}"

            if fmt == "json":
                payload = resp.json()
                got = [item["titulo"] for item in payload["items"]]
                assert got == expected, f"json/{sort_key}: {got}"
            elif fmt == "csv":
                rows_csv = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig")), delimiter=";"))
                body_text = "\n".join(" | ".join(r) for r in rows_csv[1:])
                assert_subsequence(body_text, expected, f"csv/{sort_key}")
            elif fmt == "xlsx":
                wb = openpyxl.load_workbook(io.BytesIO(resp.content))
                ws = wb["Ocorrências"]
                col_texts = [
                    " | ".join(str(ws.cell(row=r, column=c).value or "") for c in range(1, len(selected_fields) + 1))
                    for r in range(4, 4 + len(expected))
                ]
                for idx, marker in enumerate(expected):
                    assert marker in col_texts[idx], f"xlsx/{sort_key} row {idx}: {col_texts[idx]}"
            elif fmt == "pdf":
                doc = fitz.open(stream=resp.content, filetype="pdf")
                pdf_text = "\n".join(page.get_text() for page in doc)
                assert_subsequence(pdf_text, expected, f"pdf/{sort_key}")
            elif fmt == "html":
                assert_subsequence(resp.text, expected, f"html/{sort_key}")
            else:
                assert_subsequence(resp.json()["text"], expected, f"{fmt}/{sort_key}")

    # Verify grouping_field="posicao_funcional" outputs distinct PF group banners in natural order
    for fmt in ("pdf", "html", "whatsapp", "markdown"):
        resp = await client.post(
            "/api/v1/reports/generate",
            json={
                "format": fmt,
                "occurrence_ids": ids,
                "filters": {"sort": "arvore_abertura_asc"},
                "selected_fields": selected_fields,
                "grouping_field": "posicao_funcional",
            },
            cookies=cookies,
            headers=headers,
        )
        assert resp.status_code == 200
        text = (
            "\n".join(p.get_text() for p in fitz.open(stream=resp.content, filetype="pdf"))
            if fmt == "pdf"
            else (resp.text if fmt == "html" else resp.json()["text"])
        )
        group_markers = [
            "BT-ST-BOF1-02-2-1",
            "BT-ST-BOF1-02-10-1 — Motor Central",
            "BT-ST-BOF1-10-1-1",
            "BT-ST-SLM1-01-1",
            "Sem Local",
        ]
        assert_subsequence(text, group_markers, f"grouping=posicao_funcional/{fmt}")
        assert_subsequence(text, ["TREE-2-10-OLD", "TREE-2-10-NEW"], f"grouping=posicao_funcional/{fmt} date tie")


@pytest.mark.asyncio
async def test_report_layout_customizations_and_template_persistence(client: AsyncClient):
    async with async_session_factory() as db:
        rows = [
            Occurrence(
                unique_sap_key="LAY-BOF1",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="940000000001",
                numero_ordem="840000000001",
                titulo="Layout Card BOF1",
                arvore_planta="BOF1",
                posicao_funcional="BT-ST-BOF1-01-01",
                data_abertura=date(2026, 12, 8),
                hora_abertura=time(8, 0),
                abertura_timestamp=datetime(2026, 12, 8, 8, 0),
                teve_pane=True,
                duracao_pane_min=45.0,
                hh_total_minutos=90,
                equipamento_codigo="EQ-BOF-01",
                descricao_longa_notificacao="Falha detalhada BOF1",
            ),
            Occurrence(
                unique_sap_key="LAY-CCS1",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="940000000002",
                numero_ordem="840000000002",
                titulo="Layout Card CCS1",
                arvore_planta="CCS1",
                posicao_funcional="BT-ST-CCS1-01-01",
                data_abertura=date(2026, 12, 8),
                hora_abertura=time(9, 0),
                abertura_timestamp=datetime(2026, 12, 8, 9, 0),
                teve_pane=False,
                hh_total_minutos=30,
            ),
            Occurrence(
                unique_sap_key="LAY-SLM1",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="940000000003",
                numero_ordem="840000000003",
                titulo="Layout Card SLM1",
                arvore_planta="SLM1",
                posicao_funcional="BT-ST-SLM1-01-01",
                data_abertura=date(2026, 12, 8),
                hora_abertura=time(10, 0),
                abertura_timestamp=datetime(2026, 12, 8, 10, 0),
                teve_pane=False,
            ),
        ]
        db.add_all(rows)
        await db.commit()
        occ_ids = [r.id for r in rows]

    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
    )
    cookies = login_resp.cookies
    headers = {"X-ATC-Client": "web"}

    # 1. Template CRUD persistence for layout options
    r_create = await client.post(
        "/api/v1/report-templates",
        json={
            "name": "Template Retrato Executivo",
            "description": "1 área por página",
            "selected_fields": ["nota_ordem", "posicao_funcional", "titulo_resumo", "equipamento", "comentarios_atc"],
            "grouping_field": "arvore_planta",
            "orientation": "portrait",
            "page_break_per_group": True,
            "layout_mode": "cards",
            "show_kpis": False,
            "hide_empty_fields": True,
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_create.status_code == 201
    tmpl = r_create.json()
    assert tmpl["orientation"] == "portrait"
    assert tmpl["page_break_per_group"] is True
    assert tmpl["layout_mode"] == "cards"
    assert tmpl["show_kpis"] is False
    assert tmpl["hide_empty_fields"] is True
    tmpl_id = tmpl["id"]

    # Update one option and verify GET persistence
    r_upd = await client.put(
        f"/api/v1/report-templates/{tmpl_id}",
        json={"layout_mode": "auto"},
        cookies=cookies,
        headers=headers,
    )
    assert r_upd.status_code == 200 and r_upd.json()["layout_mode"] == "auto"

    # 2. PDF via template (inherits portrait, page_break_per_group=True, show_kpis=False, hide_empty_fields=True)
    r_pdf_port = await client.post(
        "/api/v1/reports/generate",
        json={
            "format": "pdf",
            "template_id": tmpl_id,
            "occurrence_ids": occ_ids,
            "subtitle": "Últimos 3 dias | Árvore de cadastro",
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_pdf_port.status_code == 200
    doc_port = fitz.open(stream=r_pdf_port.content, filetype="pdf")
    assert len(doc_port) >= 3  # 3 groups -> at least 3 pages with page_break_per_group=True
    rect_port = doc_port[0].rect
    assert rect_port.width < rect_port.height
    pdf_port_text = "\n".join(p.get_text() for p in doc_port)
    assert "Últimos 3 dias | Árvore de cadastro" in pdf_port_text
    assert "1 ocorrência | 1 pane(s) (45 min) | 1.5h HH" in pdf_port_text
    assert "Página 1 de" in pdf_port_text
    # Empty Comentários field is hidden when hide_empty_fields=True
    assert "Comentários e Parecer Técnico do ATC" not in pdf_port_text
    # Show KPIs=False hides global KPI summary row ("HH Total:")
    assert "HH Total:" not in pdf_port_text

    # 3. Override template to landscape + layout_mode="table" + show_kpis=True + page_break_per_group=False
    r_pdf_land = await client.post(
        "/api/v1/reports/generate",
        json={
            "format": "pdf",
            "template_id": tmpl_id,
            "occurrence_ids": occ_ids,
            "orientation": "landscape",
            "page_break_per_group": False,
            "layout_mode": "table",
            "show_kpis": True,
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_pdf_land.status_code == 200
    doc_land = fitz.open(stream=r_pdf_land.content, filetype="pdf")
    assert len(doc_land) == 1
    rect_land = doc_land[0].rect
    assert rect_land.width > rect_land.height
    assert "HH Total:" in doc_land[0].get_text()

    # 4. HTML customizations: portrait @page, group-page-break, subtotal, hide_empty_fields, show_kpis=False, cards vs table
    r_html_port = await client.post(
        "/api/v1/reports/generate",
        json={
            "format": "html",
            "occurrence_ids": occ_ids,
            "selected_fields": ["nota_ordem", "titulo_resumo", "equipamento", "comentarios_atc"],
            "grouping_field": "arvore_planta",
            "orientation": "portrait",
            "page_break_per_group": True,
            "layout_mode": "cards",
            "show_kpis": False,
            "hide_empty_fields": True,
            "subtitle": "Janela Turno A",
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_html_port.status_code == 200
    h_port = r_html_port.text
    assert "@page { size: A4 portrait;" in h_port
    assert "max-width: 900px" in h_port
    assert "group-page-break" in h_port
    assert "Janela Turno A" in h_port
    assert "1 ocorrência | 1 pane(s) (45 min) | 1.5h HH" in h_port
    assert 'class="kpis"' not in h_port
    assert "Comentários e Parecer Técnico do ATC" not in h_port
    assert 'class="occ-card"' in h_port

    r_html_tbl = await client.post(
        "/api/v1/reports/generate",
        json={
            "format": "html",
            "occurrence_ids": occ_ids,
            "selected_fields": ["nota_ordem", "titulo_resumo", "descricao_notificacao"],
            "grouping_field": "arvore_planta",
            "orientation": "landscape",
            "page_break_per_group": False,
            "layout_mode": "table",
            "show_kpis": True,
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_html_tbl.status_code == 200
    h_tbl = r_html_tbl.text
    assert "@page { size: A4 landscape;" in h_tbl
    assert 'class="data-table"' in h_tbl
    assert 'class="kpis"' in h_tbl

    # 5. XLSX subtitle & orientation
    r_xlsx = await client.post(
        "/api/v1/reports/generate",
        json={
            "format": "xlsx",
            "occurrence_ids": occ_ids,
            "orientation": "portrait",
            "subtitle": "Subtitulo Excel",
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_xlsx.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r_xlsx.content))
    ws = wb["Ocorrências"]
    assert "Subtitulo Excel" in str(ws.cell(row=1, column=1).value)
    assert ws.page_setup.orientation == ws.ORIENTATION_PORTRAIT


@pytest.mark.asyncio
async def test_report_encoding_pf_desc_pane_specialty_strict_fields_and_auto_relevant(client: AsyncClient):
    import tempfile
    from pathlib import Path
    from sqlalchemy import select
    from app.db.models import FunctionalLocation
    from app.services.occurrence_service import ingest_pdf_file, reprocess_pdf_document

    async with async_session_factory() as db:
        fl_node = FunctionalLocation(
            full_code="BT-ST-SLM1-01-04-02-01-04",
            parent_code=None,
            segment_code="04",
            level=8,
            arvore_planta="SLM1",
            description="Válvula Desgaseificador Principal",
            occurrence_count=1,
            is_active=True,
        )
        db.add(fl_node)

        occ_pane = Occurrence(
            unique_sap_key="AUDIT-PANE-ELEC",
            tipo_ocorrencia="CORRETIVA",
            numero_nota="950000000001",
            numero_ordem="850000000001",
            titulo="⚡ Falha elétrica no sensor de vácuo → parada",
            status_ordem="Ordem Aberta StatusSecreto",
            arvore_planta="SLM1",
            posicao_funcional="BT-ST-SLM1-01-04-02-01-04",
            descricao_posicao_funcional=None,
            descricao_curta_objeto=None,
            especialidade="ELETRICA",
            data_abertura=date(2026, 12, 8),
            hora_abertura=time(14, 0),
            abertura_timestamp=datetime(2026, 12, 8, 14, 0),
            teve_pane=True,
            duracao_pane_min=60.0,
            flag_relevante=False,  # Legacy false; sync should promote to True
            comments=[
                OccurrenceComment(
                    author_name="ATC",
                    comment_text="⚠️ Verificar acionamento ✔",
                )
            ],
        )
        occ_mec = Occurrence(
            unique_sap_key="AUDIT-MEC",
            tipo_ocorrencia="CORRETIVA",
            numero_nota="950000000002",
            numero_ordem="850000000002",
            titulo="Troca de rolamento redutor",
            status_ordem="Ordem Planejada Mec",
            arvore_planta="BOF1",
            posicao_funcional="BT-ST-BOF1-01-01",
            descricao_curta_objeto="Redutor Principal",
            especialidade="MECANICA",
            data_abertura=date(2026, 12, 8),
            hora_abertura=time(15, 0),
            abertura_timestamp=datetime(2026, 12, 8, 15, 0),
            teve_pane=False,
        )
        db.add_all([occ_pane, occ_mec])
        await db.commit()
        occ_ids = [occ_pane.id, occ_mec.id]

    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
    )
    cookies = login_resp.cookies
    headers = {"X-ATC-Client": "web"}

    # 1. Sync promotes legacy teve_pane=True -> flag_relevante=True
    r_sync = await client.post("/api/v1/operational-units/sync", cookies=cookies, headers=headers)
    assert r_sync.status_code == 200
    r_detail = await client.get(f"/api/v1/occurrences/{occ_ids[0]}", cookies=cookies)
    assert r_detail.status_code == 200
    assert r_detail.json()["flag_relevante"] is True

    # 2. Export across ALL 7 formats WITHOUT status_ordem selected & WITH '⚡' title
    strict_fields = ["nota_ordem", "posicao_funcional", "titulo_resumo", "pane", "comentarios_atc"]
    header_title = "⚡ Meu Foco: Refino Secundário (Elét)"
    subtitle = "⚠️ Turno A → Análise ✔"

    for fmt in ("pdf", "xlsx", "csv", "html", "json", "whatsapp", "markdown"):
        resp = await client.post(
            "/api/v1/reports/generate",
            json={
                "format": fmt,
                "occurrence_ids": occ_ids,
                "selected_fields": strict_fields,
                "header_title": header_title,
                "subtitle": subtitle,
                "grouping_field": "arvore_planta",
            },
            cookies=cookies,
            headers=headers,
        )
        assert resp.status_code == 200, f"{fmt} failed: {resp.text}"

        if fmt == "pdf":
            pdf_doc = fitz.open(stream=resp.content, filetype="pdf")
            text = "\n".join(p.get_text() for p in pdf_doc)
            assert "?" not in text, f"Unexpected '?' in PDF text: {text}"
            assert "Meu Foco: Refino Secundário (Elét)" in text
            assert "Turno A -> Análise [OK]" in text
            assert "BT-ST-SLM1-01-04-02-01-04 — Válvula Desgaseificador Principal" in text
            assert "PANE (Perda de Produção)" in text
            assert "[ELÉTRICA]" in text
            assert "[MECÂNICA]" in text
            assert "Status SAP da Ordem" not in text
            assert "StatusSecreto" not in text
        elif fmt == "xlsx":
            wb = openpyxl.load_workbook(io.BytesIO(resp.content))
            ws = wb["Ocorrências"]
            sheet_txt = "\n".join(
                str(ws.cell(row=r, column=c).value or "")
                for r in range(1, ws.max_row + 1)
                for c in range(1, ws.max_column + 1)
            )
            assert "BT-ST-SLM1-01-04-02-01-04 — Válvula Desgaseificador Principal" in sheet_txt
            assert "PANE (Perda de Produção)" in sheet_txt
            assert "[ELÉTRICA]" in sheet_txt
            assert "Status SAP da Ordem" not in sheet_txt
            assert "StatusSecreto" not in sheet_txt
        elif fmt == "csv":
            csv_txt = resp.content.decode("utf-8-sig")
            assert "BT-ST-SLM1-01-04-02-01-04 — Válvula Desgaseificador Principal" in csv_txt
            assert "PANE (Perda de Produção)" in csv_txt
            assert "[ELÉTRICA]" in csv_txt
            assert "Status SAP da Ordem" not in csv_txt
            assert "StatusSecreto" not in csv_txt
        elif fmt == "html":
            h_txt = resp.text
            assert "BT-ST-SLM1-01-04-02-01-04 — Válvula Desgaseificador Principal" in h_txt
            assert "PANE (Perda de Produção)" in h_txt
            assert "ELÉTRICA" in h_txt
            assert "MECÂNICA" in h_txt
            assert "Status SAP da Ordem" not in h_txt
            assert "StatusSecreto" not in h_txt
        elif fmt == "json":
            j_data = resp.json()
            slm_item = next(it for it in j_data["items"] if it["numero_nota"] == "950000000001")
            assert slm_item["posicao_funcional_desc"] == "Válvula Desgaseificador Principal"
            assert "BT-ST-SLM1-01-04-02-01-04 — Válvula Desgaseificador Principal" in slm_item["rendered_fields"]["posicao_funcional"]
            assert "PANE (Perda de Produção)" in slm_item["rendered_fields"]["pane"]
            assert slm_item["especialidade_label"] == "ELÉTRICA"
            assert "status_ordem" not in slm_item["rendered_fields"]
        else:
            txt = resp.json()["text"]
            assert "BT-ST-SLM1-01-04-02-01-04 — Válvula Desgaseificador Principal" in txt
            assert "PANE (Perda de Produção)" in txt
            assert "ELÉTRICA" in txt
            assert "MECÂNICA" in txt
            assert "Status SAP da Ordem" not in txt
            assert "StatusSecreto" not in txt

    # 3. Explicitly selecting status_ordem DOES include it
    r_with_status = await client.post(
        "/api/v1/reports/generate",
        json={
            "format": "html",
            "occurrence_ids": occ_ids,
            "selected_fields": [*strict_fields, "status_ordem"],
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_with_status.status_code == 200
    assert "Status SAP da Ordem" in r_with_status.text
    assert "StatusSecreto" in r_with_status.text

    # 4. Ingest & reprocess PDF with PANE automatically sets flag_relevante=True
    with tempfile.TemporaryDirectory() as tmpdir:
        pdf_path = Path(tmpdir) / "pane_auto_relevant.pdf"
        doc = fitz.open()
        pg = doc.new_page(width=595, height=842)
        pg.insert_text((42.5, 40), "Manut.Corr.-Mau func 900005777888 PANE TESTE AUTO RELEVANTE", fontsize=8.5)
        pg.insert_text((42.5, 52), "Imediato", fontsize=8.5)
        pg.insert_text((42.5, 74), "Manutenção Corr. - 900040777888 PANE TESTE AUTO RELEVANTE", fontsize=8.5)
        pg.insert_text((42.5, 102), "Data da abertura: 08.12.2026  Grupo de planejamento : 058 / AT00", fontsize=8.5)
        pg.insert_text((42.5, 114), "Creation Time : 10:15:00  Reportado por : STGEET01", fontsize=8.5)
        pg.insert_text((42.5, 126), "Turno : Turno A  Reportado por (pessoa) : TECNICO TESTE", fontsize=8.5)
        pg.insert_text((42.5, 142), "Posição funcional : BT-ST-SLM1-01-04-02-01-04", fontsize=8.5)
        pg.insert_text((42.5, 160), "Início da avaria: 08.12.2026 10:15:00  Fim da avaria: 08.12.2026 11:00:00", fontsize=8.5)
        pg.insert_text((42.5, 174), "Duração da parada: 45,00 MIN", fontsize=8.5)
        doc.save(str(pdf_path))
        doc.close()

        async with async_session_factory() as db:
            pdf_doc, created, _, st = await ingest_pdf_file(db, pdf_path, "pane_auto_relevant.pdf")
            assert st == "created" and created == 1
            occ_res = await db.execute(select(Occurrence).where(Occurrence.numero_nota == "900005777888"))
            ingested = occ_res.scalar_one()
            assert ingested.teve_pane is True
            assert ingested.flag_relevante is True

            # Even if flag_relevante were manually false before reprocess, reprocess restores True on PANE
            ingested.flag_relevante = False
            await db.commit()
            rep = await reprocess_pdf_document(db, pdf_doc)
            assert rep["status"] == "reprocessed"
            await db.refresh(ingested)
            assert ingested.flag_relevante is True


@pytest.mark.asyncio
async def test_custom_report_branding_logo_date_divergence_and_pdf_visual_fixes(client: AsyncClient):
    """Regression coverage for #178/#179:
    1. Settings logo validation (422 invalid/oversized) and persistence of branding metadata.
    2. Embedded PNG logo + custom masthead (system_name, company_name, department, author_name) across PDF/HTML/XLSX/JSON/WhatsApp/Markdown.
    3. Date divergence >= 30d observation exposed neutrally in /occurrences and across all report formats.
    4. Defensive scrubbing of SAP status pollution in _pf_description, zero orphan '|' in PDF badges, and KeepTogether stability.
    """
    import base64
    from app.services.report_generator import _pf_description

    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
        headers={"X-ATC-Client": "web"},
    )
    assert login_resp.status_code == 200
    cookies = login_resp.cookies
    headers = {"X-ATC-Client": "web"}

    # 1. Invalid logo MIME rejected with 422
    r_bad_logo = await client.put(
        "/api/v1/settings",
        json={"report_logo_data_url": "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="},
        cookies=cookies,
        headers=headers,
    )
    assert r_bad_logo.status_code == 422

    # Valid tiny PNG generated via PyMuPDF Pixmap
    pix = fitz.Pixmap(fitz.csRGB, (0, 0, 24, 24), False)
    pix.clear_with(200)
    png_b64 = base64.b64encode(pix.tobytes("png")).decode("ascii")
    logo_data_url = f"data:image/png;base64,{png_b64}"

    r_set = await client.put(
        "/api/v1/settings",
        json={
            "report_system_name": "Vision Plant Pro",
            "report_company_name": "Aciaria & Laminação Sul",
            "report_department": "Manutenção Elétrica ATC",
            "report_author_default": "Eng. Confiabilidade",
            "report_logo_data_url": logo_data_url,
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_set.status_code == 200
    assert r_set.json()["report_system_name"] == "Vision Plant Pro"
    assert r_set.json()["report_logo_data_url"] == logo_data_url

    # 2. Seed occurrence with +312d date divergence & polluted SAP short desc in DB
    async with async_session_factory() as db:
        occ_div = Occurrence(
            unique_sap_key="BR-OBS-312D",
            tipo_ocorrencia="CORRETIVA",
            numero_nota="900004416133",
            numero_ordem="900035258031",
            titulo="FALHA VALVULA DIVERGENCIA +312D",
            especialidade="ELETRICA",
            arvore_planta="CCS1",
            posicao_funcional="BT-ST-CCS1-05-11-01-7H",
            descricao_curta_objeto="SENSOR PRESSAO Ordem Programada Material e Ferramentas disponi Ordem Confirmada",
            data_abertura=date(2026, 1, 5),
            abertura_timestamp=datetime(2026, 1, 5, 12, 24),
            ultima_confirmacao_em=datetime(2026, 11, 13, 15, 14),
            teve_pane=True,
            duracao_pane_min=24.0,
            flag_relevante=True,
        )
        db.add(occ_div)
        await db.commit()
        occ_id = occ_div.id

    assert _pf_description(occ_div) == "SENSOR PRESSAO"

    # /occurrences list and detail expose date_divergence_days & date_divergence_note
    r_list = await client.get(
        "/api/v1/occurrences",
        params={"nota": "900004416133"},
        cookies=cookies,
    )
    assert r_list.status_code == 200
    item_sum = next(it for it in r_list.json()["items"] if it["id"] == occ_id)
    assert item_sum["date_divergence_days"] == 312
    assert "05/01/2026" in item_sum["date_divergence_note"]
    assert "13/11/2026" in item_sum["date_divergence_note"]

    r_detail = await client.get(f"/api/v1/occurrences/{occ_id}", cookies=cookies)
    assert r_detail.status_code == 200
    assert r_detail.json()["date_divergence_days"] == 312

    # 3. Generate reports across all formats with branding & divergence check
    common_fields = ["nota_ordem", "posicao_funcional", "titulo_resumo", "pane", "turno_abertura", "especialidade"]
    for fmt in ("pdf", "html", "xlsx", "csv", "json", "whatsapp", "markdown"):
        r_gen = await client.post(
            "/api/v1/reports/generate",
            json={
                "format": fmt,
                "occurrence_ids": [occ_id],
                "selected_fields": common_fields,
                "header_title": "Relatório Executivo de Turno",
                "subtitle": "Auditoria Diária",
                "include_logo": True,
            },
            cookies=cookies,
            headers=headers,
        )
        assert r_gen.status_code == 200, f"{fmt} failed: {r_gen.text}"

        if fmt == "pdf":
            pdf_doc = fitz.open(stream=r_gen.content, filetype="pdf")
            assert len(pdf_doc) >= 1
            # Logo embedded as image XObject on first page
            assert len(pdf_doc[0].get_images()) >= 1
            pdf_text = "\n".join(p.get_text() for p in pdf_doc)
            assert "VISION PLANT PRO" in pdf_text
            assert "ACIARIA & LAMINAÇÃO SUL" in pdf_text
            assert "Eng. Confiabilidade" in pdf_text
            assert "Relatório Executivo de Turno" in pdf_text
            assert "Obs. Data (Informativo):" in pdf_text
            assert "+312d" in pdf_text
            assert "Ordem Programada" not in pdf_text
            assert "Material e Ferramentas" not in pdf_text
            # Verify no trailing/orphan '|' in badge lines
            for line in pdf_text.splitlines():
                assert not line.strip().endswith("|")
        elif fmt == "html":
            ht = r_gen.text
            assert 'class="masthead-logo"' in ht
            assert logo_data_url in ht
            assert "Vision Plant Pro" in ht
            assert "Aciaria &amp; Laminação Sul" in ht
            assert "Eng. Confiabilidade" in ht
            assert "Obs. Data (Informativo):" in ht
            assert "+312d" in ht
            assert "Ordem Programada" not in ht
        elif fmt == "xlsx":
            wb = openpyxl.load_workbook(io.BytesIO(r_gen.content))
            ws = wb["Ocorrências"]
            sheet_txt = "\n".join(
                str(ws.cell(row=r, column=c).value or "")
                for r in range(1, ws.max_row + 1)
                for c in range(1, ws.max_column + 1)
            )
            assert "Vision Plant Pro" in sheet_txt
            assert "Eng. Confiabilidade" in sheet_txt
            assert "Observação de Data" in sheet_txt
            assert "+312d" in sheet_txt
            ws_kpi = wb["Resumo KPIs"]
            kpi_txt = "\n".join(str(ws_kpi.cell(row=r, column=c).value or "") for r in range(1, 10) for c in (1, 2))
            assert "Manutenção Elétrica ATC" in kpi_txt
        elif fmt == "csv":
            csv_txt = r_gen.content.decode("utf-8-sig")
            assert "Observação de Data" in csv_txt
            assert "+312d" in csv_txt
        elif fmt == "json":
            jd = r_gen.json()
            assert jd["brand"]["system_name"] == "Vision Plant Pro"
            assert jd["brand"]["author_name"] == "Eng. Confiabilidade"
            assert jd["items"][0]["date_divergence_days"] == 312
            assert "+312d" in jd["items"][0]["date_divergence_note"]
        else:
            txt = r_gen.json()["text"]
            assert "Vision Plant Pro" in txt
            assert "Eng. Confiabilidade" in txt
            assert "Obs. Data" in txt
            assert "+312d" in txt

