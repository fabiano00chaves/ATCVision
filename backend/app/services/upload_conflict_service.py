from __future__ import annotations

import json
import logging
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

try:
    import pymupdf as fitz
except ImportError:
    import fitz
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.db.models import (
    Occurrence,
    OccurrenceComment,
    OccurrencePdfMapping,
    PdfDocument,
)
from app.schemas.document import (
    ConflictChangedItemOut,
    ConflictDiffOut,
    ConflictExistingDocOut,
    ConflictFieldChangeOut,
    ConflictNewSummaryOut,
    DocumentConflictOut,
)
from app.services.occurrence_service import get_system_settings
from app.services.operational_unit_service import load_active_unit_rules, resolve_fl_to_unit
from app.services.pdf_extractor import (
    ExtractionResult,
    ParsedOccurrence,
    ensure_text_layer,
    extract_from_document,
)

log = logging.getLogger("atc.upload_conflicts")

_PENDING_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)


def _pending_dir() -> Path:
    return settings.STORAGE_DIR / "pending"


def resolve_pending_paths(pending_id: str) -> Tuple[Path, Path, Path]:
    clean_id = (pending_id or "").strip().lower()
    if not _PENDING_UUID_RE.match(clean_id):
        raise ValueError("Identificador de conflito pendente inválido.")
    base_dir = _pending_dir()
    base_dir.mkdir(parents=True, exist_ok=True)
    base_resolved = base_dir.resolve()
    pdf_path = (base_dir / f"{clean_id}.pdf").resolve()
    meta_path = (base_dir / f"{clean_id}.json").resolve()
    ocr_path = (base_dir / f"{clean_id}.ocr.pdf").resolve()
    for p in (pdf_path, meta_path, ocr_path):
        if not p.is_relative_to(base_resolved):
            raise ValueError("Caminho de conflito pendente inválido.")
    return pdf_path, meta_path, ocr_path


def _norm_cmp_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = re.sub(r"\s+", " ", str(val)).strip()
    return s or None


def _norm_dt_iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if getattr(dt, "tzinfo", None) is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.replace(microsecond=0).isoformat()


def _truncate_preview(val: Optional[str], limit: int = 140) -> Optional[str]:
    if val is None:
        return None
    if len(val) <= limit:
        return val
    return val[: limit - 1] + "…"


def _doc_file_size(doc: PdfDocument) -> int:
    sz = 0
    seen: Set[str] = set()
    for p in (doc.storage_path, doc.ocr_storage_path):
        if p and os.path.exists(p):
            ap = os.path.abspath(p)
            if ap in seen:
                continue
            seen.add(ap)
            try:
                sz += os.path.getsize(p)
            except OSError:
                pass
    return sz


def build_existing_doc_out(doc: PdfDocument, occ_count: int) -> ConflictExistingDocOut:
    return ConflictExistingDocOut(
        document_id=str(doc.id),
        filename=doc.filename,
        uploaded_at=doc.created_at,
        report_period_start=doc.report_period_start,
        report_period_end=doc.report_period_end,
        occurrences_count=int(occ_count or 0),
        file_size_bytes=_doc_file_size(doc),
    )


def build_upload_alerts(
    *,
    status: str,
    occurrences_extracted: int = 0,
    parse_warnings: Optional[Sequence[str]] = None,
    ocr_applied: bool = False,
    duplicate_of: Optional[ConflictExistingDocOut] = None,
    conflict: Optional[DocumentConflictOut] = None,
    error: Optional[str] = None,
) -> Tuple[str, List[str], List[str]]:
    """Returns (alert_level, alert_codes, alerts) consistently for any UploadResultItem."""
    if status == "error":
        msg = (error or "Erro no processamento do documento PDF.").strip()
        return "error", ["upload_error"], [msg]

    if status == "discarded":
        return "info", ["kept_old"], ["Upload descartado; documento antigo mantido."]

    codes: List[str] = []
    alerts: List[str] = []
    level = "none"

    def _bump(new_lvl: str) -> None:
        nonlocal level
        rank = {"none": 0, "info": 1, "warning": 2, "error": 3}
        if rank.get(new_lvl, 0) > rank.get(level, 0):
            level = new_lvl

    if status == "duplicate":
        codes.append("exact_duplicate")
        _bump("warning")
        dup_name = duplicate_of.filename if duplicate_of else "documento existente"
        alerts.append(f"Arquivo idêntico já ingerido no acervo (SHA-256 coincidente): {dup_name}.")
    else:
        if occurrences_extracted == 0:
            codes.append("zero_records")
            _bump("warning")
            alerts.append("Nenhum registro SAP PM reconhecido no documento.")
        elif occurrences_extracted < 10:
            codes.append("low_records")
            _bump("warning")
            alerts.append(
                f"Poucos registros detectados: apenas {occurrences_extracted} registro(s) (< 10). "
                "Verifique se o PDF está completo."
            )

    if status == "conflict":
        codes.append("data_conflict")
        _bump("warning")
        if conflict and conflict.reasons:
            alerts.append("Conflito detectado: " + "; ".join(conflict.reasons) + ".")
        else:
            alerts.append("Conflito detectado com documento/ocorrência já existente no acervo.")

    extra_warnings = []
    for w in parse_warnings or []:
        ws = (w or "").strip()
        if not ws:
            continue
        if occurrences_extracted == 0 and "Nenhum registro SAP PM reconhecido" in ws:
            continue
        extra_warnings.append(ws)
    if extra_warnings:
        codes.append("parse_warnings")
        _bump("warning")
        alerts.extend(extra_warnings)

    if ocr_applied:
        codes.append("ocr_applied")
        _bump("info")
        alerts.append("OCR aplicado automaticamente durante a leitura do PDF.")

    return level, codes, alerts


def _parsed_occ_snapshot(
    p: ParsedOccurrence,
    unit_rules: Sequence[Any],
) -> Dict[str, Any]:
    matched_unit = resolve_fl_to_unit(p.posicao_funcional, unit_rules) if unit_rules else None
    area_val = (matched_unit.code if matched_unit else None) or p.arvore_planta
    return {
        "unique_sap_key": p.unique_sap_key,
        "numero_nota": _norm_cmp_str(p.numero_nota),
        "numero_ordem": _norm_cmp_str(p.numero_ordem),
        "titulo": _norm_cmp_str(p.titulo) or "(sem título)",
        "status_ordem": _norm_cmp_str(p.status_ordem),
        "hh_total_minutos": int(p.hh_total_minutos or 0),
        "duracao_pane_min": round(float(p.duracao_pane_min or 0.0), 1),
        "texto_confirmacao": _norm_cmp_str(p.texto_confirmacao),
        "disciplina": _norm_cmp_str(p.especialidade) or "OUTRA",
        "area": _norm_cmp_str(area_val),
        "confirmations_count": len(p.confirmations or []),
    }


def _db_occ_snapshot(occ: Occurrence) -> Dict[str, Any]:
    area_val = getattr(occ, "area_operacional", None) or occ.arvore_planta
    return {
        "unique_sap_key": occ.unique_sap_key,
        "numero_nota": _norm_cmp_str(occ.numero_nota),
        "numero_ordem": _norm_cmp_str(occ.numero_ordem),
        "titulo": _norm_cmp_str(occ.titulo) or "(sem título)",
        "status_ordem": _norm_cmp_str(occ.status_ordem),
        "hh_total_minutos": int(occ.hh_total_minutos or 0),
        "duracao_pane_min": round(float(occ.duracao_pane_min or 0.0), 1),
        "texto_confirmacao": _norm_cmp_str(occ.texto_confirmacao),
        "disciplina": _norm_cmp_str(occ.especialidade) or "OUTRA",
        "area": _norm_cmp_str(area_val),
        "confirmations_count": len(occ.confirmations or []),
    }


_DIFF_FIELDS: List[Tuple[str, str]] = [
    ("titulo", "Título"),
    ("status_ordem", "Status Ordem"),
    ("numero_ordem", "Nº Ordem"),
    ("hh_total_minutos", "HH Total (min)"),
    ("duracao_pane_min", "Duração Pane (min)"),
    ("texto_confirmacao", "Texto Confirmação"),
    ("disciplina", "Disciplina"),
    ("area", "Área"),
    ("confirmations_count", "Qtd. Confirmações"),
]


def _diff_occ_pair(old_snap: Dict[str, Any], new_snap: Dict[str, Any]) -> List[ConflictFieldChangeOut]:
    changes: List[ConflictFieldChangeOut] = []
    for f_key, f_lbl in _DIFF_FIELDS:
        ov = old_snap.get(f_key)
        nv = new_snap.get(f_key)
        if isinstance(ov, float) and isinstance(nv, float):
            same = abs(ov - nv) < 0.05
        else:
            same = ov == nv
        if not same:
            changes.append(
                ConflictFieldChangeOut(
                    field=f_key,
                    label=f_lbl,
                    old_value=_truncate_preview(str(ov)) if ov is not None else None,
                    new_value=_truncate_preview(str(nv)) if nv is not None else None,
                )
            )
    return changes


async def inspect_pdf_for_upload_conflict(
    db: AsyncSession,
    temp_path: Path,
    filename: str,
    file_hash: str,
    file_size_bytes: int,
    *,
    conflict_mode: str = "merge",
) -> Tuple[
    ExtractionResult,
    bool,
    List[str],
    Optional[Path],
    Optional[DocumentConflictOut],
    List[str],
]:
    """Extracts the candidate PDF once and, when conflict_mode == 'ask', checks for filename,
    report-period, or SAP occurrence-level conflicts against existing PdfDocuments.
    """
    sys_settings = await get_system_settings(db)
    ocr_enabled = sys_settings.get("ocr_enabled", True)
    ocr_min_chars = sys_settings.get("ocr_min_chars_per_page", 40)
    specialty_rules = sys_settings.get("specialty_rules")

    temp_ocr_path = temp_path.parent / f"preocr_{temp_path.name}"
    viewable_path, ocr_applied, ocr_warnings = ensure_text_layer(
        temp_path, temp_ocr_path, enabled=ocr_enabled, min_chars_per_page=ocr_min_chars
    )
    pre_ocr_file = temp_ocr_path if (ocr_applied and temp_ocr_path.exists()) else None

    with fitz.open(viewable_path) as doc:
        extraction = extract_from_document(doc, specialty_rules=specialty_rules)

    all_warnings = list(ocr_warnings) + list(extraction.warnings)
    if (conflict_mode or "merge").strip().lower() != "ask":
        return extraction, bool(ocr_applied), all_warnings, pre_ocr_file, None, []

    unit_rules = await load_active_unit_rules(db)
    new_by_key: Dict[str, Dict[str, Any]] = {}
    new_by_nota: Dict[str, Dict[str, Any]] = {}
    for p_occ in extraction.occurrences:
        if not p_occ.unique_sap_key:
            continue
        snap = _parsed_occ_snapshot(p_occ, unit_rules)
        new_by_key[p_occ.unique_sap_key] = snap
        if snap["numero_nota"]:
            new_by_nota[snap["numero_nota"]] = snap

    # Load candidate existing documents matching filename OR non-null period OR overlapping occurrences
    all_docs_res = await db.execute(select(PdfDocument).where(PdfDocument.file_hash_sha256 != file_hash))
    other_docs = all_docs_res.scalars().all()

    clean_fname = filename.strip().lower()
    same_name_docs = [d for d in other_docs if (d.filename or "").strip().lower() == clean_fname]

    new_p_start = _norm_dt_iso(extraction.report_period_start)
    new_p_end = _norm_dt_iso(extraction.report_period_end)
    same_period_docs: List[PdfDocument] = []
    if new_p_start is not None and new_p_end is not None:
        for d in other_docs:
            if _norm_dt_iso(d.report_period_start) == new_p_start and _norm_dt_iso(d.report_period_end) == new_p_end:
                same_period_docs.append(d)

    # Query DB occurrences overlapping by unique_sap_key or numero_nota
    keys_list = list(new_by_key.keys())
    notas_list = list(new_by_nota.keys())
    overlapping_occs: List[Occurrence] = []
    if keys_list or notas_list:
        conds = []
        if keys_list:
            conds.append(Occurrence.unique_sap_key.in_(keys_list))
        if notas_list:
            conds.append(Occurrence.numero_nota.in_(notas_list))
        ov_res = await db.execute(
            select(Occurrence)
            .options(selectinload(Occurrence.confirmations), selectinload(Occurrence.mappings))
            .where(or_(*conds))
        )
        overlapping_occs = list(ov_res.scalars().all())

    # Map existing docs count & occurrences for same-name / same-period docs
    candidate_doc_map: Dict[str, PdfDocument] = {str(d.id): d for d in (*same_name_docs, *same_period_docs)}
    doc_occ_rows: Dict[str, List[Occurrence]] = {}
    if candidate_doc_map:
        cand_ids = list(candidate_doc_map.keys())
        m_res = await db.execute(
            select(OccurrencePdfMapping.pdf_document_id, Occurrence)
            .join(Occurrence, OccurrencePdfMapping.occurrence_id == Occurrence.id)
            .options(selectinload(Occurrence.confirmations))
            .where(OccurrencePdfMapping.pdf_document_id.in_(cand_ids))
        )
        for doc_id_raw, occ_row in m_res.all():
            doc_occ_rows.setdefault(str(doc_id_raw), []).append(occ_row)

    # Check (c): SAP field differences on overlapping occurrences
    changed_items: List[ConflictChangedItemOut] = []
    changed_doc_ids: Set[str] = set()
    matched_old_keys: Set[str] = set()
    unchanged_count = 0

    for occ_row in overlapping_occs:
        new_snap = new_by_key.get(occ_row.unique_sap_key)
        if new_snap is None and occ_row.numero_nota:
            new_snap = new_by_nota.get(occ_row.numero_nota)
        if new_snap is None:
            continue
        matched_old_keys.add(new_snap["unique_sap_key"])
        old_snap = _db_occ_snapshot(occ_row)
        changes = _diff_occ_pair(old_snap, new_snap)
        if changes:
            for m in occ_row.mappings or []:
                did = str(m.pdf_document_id)
                if did not in candidate_doc_map:
                    # Fetch lazily if needed
                    changed_doc_ids.add(did)
                else:
                    changed_doc_ids.add(did)
            if len(changed_items) < 50:
                changed_items.append(
                    ConflictChangedItemOut(
                        unique_sap_key=new_snap["unique_sap_key"],
                        numero_nota=new_snap["numero_nota"],
                        numero_ordem=new_snap["numero_ordem"],
                        titulo=new_snap["titulo"],
                        changed_fields=changes,
                    )
                )
        else:
            unchanged_count += 1

    if changed_doc_ids:
        missing_ids = [did for did in changed_doc_ids if did not in candidate_doc_map]
        if missing_ids:
            extra_res = await db.execute(select(PdfDocument).where(PdfDocument.id.in_(missing_ids)))
            for d in extra_res.scalars().all():
                candidate_doc_map[str(d.id)] = d

    # Compare occurrence key sets against same_name / same_period docs
    old_doc_occs_by_key: Dict[str, Occurrence] = {}
    for did in (*[str(d.id) for d in same_name_docs], *[str(d.id) for d in same_period_docs]):
        for occ_row in doc_occ_rows.get(did, []):
            old_doc_occs_by_key[occ_row.unique_sap_key] = occ_row

    only_in_old_keys: List[str] = []
    for old_k, old_occ in old_doc_occs_by_key.items():
        in_new = (old_k in new_by_key) or (old_occ.numero_nota and old_occ.numero_nota in new_by_nota)
        if not in_new:
            only_in_old_keys.append(old_k)

    added_keys = [k for k in new_by_key.keys() if k not in matched_old_keys]

    reasons: List[str] = []
    if same_name_docs:
        reasons.append("Mesmo nome de arquivo já cadastrado com conteúdo diferente (SHA-256 divergente)")
    if same_period_docs and (changed_items or added_keys or only_in_old_keys or len(old_doc_occs_by_key) != len(new_by_key)):
        reasons.append("Mesmo período de relatório já ingerido com divergência nos registros")
    if changed_items:
        reasons.append(f"{len(changed_items)} ocorrência(s) já existente(s) possuem alterações nos dados SAP")

    if not reasons:
        return extraction, bool(ocr_applied), all_warnings, pre_ocr_file, None, []

    # Build ExistingDocs summaries (sorted newest first)
    involved_docs: List[ConflictExistingDocOut] = []
    conflict_doc_ids: List[str] = []
    # Prioritize same_name + same_period + changed_doc_ids
    relevant_ids: Set[str] = {str(d.id) for d in same_name_docs} | {str(d.id) for d in same_period_docs} | changed_doc_ids
    doc_cnt_map: Dict[str, int] = {}
    if relevant_ids:
        cnt_res = await db.execute(
            select(OccurrencePdfMapping.pdf_document_id, func.count(OccurrencePdfMapping.id))
            .where(OccurrencePdfMapping.pdf_document_id.in_(list(relevant_ids)))
            .group_by(OccurrencePdfMapping.pdf_document_id)
        )
        doc_cnt_map = {str(r[0]): int(r[1] or 0) for r in cnt_res.all()}

    for did in relevant_ids:
        doc_obj = candidate_doc_map.get(did)
        if not doc_obj:
            continue
        conflict_doc_ids.append(did)
        involved_docs.append(build_existing_doc_out(doc_obj, doc_cnt_map.get(did, 0)))

    involved_docs.sort(
        key=lambda x: x.uploaded_at.isoformat() if x.uploaded_at else "",
        reverse=True,
    )

    pending_id = str(uuid.uuid4())
    conflict_out = DocumentConflictOut(
        pending_id=pending_id,
        reasons=reasons,
        existing_documents=involved_docs,
        new_summary=ConflictNewSummaryOut(
            filename=filename,
            file_size_bytes=file_size_bytes,
            report_period_start=extraction.report_period_start,
            report_period_end=extraction.report_period_end,
            occurrences_extracted=len(extraction.occurrences),
            ocr_applied=bool(ocr_applied),
            sample_keys=list(new_by_key.keys())[:10],
        ),
        diff_summary=ConflictDiffOut(
            added_count=len(added_keys),
            changed_count=len(changed_items),
            unchanged_count=unchanged_count,
            only_in_old_count=len(only_in_old_keys),
            added_samples=added_keys[:10],
            only_in_old_samples=only_in_old_keys[:10],
            changed_items=changed_items,
        ),
    )

    return extraction, bool(ocr_applied), all_warnings, pre_ocr_file, conflict_out, conflict_doc_ids


def save_pending_conflict(
    *,
    pending_id: str,
    temp_pdf_path: Path,
    pre_ocr_path: Optional[Path],
    filename: str,
    file_size_bytes: int,
    file_hash: str,
    conflict_doc_ids: List[str],
) -> None:
    pdf_dst, meta_dst, ocr_dst = resolve_pending_paths(pending_id)
    shutil.move(str(temp_pdf_path), str(pdf_dst))
    if pre_ocr_path and pre_ocr_path.exists():
        shutil.move(str(pre_ocr_path), str(ocr_dst))
    meta = {
        "pending_id": pending_id,
        "filename": filename,
        "original_size": file_size_bytes,
        "file_hash_sha256": file_hash,
        "conflict_doc_ids": conflict_doc_ids,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    meta_dst.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def load_pending_conflict(pending_id: str) -> Tuple[Dict[str, Any], Path, Optional[Path]]:
    pdf_path, meta_path, ocr_path = resolve_pending_paths(pending_id)
    if not meta_path.exists() or not pdf_path.exists():
        raise FileNotFoundError("Conflito pendente não encontrado ou já resolvido.")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    return meta, pdf_path, (ocr_path if ocr_path.exists() else None)


def cleanup_pending_conflict(pending_id: str) -> None:
    try:
        pdf_path, meta_path, ocr_path = resolve_pending_paths(pending_id)
    except ValueError:
        return
    for p in (pdf_path, meta_path, ocr_path):
        if p.exists():
            try:
                os.remove(p)
            except OSError:
                pass


async def extract_atc_snapshots(db: AsyncSession, doc_ids: List[str]) -> List[Dict[str, Any]]:
    """Snapshots all ATC human fields & comments for occurrences linked to doc_ids
    before old conflicting documents are replaced (decision == 'keep_new').
    """
    if not doc_ids:
        return []
    m_res = await db.execute(
        select(OccurrencePdfMapping.occurrence_id).where(
            OccurrencePdfMapping.pdf_document_id.in_(doc_ids)
        )
    )
    occ_ids = list({r[0] for r in m_res.all()})
    if not occ_ids:
        return []

    occ_res = await db.execute(
        select(Occurrence)
        .options(selectinload(Occurrence.comments))
        .where(Occurrence.id.in_(occ_ids))
    )
    snapshots: List[Dict[str, Any]] = []
    for occ in occ_res.scalars().all():
        has_human_data = any(
            [
                occ.flag_analisar,
                occ.flag_relevante,
                getattr(occ, "flag_destaque_reuniao", False),
                occ.status_atc and occ.status_atc != "NOVO",
                bool(occ.prioridade_atc),
                bool(occ.tags_customizadas),
                occ.jump_retirado_em is not None,
                occ.jump_status == "RETIRADO",
                bool(occ.comments),
            ]
        )
        if not has_human_data:
            continue
        snapshots.append(
            {
                "unique_sap_key": occ.unique_sap_key,
                "numero_nota": occ.numero_nota,
                "numero_ordem": occ.numero_ordem,
                "flag_analisar": bool(occ.flag_analisar),
                "flag_relevante": bool(occ.flag_relevante),
                "flag_destaque_reuniao": bool(getattr(occ, "flag_destaque_reuniao", False)),
                "status_atc": occ.status_atc,
                "prioridade_atc": occ.prioridade_atc,
                "tags_customizadas": list(occ.tags_customizadas or []),
                "jump_status": occ.jump_status,
                "jump_retirado_em": occ.jump_retirado_em,
                "comments": [
                    {
                        "author_id": c.author_id,
                        "author_name": c.author_name,
                        "comment_text": c.comment_text,
                        "is_action_item": bool(c.is_action_item),
                        "created_at": c.created_at,
                        "updated_at": c.updated_at,
                    }
                    for c in (occ.comments or [])
                ],
            }
        )
    return snapshots


async def reapply_atc_snapshots(
    db: AsyncSession,
    doc_id: str,
    snapshots: List[Dict[str, Any]],
) -> None:
    if not snapshots:
        return

    by_key = {s["unique_sap_key"]: s for s in snapshots if s.get("unique_sap_key")}
    by_ordem = {s["numero_ordem"]: s for s in snapshots if s.get("numero_ordem")}
    by_nota = {s["numero_nota"]: s for s in snapshots if s.get("numero_nota")}

    occ_res = await db.execute(
        select(Occurrence)
        .join(OccurrencePdfMapping, OccurrencePdfMapping.occurrence_id == Occurrence.id)
        .options(selectinload(Occurrence.comments))
        .where(OccurrencePdfMapping.pdf_document_id == doc_id)
    )
    changed = False
    for occ in occ_res.scalars().all():
        snap = (
            by_key.get(occ.unique_sap_key)
            or (by_ordem.get(occ.numero_ordem) if occ.numero_ordem else None)
            or (by_nota.get(occ.numero_nota) if occ.numero_nota else None)
        )
        if not snap:
            continue
        if snap["flag_analisar"]:
            occ.flag_analisar = True
            changed = True
        if snap["flag_relevante"]:
            occ.flag_relevante = True
            changed = True
        if snap["flag_destaque_reuniao"]:
            occ.flag_destaque_reuniao = True
            changed = True
        if snap["status_atc"] and snap["status_atc"] != "NOVO":
            occ.status_atc = snap["status_atc"]
            changed = True
        if snap["prioridade_atc"]:
            occ.prioridade_atc = snap["prioridade_atc"]
            changed = True
        if snap["tags_customizadas"]:
            merged_tags = list(dict.fromkeys([*(occ.tags_customizadas or []), *snap["tags_customizadas"]]))
            occ.tags_customizadas = merged_tags
            changed = True
        if snap["jump_retirado_em"] is not None or snap["jump_status"] == "RETIRADO":
            occ.jump_status = "RETIRADO"
            if snap["jump_retirado_em"] is not None:
                occ.jump_retirado_em = snap["jump_retirado_em"]
            changed = True

        existing_comments = {
            (c.author_name, c.comment_text, bool(c.is_action_item))
            for c in (occ.comments or [])
        }
        for c_data in snap["comments"]:
            c_key = (c_data["author_name"], c_data["comment_text"], c_data["is_action_item"])
            if c_key not in existing_comments:
                db.add(
                    OccurrenceComment(
                        occurrence_id=occ.id,
                        author_id=c_data["author_id"],
                        author_name=c_data["author_name"],
                        comment_text=c_data["comment_text"],
                        is_action_item=c_data["is_action_item"],
                        created_at=c_data["created_at"],
                        updated_at=c_data["updated_at"],
                    )
                )
                existing_comments.add(c_key)
                changed = True

    if changed:
        await db.commit()
