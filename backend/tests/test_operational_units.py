from __future__ import annotations

import csv
import io
import tempfile
from datetime import date, datetime, time
from pathlib import Path

import openpyxl
import pymupdf as fitz
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import settings
from app.core.security import hash_password
from app.db.models import (
    FunctionalLocation,
    Occurrence,
    OperationalUnit,
    OperationalUnitRule,
    User,
)
from app.services.functional_location_service import learn_functional_locations_batch
from app.services.occurrence_service import ingest_pdf_file, reprocess_pdf_document
from app.services.operational_unit_service import (
    resolve_fl_to_unit,
    rule_matches_fl,
)
from tests.conftest import TestSessionLocal


def _make_sap_pdf(path: Path, nota: str, ordem: str, titulo: str, pf: str) -> None:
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
    pg.insert_text((42.5, 142), f"Posição funcional : {pf}", fontsize=8.5)
    pg.insert_text((42.5, 160), "Descrição longa da notificação", fontsize=8.5)
    pg.insert_text((42.5, 172), "Equipamento em falha operacional.", fontsize=8.5)
    doc.save(str(path))
    doc.close()


def test_rule_matching_segment_boundaries_and_precedence():
    # Segment boundary safety: SLM1-1 MUST NOT match SLM1-10
    assert rule_matches_fl("BT-ST-SLM1-1", "BT-ST-SLM1-1", "prefix") is True
    assert rule_matches_fl("BT-ST-SLM1-1-02", "BT-ST-SLM1-1", "prefix") is True
    assert rule_matches_fl("bt-st-slm1-1-02 ", "BT-ST-SLM1-1", "prefix") is True
    assert rule_matches_fl("BT-ST-SLM1-10-01", "BT-ST-SLM1-1", "prefix") is False

    # Exact match only matches exact string
    assert rule_matches_fl("BT-ST-COM0-CR-05-CA", "BT-ST-COM0-CR-05-CA", "exact") is True
    assert rule_matches_fl("BT-ST-COM0-CR-05-CA-01", "BT-ST-COM0-CR-05-CA", "exact") is False

    # Precedence ordering test with in-memory model objects
    u_rh01 = OperationalUnit(id="u1", code="RH01", name="Roda 01", sort_order=1, is_active=True)
    u_sub = OperationalUnit(id="u2", code="SUB01", name="Sub 01", sort_order=5, is_active=True)
    u_exact = OperationalUnit(id="u3", code="EXACT01", name="Exact 01", sort_order=10, is_active=True)

    r_short = OperationalUnitRule(
        id="r1", operational_unit_id="u1", fl_pattern="BT-ST-SLM1-01", match_type="prefix", priority=10
    )
    r_long = OperationalUnitRule(
        id="r2", operational_unit_id="u2", fl_pattern="BT-ST-SLM1-01-05", match_type="prefix", priority=0
    )
    r_exact = OperationalUnitRule(
        id="r3", operational_unit_id="u3", fl_pattern="BT-ST-SLM1-01-05-01", match_type="exact", priority=0
    )

    from app.services.operational_unit_service import rule_precedence_key

    pairs = sorted(
        [(u_rh01, r_short), (u_sub, r_long), (u_exact, r_exact)],
        key=lambda p: rule_precedence_key(p[0], p[1]),
    )
    assert resolve_fl_to_unit("BT-ST-SLM1-01-02", pairs).code == "RH01"
    assert resolve_fl_to_unit("BT-ST-SLM1-01-05-99", pairs).code == "SUB01"
    assert resolve_fl_to_unit("BT-ST-SLM1-01-05-01", pairs).code == "EXACT01"
    assert resolve_fl_to_unit("BT-ST-SLM1-10-01", pairs) is None


@pytest.mark.asyncio
async def test_operational_units_crud_sync_filters_dashboards_and_7_exports(client: AsyncClient):
    # Create non-admin operator to verify RBAC enforcement
    async with TestSessionLocal() as db:
        op_user = User(
            email="operator-ou@vision.fk.adm.br",
            name="Operador OU",
            hashed_password=hash_password("Operador123!"),
            is_admin=False,
        )
        db.add(op_user)

        occs = [
            Occurrence(
                unique_sap_key="OU-RH01-SLM",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="920000000001",
                numero_ordem="820000000001",
                titulo="OU-ITEM-RH01-SLM",
                arvore_planta="SLM1",
                posicao_funcional="BT-ST-SLM1-01-02-01",
                data_abertura=date(2026, 12, 6),
                hora_abertura=time(8, 0),
                abertura_timestamp=datetime(2026, 12, 6, 8, 0),
                teve_pane=True,
                duracao_pane_min=40.0,
            ),
            Occurrence(
                unique_sap_key="OU-RH01-CROSS",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="920000000002",
                numero_ordem="820000000002",
                titulo="OU-ITEM-RH01-CROSS",
                arvore_planta="COM0",
                posicao_funcional="BT-ST-COM0-CR-05-CA",
                data_abertura=date(2026, 12, 7),
                hora_abertura=time(9, 0),
                abertura_timestamp=datetime(2026, 12, 7, 9, 0),
                teve_pane=True,
                duracao_pane_min=20.0,
            ),
            Occurrence(
                unique_sap_key="OU-RH02",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="920000000003",
                numero_ordem="820000000003",
                titulo="OU-ITEM-RH02",
                arvore_planta="SLM1",
                posicao_funcional="BT-ST-SLM1-02-04-01",
                data_abertura=date(2026, 12, 7),
                hora_abertura=time(10, 0),
                abertura_timestamp=datetime(2026, 12, 7, 10, 0),
                teve_pane=True,
                duracao_pane_min=60.0,
            ),
            Occurrence(
                unique_sap_key="OU-IRUT",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="920000000004",
                numero_ordem="820000000004",
                titulo="OU-ITEM-IRUT",
                arvore_planta="SLM1",
                posicao_funcional="BT-ST-SLM1-81-01-01",
                data_abertura=date(2026, 12, 7),
                hora_abertura=time(11, 0),
                abertura_timestamp=datetime(2026, 12, 7, 11, 0),
                teve_pane=False,
            ),
            Occurrence(
                unique_sap_key="OU-SEG-10",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="920000000005",
                numero_ordem="820000000005",
                titulo="OU-ITEM-SEG10",
                arvore_planta="SLM1",
                posicao_funcional="BT-ST-SLM1-10-01-01",
                data_abertura=date(2026, 12, 7),
                hora_abertura=time(12, 0),
                abertura_timestamp=datetime(2026, 12, 7, 12, 0),
                teve_pane=False,
            ),
            Occurrence(
                unique_sap_key="OU-NOLOC",
                tipo_ocorrencia="CORRETIVA",
                numero_nota="920000000006",
                numero_ordem="820000000006",
                titulo="OU-ITEM-NOLOC",
                arvore_planta=None,
                posicao_funcional=None,
                data_abertura=date(2026, 12, 7),
                hora_abertura=time(13, 0),
                abertura_timestamp=datetime(2026, 12, 7, 13, 0),
                teve_pane=False,
            ),
        ]
        db.add_all(occs)
        await learn_functional_locations_batch(
            db,
            [
                {"code": "BT-ST-SLM1-01-02-01", "arvore_planta": "SLM1"},
                {"code": "BT-ST-COM0-CR-05-CA", "arvore_planta": "COM0"},
                {"code": "BT-ST-SLM1-02-04-01", "arvore_planta": "SLM1"},
                {"code": "BT-ST-SLM1-81-01-01", "arvore_planta": "SLM1"},
                {"code": "BT-ST-SLM1-10-01-01", "arvore_planta": "SLM1"},
            ],
        )
        await db.commit()
        occ_ids = [o.id for o in occs]

    headers = {"X-ATC-Client": "web"}

    # Non-admin blocked from mutating /operational-units
    op_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "operator-ou@vision.fk.adm.br", "password": "Operador123!"},
    )
    assert op_login.status_code == 200
    r_forbid = await client.post(
        "/api/v1/operational-units",
        json={"code": "RH01", "name": "Unidade RH01"},
        cookies=op_login.cookies,
        headers=headers,
    )
    assert r_forbid.status_code == 403

    # Admin login
    adm_login = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
    )
    cookies = adm_login.cookies

    # Create RH01 (sort_order=1), RH02 (sort_order=2), IRUT (sort_order=3)
    # Note IRUT is alphabetically BEFORE RH01, verifying sort_order takes precedence over alphabetical!
    r_rh01 = await client.post(
        "/api/v1/operational-units",
        json={
            "code": "rh01",
            "name": "Roda Híbrida 01",
            "color": "#0ea5e9",
            "sort_order": 1,
            "rules": [
                {"fl_pattern": "BT-ST-SLM1-01", "match_type": "prefix"},
                {"fl_pattern": "BT-ST-COM0-CR-05-CA", "match_type": "exact"},
            ],
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_rh01.status_code == 201
    rh01 = r_rh01.json()
    assert rh01["code"] == "RH01"
    assert rh01["occurrence_count"] == 2  # SLM1-01 + cross-branch COM0!

    # Duplicate code returns 409
    r_dup = await client.post(
        "/api/v1/operational-units",
        json={"code": "RH01", "name": "Dup"},
        cookies=cookies,
        headers=headers,
    )
    assert r_dup.status_code == 409

    r_rh02 = await client.post(
        "/api/v1/operational-units",
        json={"code": "RH02", "name": "Roda Híbrida 02", "color": "#10b981", "sort_order": 2},
        cookies=cookies,
        headers=headers,
    )
    assert r_rh02.status_code == 201
    rh02_id = r_rh02.json()["id"]

    r_add_rh02 = await client.post(
        f"/api/v1/operational-units/{rh02_id}/rules",
        json={"rules": [{"fl_pattern": "BT-ST-SLM1-02", "match_type": "prefix"}]},
        cookies=cookies,
        headers=headers,
    )
    assert r_add_rh02.status_code == 200
    assert r_add_rh02.json()["occurrence_count"] == 1

    r_irut = await client.post(
        "/api/v1/operational-units",
        json={
            "code": "IRUT",
            "name": "Utilidades",
            "color": "#f59e0b",
            "sort_order": 3,
            "rules": [{"fl_pattern": "BT-ST-SLM1-81", "match_type": "prefix"}],
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_irut.status_code == 201
    assert r_irut.json()["occurrence_count"] == 1

    # Segment-boundary rule test: add BT-ST-SLM1-1 to RH01 via preview -> must NOT match SLM1-10!
    r_prev_seg = await client.post(
        "/api/v1/operational-units/preview-matches",
        json={"fl_pattern": "BT-ST-SLM1-1", "match_type": "prefix"},
        cookies=cookies,
        headers=headers,
    )
    assert r_prev_seg.status_code == 200
    assert r_prev_seg.json()["matched_occurrences"] == 0

    # Conflict preview test: preview BT-ST-SLM1 overlaps RH01, RH02, IRUT!
    r_prev_conf = await client.post(
        "/api/v1/operational-units/preview-matches",
        json={"fl_pattern": "BT-ST-SLM1", "match_type": "prefix"},
        cookies=cookies,
        headers=headers,
    )
    assert r_prev_conf.status_code == 200
    prev_data = r_prev_conf.json()
    assert prev_data["matched_occurrences"] == 4
    conflict_codes = {c["unit_code"] for c in prev_data["conflicts"]}
    assert {"RH01", "RH02", "IRUT"}.issubset(conflict_codes)

    # Functional Location tree includes area_operacional and operational_unit_color badges
    r_tree = await client.get("/api/v1/functional-locations/tree", cookies=cookies)
    assert r_tree.status_code == 200
    flat_tree: dict[str, dict] = {}

    def walk(nodes):
        for n in nodes:
            flat_tree[n["full_code"]] = n
            walk(n.get("children", []))

    walk(r_tree.json())
    assert flat_tree["BT-ST-SLM1-01-02-01"]["area_operacional"] == "RH01"
    assert flat_tree["BT-ST-SLM1-01-02-01"]["operational_unit_color"] == "#0ea5e9"
    assert flat_tree["BT-ST-COM0-CR-05-CA"]["area_operacional"] == "RH01"
    assert flat_tree["BT-ST-SLM1-02-04-01"]["area_operacional"] == "RH02"
    assert flat_tree["BT-ST-SLM1-81-01-01"]["area_operacional"] == "IRUT"
    assert flat_tree["BT-ST-SLM1-10-01-01"]["area_operacional"] is None

    # Occurrences API filtering by areas_operacionais (cross-branch included)
    r_occ_rh01 = await client.get("/api/v1/occurrences?areas_operacionais=RH01", cookies=cookies)
    assert r_occ_rh01.status_code == 200
    rh01_items = r_occ_rh01.json()["items"]
    assert len(rh01_items) == 2
    assert {x["titulo"] for x in rh01_items} == {"OU-ITEM-RH01-SLM", "OU-ITEM-RH01-CROSS"}
    assert all(x["area_operacional"] == "RH01" for x in rh01_items)

    # Dashboard KPIs include by_area_operacional and mttr_by_area_operacional in configured sort_order
    r_kpi = await client.get("/api/v1/dashboards/kpis", cookies=cookies)
    assert r_kpi.status_code == 200
    kpis = r_kpi.json()
    area_labels = [x["area"] for x in kpis["by_area_operacional"]]
    assert area_labels == ["RH01", "RH02", "IRUT", "SLM1", "OUTRA"]
    rh01_kpi = kpis["by_area_operacional"][0]
    assert rh01_kpi["count"] == 2
    assert rh01_kpi["pane_min"] == 60.0
    mttr_labels = [x["area"] for x in kpis["mttr_by_area_operacional"]]
    assert mttr_labels == ["RH01", "RH02"]
    assert kpis["mttr_by_area_operacional"][0]["mttr_min"] == 30.0
    assert kpis["mttr_by_area_operacional"][1]["mttr_min"] == 60.0

    # Filtered dashboard KPIs by areas_operacionais=RH01
    r_kpi_rh01 = await client.get("/api/v1/dashboards/kpis?areas_operacionais=RH01", cookies=cookies)
    assert r_kpi_rh01.status_code == 200
    assert r_kpi_rh01.json()["total"] == 2
    assert r_kpi_rh01.json()["pane_total_min"] == 60.0

    # Report fields expose area_operacional default=True
    r_fields = await client.get("/api/v1/report-fields", cookies=cookies)
    assert r_fields.status_code == 200
    assert any(f["key"] == "area_operacional" and f["default"] is True for f in r_fields.json())

    # All 7 export formats support grouping_field="area_operacional" ordered by sort_order
    # Expected item sequence:
    # 1) RH01 (sort_order=1): COM0 before SLM1 (natural tree COM0 < SLM1) -> OU-ITEM-RH01-CROSS, OU-ITEM-RH01-SLM
    # 2) RH02 (sort_order=2): OU-ITEM-RH02
    # 3) IRUT (sort_order=3): OU-ITEM-IRUT
    # 4) fallback SLM1: OU-ITEM-SEG10
    # 5) Sem Área: OU-ITEM-NOLOC
    expected_items = [
        "OU-ITEM-RH01-CROSS",
        "OU-ITEM-RH01-SLM",
        "OU-ITEM-RH02",
        "OU-ITEM-IRUT",
        "OU-ITEM-SEG10",
        "OU-ITEM-NOLOC",
    ]
    expected_groups = [
        "Grupo: RH01 — Roda Híbrida 01",
        "Grupo: RH02 — Roda Híbrida 02",
        "Grupo: IRUT — Utilidades",
        "Grupo: SLM1",
        "Grupo: Sem Área",
    ]
    selected = ["nota_ordem", "area_operacional", "posicao_funcional", "titulo_resumo"]

    def assert_subseq(text: str, markers: list[str], ctx: str):
        pos = [text.index(m) for m in markers]
        assert pos == sorted(pos), f"Mismatch in {ctx}: {pos}"

    for fmt in ("pdf", "xlsx", "csv", "html", "json", "whatsapp", "markdown"):
        resp = await client.post(
            "/api/v1/reports/generate",
            json={
                "format": fmt,
                "occurrence_ids": occ_ids,
                "filters": {"sort": "arvore_abertura_asc"},
                "selected_fields": selected,
                "grouping_field": "area_operacional",
            },
            cookies=cookies,
            headers=headers,
        )
        assert resp.status_code == 200, f"{fmt} failed: {resp.text}"
        if fmt == "json":
            data = resp.json()
            assert [it["titulo"] for it in data["items"]] == expected_items
            assert data["items"][0]["area_operacional"] == "RH01"
            assert data["items"][0]["group"] == "RH01 — Roda Híbrida 01"
        elif fmt == "csv":
            rows_csv = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig")), delimiter=";"))
            assert_subseq("\n".join(" | ".join(r) for r in rows_csv[1:]), expected_items, "csv")
        elif fmt == "xlsx":
            wb = openpyxl.load_workbook(io.BytesIO(resp.content))
            ws = wb["Ocorrências"]
            sheet_text = "\n".join(
                " | ".join(str(ws.cell(row=r, column=c).value or "") for c in range(1, len(selected) + 1))
                for r in range(4, 4 + len(expected_items))
            )
            assert_subseq(sheet_text, expected_items, "xlsx")
        elif fmt == "pdf":
            pdf_text = "\n".join(p.get_text() for p in fitz.open(stream=resp.content, filetype="pdf"))
            assert_subseq(pdf_text, expected_groups, "pdf groups")
            assert_subseq(pdf_text, expected_items, "pdf items")
        elif fmt == "html":
            assert_subseq(resp.text, expected_groups, "html groups")
            assert_subseq(resp.text, expected_items, "html items")
        else:
            txt = resp.json()["text"]
            assert_subseq(txt, expected_groups, f"{fmt} groups")
            assert_subseq(txt, expected_items, f"{fmt} items")

    # Test auto-sync when deleting a rule or unit, and explicit POST /sync
    r_list = await client.get("/api/v1/operational-units", cookies=cookies)
    rh01_full = next(u for u in r_list.json() if u["code"] == "RH01")
    cross_rule_id = next(r["id"] for r in rh01_full["rules"] if r["fl_pattern"] == "BT-ST-COM0-CR-05-CA")
    r_del_rule = await client.delete(
        f"/api/v1/operational-units/rules/{cross_rule_id}", cookies=cookies, headers=headers
    )
    assert r_del_rule.status_code == 200
    r_after_del = await client.get("/api/v1/occurrences?areas_operacionais=RH01", cookies=cookies)
    assert len(r_after_del.json()["items"]) == 1

    # Re-test PATCH unit sort_order + ingest & reprocess hook
    with tempfile.TemporaryDirectory() as tmpdir:
        pdf_path = Path(tmpdir) / "ou_ingest_test.pdf"
        _make_sap_pdf(
            pdf_path,
            nota="900005991122",
            ordem="900040991122",
            titulo="Teste Ingest OU",
            pf="BT-ST-SLM1-02-99-01",
        )
        async with TestSessionLocal() as db:
            pdf_doc, created, _, st = await ingest_pdf_file(db, pdf_path, "ou_ingest_test.pdf")
            assert st == "created" and created == 1
            res = await db.execute(select(Occurrence).where(Occurrence.numero_nota == "900005991122"))
            occ_ingested = res.scalar_one()
            assert occ_ingested.area_operacional == "RH02"

            # Add higher-precedence rule on IRUT matching BT-ST-SLM1-02-99, reprocess document -> updates to IRUT
            irut_obj = (
                await db.execute(select(OperationalUnit).where(OperationalUnit.code == "IRUT"))
            ).scalar_one()
            db.add(
                OperationalUnitRule(
                    operational_unit_id=irut_obj.id,
                    fl_pattern="BT-ST-SLM1-02-99",
                    match_type="prefix",
                    priority=0,
                )
            )
            await db.commit()
            rep = await reprocess_pdf_document(db, pdf_doc)
            assert rep["status"] == "reprocessed"
            await db.refresh(occ_ingested)
            assert occ_ingested.area_operacional == "IRUT"

    r_sync = await client.post("/api/v1/operational-units/sync", cookies=cookies, headers=headers)
    assert r_sync.status_code == 200
    assert r_sync.json()["ok"] is True
    assert r_sync.json()["total_scanned"] >= 7

    # Delete RH02 -> cascades rules and clears operational_unit_id on previously matched occurrences
    r_del_unit = await client.delete(f"/api/v1/operational-units/{rh02_id}", cookies=cookies, headers=headers)
    assert r_del_unit.status_code == 200
    r_list_end = await client.get("/api/v1/operational-units", cookies=cookies)
    assert all(u["code"] != "RH02" for u in r_list_end.json())


def test_alembic_upgrade_head_idempotent_after_create_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Simulates LXC update.sh collision: DB stamped at c2d3e4f5a6b7 receives Base.metadata.create_all
    and lifespan column migrations BEFORE `alembic upgrade head` runs (`d4e5f6a7b8c9` -> `e5f6a7b8c9d0`).
    """
    import asyncio
    import sqlite3
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect
    from sqlalchemy.ext.asyncio import create_async_engine
    from app.db.models import Base

    backend_dir = Path(__file__).resolve().parents[1]
    db_file = tmp_path / "lxc_alembic_collision.db"
    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")

    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))

    # 1. Start from pre-upgrade revision c2d3e4f5a6b7
    command.upgrade(cfg, "c2d3e4f5a6b7")

    # 2. Simulate new backend container booting first (create_all creates new tables + columns)
    async def _run_create_all() -> None:
        eng = create_async_engine(settings.DATABASE_URL)
        try:
            async with eng.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
        finally:
            await eng.dispose()

    asyncio.run(_run_create_all())

    # 3. Run alembic upgrade head over already-created tables/columns -> must not fail
    command.upgrade(cfg, "head")

    with sqlite3.connect(db_file) as con:
        version = con.execute("SELECT version_num FROM alembic_version").fetchone()
        assert version is not None and version[0] == "e5f6a7b8c9d0"

    # 4. Verify downgrade -> re-upgrade path also works cleanly
    command.downgrade(cfg, "c2d3e4f5a6b7")
    command.upgrade(cfg, "head")

    with sqlite3.connect(db_file) as con:
        version_after = con.execute("SELECT version_num FROM alembic_version").fetchone()
        assert version_after is not None and version_after[0] == "e5f6a7b8c9d0"
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"operational_units", "operational_unit_rules"}.issubset(tables)
        occ_cols = {r[1] for r in con.execute("PRAGMA table_info(occurrences)").fetchall()}
        assert {"operational_unit_id", "area_operacional"}.issubset(occ_cols)
        rt_cols = {r[1] for r in con.execute("PRAGMA table_info(report_templates)").fetchall()}
        assert {
            "orientation",
            "page_break_per_group",
            "layout_mode",
            "show_kpis",
            "hide_empty_fields",
        }.issubset(rt_cols)


@pytest.mark.asyncio
async def test_tree_prefix_underscore_trailing_dash_and_dynamic_area_rules_with_presets(client: AsyncClient):
    """Regression test for quick filters & tree prefix child omission:
    - Trailing '-' and '/' normalization in operational unit rules & fl_prefixes
    - Literal '_' in FL codes (e.g. BT-ST-SLM1_AREA) must NOT suppress trailing '%' or match unrelated chars
    - Deep descendants (BT-ST-SLM1-01 -> BT-ST-SLM1-01-04-02-01-04) always match
    - Preset CRUD persists areas_operacionais and filters match unsynced NULL/'' area_operacional via active rules
    """
    from app.db.models import FilterPreset

    # 1. Trailing '-' and '/' normalization in rule_matches_fl
    assert rule_matches_fl("BT-ST-SLM1-01-04-02-01-04", "BT-ST-SLM1-01-", "prefix") is True
    assert rule_matches_fl("BT/ST/SLM1/01/04/02", "BT-ST-SLM1-01/", "prefix") is True
    assert rule_matches_fl("BT-ST-SLM1-01", "BT-ST-SLM1-01-", "prefix") is True
    assert rule_matches_fl("BT-ST-SLM1-10-01", "BT-ST-SLM1-1-", "prefix") is False

    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.ADMIN_EMAIL, "password": settings.ADMIN_PASSWORD},
        headers={"X-ATC-Client": "web"},
    )
    assert login_resp.status_code == 200
    cookies = login_resp.cookies
    headers = {"X-ATC-Client": "web"}

    # 2. Seed operational unit + unsynced NULL / '' occurrences + literal '_' FLs
    async with TestSessionLocal() as db:
        unit = OperationalUnit(
            code="AREA_TREE_TEST",
            name="Área Árvore Teste",
            color="#0ea5e9",
            sort_order=50,
            is_active=True,
        )
        db.add(unit)
        await db.flush()
        db.add(
            OperationalUnitRule(
                operational_unit_id=unit.id,
                fl_pattern="BT-ST-SLM1-01-",
                match_type="prefix",
                priority=10,
            )
        )
        db.add(
            OperationalUnitRule(
                operational_unit_id=unit.id,
                fl_pattern="BT-ST-SLM1_SUB",
                match_type="prefix",
                priority=10,
            )
        )

        # Unsynced occurrences (area_operacional is None or "") directly below tree nodes
        db.add_all(
            [
                Occurrence(
                    unique_sap_key="TREE-DEEP-CHILD",
                    tipo_ocorrencia="CORRETIVA",
                    numero_nota="930000000001",
                    numero_ordem="830000000001",
                    titulo="DEEP-CHILD-MATCH",
                    arvore_planta="SLM1",
                    posicao_funcional="BT-ST-SLM1-01-04-02-01-04",
                    area_operacional=None,
                    data_abertura=date(2026, 12, 7),
                    abertura_timestamp=datetime(2026, 12, 7, 8, 0),
                    flag_relevante=False,
                ),
                Occurrence(
                    unique_sap_key="TREE-EMPTY-AREA",
                    tipo_ocorrencia="CORRETIVA",
                    numero_nota="930000000002",
                    numero_ordem="830000000002",
                    titulo="EMPTY-AREA-SLASH-CHILD",
                    arvore_planta="SLM1",
                    posicao_funcional="BT/ST/SLM1/01/05/01",
                    area_operacional="   ",
                    data_abertura=date(2026, 12, 7),
                    abertura_timestamp=datetime(2026, 12, 7, 9, 0),
                    flag_relevante=True,
                ),
                Occurrence(
                    unique_sap_key="TREE-UNDERSCORE-CHILD",
                    tipo_ocorrencia="CORRETIVA",
                    numero_nota="930000000003",
                    numero_ordem="830000000003",
                    titulo="UNDERSCORE-CHILD-MATCH",
                    arvore_planta="SLM1",
                    posicao_funcional="BT-ST-SLM1_SUB-02-01",
                    area_operacional=None,
                    data_abertura=date(2026, 12, 7),
                    abertura_timestamp=datetime(2026, 12, 7, 10, 0),
                ),
                Occurrence(
                    unique_sap_key="TREE-UNDERSCORE-DECOY",
                    tipo_ocorrencia="CORRETIVA",
                    numero_nota="930000000004",
                    numero_ordem="830000000004",
                    titulo="UNDERSCORE-DECOY-MUST-NOT-MATCH",
                    arvore_planta="SLM1",
                    posicao_funcional="BT-ST-SLM1XSUB-02-01",
                    area_operacional=None,
                    data_abertura=date(2026, 12, 7),
                    abertura_timestamp=datetime(2026, 12, 7, 11, 0),
                ),
            ]
        )
        await db.commit()

    # 3. fl_prefixes with literal '_' must escape '_' and match descendants
    r_under = await client.get(
        "/api/v1/occurrences",
        params={"fl_prefixes": "BT-ST-SLM1_SUB", "limit": 50},
        cookies=cookies,
    )
    assert r_under.status_code == 200
    titles_under = {it["titulo"] for it in r_under.json()["items"]}
    assert "UNDERSCORE-CHILD-MATCH" in titles_under
    assert "UNDERSCORE-DECOY-MUST-NOT-MATCH" not in titles_under

    # 4. fl_prefixes with trailing '-' matches deep child BT-ST-SLM1-01-04-02-01-04 and slash child
    r_tree = await client.get(
        "/api/v1/occurrences",
        params={"fl_prefixes": "BT-ST-SLM1-01-", "limit": 50},
        cookies=cookies,
    )
    assert r_tree.status_code == 200
    titles_tree = {it["titulo"] for it in r_tree.json()["items"]}
    assert {"DEEP-CHILD-MATCH", "EMPTY-AREA-SLASH-CHILD"}.issubset(titles_tree)

    # 5. Filter by areas_operacionais without prior sync matches NULL & whitespace-empty rows via active rules
    r_area = await client.get(
        "/api/v1/occurrences",
        params={"areas_operacionais": "AREA_TREE_TEST", "limit": 50},
        cookies=cookies,
    )
    assert r_area.status_code == 200
    titles_area = {it["titulo"] for it in r_area.json()["items"]}
    assert {"DEEP-CHILD-MATCH", "EMPTY-AREA-SLASH-CHILD", "UNDERSCORE-CHILD-MATCH"}.issubset(titles_area)
    assert "UNDERSCORE-DECOY-MUST-NOT-MATCH" not in titles_area

    # 6. Preset CRUD retains areas_operacionais and supports preset_id filtering + explicit overrides
    r_create = await client.post(
        "/api/v1/presets",
        json={
            "name": "Preset Área Dinâmica",
            "filter_payload": {
                "areas_operacionais": ["AREA_TREE_TEST"],
                "only_relevant": True,
            },
        },
        cookies=cookies,
        headers=headers,
    )
    assert r_create.status_code == 201
    preset_data = r_create.json()
    assert preset_data["filter_payload"]["areas_operacionais"] == ["AREA_TREE_TEST"]
    preset_id = preset_data["id"]

    # Calling with preset_id applies only_relevant=True + areas_operacionais
    r_preset = await client.get(
        "/api/v1/occurrences",
        params={"preset_id": preset_id, "limit": 50},
        cookies=cookies,
    )
    assert r_preset.status_code == 200
    titles_preset = {it["titulo"] for it in r_preset.json()["items"]}
    assert "EMPTY-AREA-SLASH-CHILD" in titles_preset
    assert "DEEP-CHILD-MATCH" not in titles_preset

    # Explicit only_relevant=false overrides preset's only_relevant=True cleanly
    r_preset_override = await client.get(
        "/api/v1/occurrences",
        params={"preset_id": preset_id, "only_relevant": "false", "limit": 50},
        cookies=cookies,
    )
    assert r_preset_override.status_code == 200
    titles_override = {it["titulo"] for it in r_preset_override.json()["items"]}
    assert {"DEEP-CHILD-MATCH", "EMPTY-AREA-SLASH-CHILD", "UNDERSCORE-CHILD-MATCH"}.issubset(titles_override)

    await client.delete(f"/api/v1/presets/{preset_id}", cookies=cookies, headers=headers)

