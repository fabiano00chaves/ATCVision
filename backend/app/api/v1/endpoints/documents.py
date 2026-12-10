from __future__ import annotations

import calendar
import os
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Set
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import delete, desc, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_admin, get_current_user
from app.core.config import settings
from app.db.models import Occurrence, OccurrencePdfMapping, PdfDocument, User
from app.db.session import get_db
from app.schemas.common import PaginatedResponse
from app.schemas.document import (
    ConflictExistingDocOut,
    DocumentCalendarDayOut,
    DocumentCalendarDocItem,
    DocumentCalendarOut,
    DocumentCleanupPreviewOut,
    DocumentCleanupRequest,
    DocumentCleanupResultOut,
    DocumentPreviewItem,
    DocumentReprocessItemOut,
    DocumentReprocessOut,
    DocumentReprocessRequest,
    DocumentStatsOut,
    PdfDocumentOut,
    ResolveConflictRequest,
    UploadResult,
    UploadResultItem,
)
from app.services.occurrence_service import (
    calculate_sha256,
    compute_date_divergence,
    get_plant_tz,
    get_system_settings,
    ingest_pdf_file,
    parse_filter_datetime,
    plant_now_naive,
    reprocess_documents,
    reprocess_pdf_document,
)
from app.services.upload_conflict_service import (
    build_existing_doc_out,
    build_upload_alerts,
    cleanup_pending_conflict,
    extract_atc_snapshots,
    inspect_pdf_for_upload_conflict,
    load_pending_conflict,
    reapply_atc_snapshots,
    save_pending_conflict,
)
from app.services.webhook_service import trigger_webhooks

router = APIRouter()


def get_doc_file_breakdown(doc: PdfDocument) -> tuple[bool, int, int]:
    """Returns (has_binary, original_bytes, ocr_bytes) without double-counting identical paths."""
    has_binary = False
    orig_size = 0
    ocr_size = 0

    orig_norm: Optional[str] = None
    if doc.storage_path and os.path.exists(doc.storage_path):
        has_binary = True
        try:
            orig_size = os.path.getsize(doc.storage_path)
            orig_norm = os.path.abspath(doc.storage_path)
        except OSError:
            pass

    if doc.ocr_storage_path and os.path.exists(doc.ocr_storage_path):
        has_binary = True
        try:
            ocr_norm = os.path.abspath(doc.ocr_storage_path)
            if orig_norm is None or ocr_norm != orig_norm:
                ocr_size = os.path.getsize(doc.ocr_storage_path)
        except OSError:
            pass

    return has_binary, orig_size, ocr_size


def get_doc_file_info(doc: PdfDocument) -> tuple[bool, int]:
    has_binary, orig_size, ocr_size = get_doc_file_breakdown(doc)
    return has_binary, orig_size + ocr_size


async def _measure_database_size_bytes(db: AsyncSession) -> Optional[int]:
    db_url = str(settings.DATABASE_URL or "")
    if db_url.startswith("sqlite"):
        if ":memory:" in db_url:
            return None
        path_part = db_url.split(":///", 1)[1] if ":///" in db_url else ""
        path_part = path_part.split("?", 1)[0]
        if not path_part:
            return None
        total = 0
        found = False
        for candidate in (path_part, f"{path_part}-wal", f"{path_part}-shm"):
            if os.path.exists(candidate):
                found = True
                try:
                    total += os.path.getsize(candidate)
                except OSError:
                    pass
        return total if found else None

    try:
        res = await db.execute(text("SELECT pg_database_size(current_database())"))
        val = res.scalar()
        return int(val) if val is not None else None
    except Exception:
        return None


def _dt_to_plant_date(dt: Optional[datetime]) -> Optional[date]:
    if dt is None:
        return None
    if getattr(dt, "tzinfo", None) is not None:
        return dt.astimezone(get_plant_tz()).date()
    return dt.date()


def purge_doc_disk_files(doc: PdfDocument) -> int:
    freed = 0
    for p in (doc.storage_path, doc.ocr_storage_path):
        if p and os.path.exists(p):
            try:
                freed += os.path.getsize(p)
                os.remove(p)
            except OSError:
                pass
    doc.storage_path = None
    doc.ocr_storage_path = None
    return freed


def format_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    elif num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    elif num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"


async def remove_documents_occurrences_batch(db: AsyncSession, doc_ids: List[str]) -> tuple[int, set[str]]:
    """Removes occurrences that belong exclusively to the given document IDs.
    Returns (deleted_count, affected_functional_location_codes).
    """
    if not doc_ids:
        return 0, set()

    map_res = await db.execute(
        select(OccurrencePdfMapping.occurrence_id).where(
            OccurrencePdfMapping.pdf_document_id.in_(doc_ids)
        )
    )
    occ_ids = {r[0] for r in map_res.fetchall()}
    if not occ_ids:
        return 0, set()

    other_maps_res = await db.execute(
        select(OccurrencePdfMapping.occurrence_id)
        .where(
            OccurrencePdfMapping.occurrence_id.in_(occ_ids),
            OccurrencePdfMapping.pdf_document_id.notin_(doc_ids),
        )
        .distinct()
    )
    shared_occ_ids = {r[0] for r in other_maps_res.fetchall()}
    exclusive_occ_ids = list(occ_ids - shared_occ_ids)

    deleted_count = 0
    affected_fl_codes: set[str] = set()

    if exclusive_occ_ids:
        fl_res = await db.execute(
            select(Occurrence.posicao_funcional).where(
                Occurrence.id.in_(exclusive_occ_ids),
                Occurrence.posicao_funcional.isnot(None),
            )
        )
        for r in fl_res.fetchall():
            if r[0]:
                affected_fl_codes.add(r[0])

        del_res = await db.execute(
            delete(Occurrence).where(Occurrence.id.in_(exclusive_occ_ids))
        )
        deleted_count = del_res.rowcount or len(exclusive_occ_ids)

    return deleted_count, affected_fl_codes


async def remove_document_occurrences(db: AsyncSession, doc_id: str) -> int:
    cnt, _ = await remove_documents_occurrences_batch(db, [doc_id])
    return cnt


async def _build_pdf_document_out(db: AsyncSession, doc: PdfDocument) -> PdfDocumentOut:
    occ_cnt_res = await db.execute(
        select(func.count(OccurrencePdfMapping.id)).where(
            OccurrencePdfMapping.pdf_document_id == doc.id
        )
    )
    occ_cnt = int(occ_cnt_res.scalar() or 0)
    has_bin, sz = get_doc_file_info(doc)
    return PdfDocumentOut(
        id=doc.id,
        filename=doc.filename,
        file_hash_sha256=doc.file_hash_sha256,
        report_period_start=doc.report_period_start,
        report_period_end=doc.report_period_end,
        emitted_at=doc.emitted_at,
        page_count=doc.page_count,
        ocr_applied=doc.ocr_applied,
        ingestion_source=doc.ingestion_source,
        created_at=doc.created_at,
        occurrence_count=occ_cnt,
        file_size_bytes=sz,
        has_binary=has_bin,
        parse_warnings=doc.parse_warnings or [],
        page_sizes=doc.page_sizes or [],
    )


@router.post("/upload", response_model=UploadResult)
async def upload_documents(
    files: List[UploadFile] = File(...),
    conflict_mode: Literal["merge", "ask"] = Form("merge"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    results: List[UploadResultItem] = []

    for file in files:
        filename = os.path.basename((file.filename or "relatorio.pdf").replace("\\", "/"))
        # Validate magic bytes (%PDF-)
        header_bytes = await file.read(5)
        if not header_bytes.startswith(b"%PDF-"):
            err_msg = "Arquivo inválido. Deve ser um PDF com cabeçalho válido (%PDF-)."
            lvl, codes, alerts = build_upload_alerts(status="error", error=err_msg)
            results.append(
                UploadResultItem(
                    filename=filename,
                    status="error",
                    error=err_msg,
                    alert_level=lvl,
                    alert_codes=codes,
                    alerts=alerts,
                )
            )
            continue

        await file.seek(0)
        settings.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        # Limit max body size: MAX_UPLOAD_SIZE_MB
        temp_path = settings.STORAGE_DIR / f"temp_{os.urandom(8).hex()}_{filename}"
        pre_ocr_file: Optional[Path] = None
        total_read = 0
        max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024

        try:
            with open(temp_path, "wb") as f_out:
                while chunk := await file.read(65536):
                    total_read += len(chunk)
                    if total_read > max_bytes:
                        raise HTTPException(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=f"Arquivo {filename} excede o limite máximo de {settings.MAX_UPLOAD_SIZE_MB}MB.",
                        )
                    f_out.write(chunk)

            file_hash = calculate_sha256(temp_path)
            dup_res = await db.execute(select(PdfDocument).where(PdfDocument.file_hash_sha256 == file_hash))
            existing_dup = dup_res.scalar_one_or_none()
            if existing_dup:
                if temp_path.exists():
                    try:
                        os.remove(temp_path)
                    except OSError:
                        pass
                doc_out = await _build_pdf_document_out(db, existing_dup)
                dup_info = build_existing_doc_out(existing_dup, doc_out.occurrence_count)
                parse_warns = list(existing_dup.parse_warnings or [])
                lvl, codes, alerts = build_upload_alerts(
                    status="duplicate",
                    occurrences_extracted=doc_out.occurrence_count,
                    parse_warnings=parse_warns,
                    ocr_applied=bool(existing_dup.ocr_applied),
                    duplicate_of=dup_info,
                )
                results.append(
                    UploadResultItem(
                        filename=filename,
                        status="duplicate",
                        document=doc_out,
                        occurrences_created=0,
                        occurrences_updated=0,
                        occurrences_extracted=doc_out.occurrence_count,
                        alert_level=lvl,
                        alert_codes=codes,
                        alerts=alerts,
                        parse_warnings=parse_warns,
                        ocr_applied=bool(existing_dup.ocr_applied),
                        duplicate_of=dup_info,
                    )
                )
                continue

            preextracted = None
            if conflict_mode == "ask":
                (
                    extraction,
                    ocr_applied_pre,
                    all_warnings_pre,
                    pre_ocr_file,
                    conflict_out,
                    conflict_doc_ids,
                ) = await inspect_pdf_for_upload_conflict(
                    db,
                    temp_path,
                    filename,
                    file_hash,
                    total_read,
                    conflict_mode="ask",
                )
                if conflict_out is not None:
                    save_pending_conflict(
                        pending_id=conflict_out.pending_id,
                        temp_pdf_path=temp_path,
                        pre_ocr_path=pre_ocr_file,
                        filename=filename,
                        file_size_bytes=total_read,
                        file_hash=file_hash,
                        conflict_doc_ids=conflict_doc_ids,
                    )
                    lvl, codes, alerts = build_upload_alerts(
                        status="conflict",
                        occurrences_extracted=len(extraction.occurrences),
                        parse_warnings=all_warnings_pre,
                        ocr_applied=ocr_applied_pre,
                        conflict=conflict_out,
                    )
                    results.append(
                        UploadResultItem(
                            filename=filename,
                            status="conflict",
                            occurrences_extracted=len(extraction.occurrences),
                            alert_level=lvl,
                            alert_codes=codes,
                            alerts=alerts,
                            parse_warnings=all_warnings_pre,
                            ocr_applied=ocr_applied_pre,
                            conflict=conflict_out,
                        )
                    )
                    continue
                preextracted = (extraction, ocr_applied_pre, all_warnings_pre, pre_ocr_file)

            ingest_stats: Dict[str, Any] = {}
            doc, created, updated, st = await ingest_pdf_file(
                db,
                temp_path,
                filename,
                source="MANUAL_UPLOAD",
                out_stats=ingest_stats,
                preextracted=preextracted,
            )

            # Clean temp files if different from final storage
            if temp_path.exists() and doc and str(temp_path) != doc.storage_path:
                try:
                    os.remove(temp_path)
                except OSError:
                    pass
            if pre_ocr_file and pre_ocr_file.exists():
                try:
                    os.remove(pre_ocr_file)
                except OSError:
                    pass

            doc_out = None
            dup_info = None
            if doc:
                doc_out = await _build_pdf_document_out(db, doc)
                if st == "duplicate":
                    dup_info = build_existing_doc_out(doc, doc_out.occurrence_count)
                if st == "created":
                    await trigger_webhooks(
                        db,
                        "document.ingested",
                        {
                            "document_id": doc.id,
                            "filename": doc.filename,
                            "occurrences_created": created,
                            "occurrences_updated": updated,
                            "source": "MANUAL_UPLOAD",
                        },
                    )

            occs_extracted = int(
                ingest_stats.get("occurrences_extracted", doc_out.occurrence_count if doc_out else 0)
            )
            ocr_flag = bool(ingest_stats.get("ocr_applied", doc.ocr_applied if doc else False))
            parse_warns = list(ingest_stats.get("parse_warnings", doc.parse_warnings if doc else []))
            lvl, codes, alerts = build_upload_alerts(
                status=st,
                occurrences_extracted=occs_extracted,
                parse_warnings=parse_warns,
                ocr_applied=ocr_flag,
                duplicate_of=dup_info,
            )

            results.append(
                UploadResultItem(
                    filename=filename,
                    status=st,
                    document=doc_out,
                    occurrences_created=created,
                    occurrences_updated=updated,
                    occurrences_extracted=occs_extracted,
                    alert_level=lvl,
                    alert_codes=codes,
                    alerts=alerts,
                    parse_warnings=parse_warns,
                    ocr_applied=ocr_flag,
                    duplicate_of=dup_info,
                )
            )

        except HTTPException:
            for p_tmp in (temp_path, pre_ocr_file):
                if p_tmp and p_tmp.exists():
                    try:
                        os.remove(p_tmp)
                    except OSError:
                        pass
            raise
        except Exception as exc:
            for p_tmp in (temp_path, pre_ocr_file):
                if p_tmp and p_tmp.exists():
                    try:
                        os.remove(p_tmp)
                    except OSError:
                        pass
            err_msg = str(exc)
            lvl, codes, alerts = build_upload_alerts(status="error", error=err_msg)
            results.append(
                UploadResultItem(
                    filename=filename,
                    status="error",
                    error=err_msg,
                    alert_level=lvl,
                    alert_codes=codes,
                    alerts=alerts,
                )
            )

    return UploadResult(results=results)


@router.post("/resolve-conflict", response_model=UploadResultItem)
async def resolve_upload_conflict(
    req: ResolveConflictRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        meta, pending_pdf_path, _pending_ocr_path = load_pending_conflict(req.pending_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    filename = str(meta.get("filename") or "relatorio.pdf")
    conflict_doc_ids = [str(did) for did in (meta.get("conflict_doc_ids") or []) if did]

    if req.decision == "keep_old":
        cleanup_pending_conflict(req.pending_id)
        lvl, codes, alerts = build_upload_alerts(status="discarded")
        return UploadResultItem(
            filename=filename,
            status="discarded",
            alert_level=lvl,
            alert_codes=codes,
            alerts=alerts,
        )

    old_disk_paths: List[str] = []
    affected_fl_codes: Set[str] = set()
    atc_snapshots: List[Dict[str, Any]] = []

    if req.decision == "keep_new" and conflict_doc_ids:
        atc_snapshots = await extract_atc_snapshots(db, conflict_doc_ids)
        old_res = await db.execute(select(PdfDocument).where(PdfDocument.id.in_(conflict_doc_ids)))
        old_docs = old_res.scalars().all()
        for od in old_docs:
            for p_str in (od.storage_path, od.ocr_storage_path):
                if p_str:
                    old_disk_paths.append(p_str)
        _, affected_fl_codes = await remove_documents_occurrences_batch(db, conflict_doc_ids)
        await db.execute(
            delete(OccurrencePdfMapping).where(OccurrencePdfMapping.pdf_document_id.in_(conflict_doc_ids))
        )
        await db.execute(delete(PdfDocument).where(PdfDocument.id.in_(conflict_doc_ids)))
        await db.flush()

    ingest_stats: Dict[str, Any] = {}
    doc, created, updated, st = await ingest_pdf_file(
        db,
        pending_pdf_path,
        filename,
        source="MANUAL_UPLOAD",
        out_stats=ingest_stats,
    )

    if req.decision == "keep_new" and doc and atc_snapshots:
        await reapply_atc_snapshots(db, doc.id, atc_snapshots)

    if affected_fl_codes:
        from app.services.functional_location_service import sync_functional_location_counts
        await sync_functional_location_counts(db, affected_fl_codes)
        await db.commit()

    # Safely remove replaced disk files now that DB transaction has committed
    keep_paths: Set[str] = set()
    if doc:
        for kp in (doc.storage_path, doc.ocr_storage_path):
            if kp:
                keep_paths.add(os.path.abspath(kp))
    for old_p in old_disk_paths:
        if os.path.abspath(old_p) not in keep_paths and os.path.exists(old_p):
            try:
                os.remove(old_p)
            except OSError:
                pass

    cleanup_pending_conflict(req.pending_id)

    doc_out = None
    dup_info = None
    if doc:
        doc_out = await _build_pdf_document_out(db, doc)
        if st == "duplicate":
            dup_info = build_existing_doc_out(doc, doc_out.occurrence_count)
        if st == "created":
            await trigger_webhooks(
                db,
                "document.ingested",
                {
                    "document_id": doc.id,
                    "filename": doc.filename,
                    "occurrences_created": created,
                    "occurrences_updated": updated,
                    "source": "MANUAL_UPLOAD",
                },
            )

    occs_extracted = int(
        ingest_stats.get("occurrences_extracted", doc_out.occurrence_count if doc_out else 0)
    )
    ocr_flag = bool(ingest_stats.get("ocr_applied", doc.ocr_applied if doc else False))
    parse_warns = list(ingest_stats.get("parse_warnings", doc.parse_warnings if doc else []))
    lvl, codes, alerts = build_upload_alerts(
        status=st,
        occurrences_extracted=occs_extracted,
        parse_warnings=parse_warns,
        ocr_applied=ocr_flag,
        duplicate_of=dup_info,
    )
    return UploadResultItem(
        filename=filename,
        status=st,
        document=doc_out,
        occurrences_created=created,
        occurrences_updated=updated,
        occurrences_extracted=occs_extracted,
        alert_level=lvl,
        alert_codes=codes,
        alerts=alerts,
        parse_warnings=parse_warns,
        ocr_applied=ocr_flag,
        duplicate_of=dup_info,
    )


@router.get("/stats", response_model=DocumentStatsOut)
async def get_document_stats(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    docs_res = await db.execute(select(PdfDocument))
    docs = docs_res.scalars().all()

    total_docs = len(docs)
    original_bytes = 0
    ocr_bytes = 0
    with_binary_docs = 0
    purged_docs = 0
    oldest_date: Optional[datetime] = None
    newest_date: Optional[datetime] = None

    for d in docs:
        has_bin, orig_sz, ocr_sz = get_doc_file_breakdown(d)
        if has_bin:
            with_binary_docs += 1
            original_bytes += orig_sz
            ocr_bytes += ocr_sz
        else:
            purged_docs += 1

        dt = d.report_period_start or d.emitted_at or d.created_at
        if dt:
            dt_cmp = dt.replace(tzinfo=None) if getattr(dt, "tzinfo", None) else dt
            if oldest_date is None or dt_cmp < oldest_date:
                oldest_date = dt_cmp
            if newest_date is None or dt_cmp > newest_date:
                newest_date = dt_cmp

    total_bytes = original_bytes + ocr_bytes

    occ_cnt_res = await db.execute(select(func.count(Occurrence.id)))
    total_occs = occ_cnt_res.scalar() or 0

    database_size_bytes = await _measure_database_size_bytes(db)

    disk_total_bytes: Optional[int] = None
    disk_used_bytes: Optional[int] = None
    disk_free_bytes: Optional[int] = None
    disk_readable = False
    try:
        probe_dir = settings.STORAGE_DIR if settings.STORAGE_DIR.exists() else settings.STORAGE_DIR.parent
        du = shutil.disk_usage(probe_dir)
        disk_total_bytes = int(du.total)
        disk_used_bytes = int(du.used)
        disk_free_bytes = int(du.free)
        disk_readable = disk_total_bytes > 0
    except Exception:
        disk_total_bytes = None
        disk_used_bytes = None
        disk_free_bytes = None
        disk_readable = False

    sys_settings = await get_system_settings(db)
    raw_quota = sys_settings.get("storage_quota_mb")
    storage_quota_mb: Optional[int] = int(raw_quota) if (raw_quota is not None and int(raw_quota) > 0) else None
    storage_warning_pct = int(sys_settings.get("storage_warning_pct") or 75)
    storage_critical_pct = int(sys_settings.get("storage_critical_pct") or 90)

    effective_capacity_bytes: Optional[int] = None
    effective_used_bytes = total_bytes + (database_size_bytes or 0)
    effective_free_bytes: Optional[int] = None
    used_percent: Optional[float] = None
    capacity_source = "unknown"
    health_status = "unknown"
    diagnostic_message: Optional[str] = None

    if storage_quota_mb is not None:
        effective_capacity_bytes = storage_quota_mb * 1024 * 1024
        effective_used_bytes = total_bytes + (database_size_bytes or 0)
        effective_free_bytes = max(0, effective_capacity_bytes - effective_used_bytes)
        capacity_source = "configured_quota"
    elif disk_readable and disk_total_bytes and disk_total_bytes > 0:
        effective_capacity_bytes = disk_total_bytes
        effective_used_bytes = disk_used_bytes or 0
        effective_free_bytes = disk_free_bytes
        capacity_source = "host_disk"

    if effective_capacity_bytes and effective_capacity_bytes > 0:
        used_percent = round(min(999.9, (effective_used_bytes / effective_capacity_bytes) * 100.0), 1)
        if used_percent >= storage_critical_pct:
            health_status = "critical"
            diagnostic_message = (
                f"Espaço crítico ({used_percent:.1f}% >= {storage_critical_pct}%): "
                "recomenda-se executar a Limpeza Inteligente manual para expurgar binários PDF antigos."
            )
        elif used_percent >= storage_warning_pct:
            health_status = "warning"
            diagnostic_message = (
                f"Atenção de armazenamento ({used_percent:.1f}% >= {storage_warning_pct}%): "
                "avalie utilizar a Limpeza Inteligente manual para liberar espaço em disco."
            )
        else:
            health_status = "ok"
    else:
        diagnostic_message = (
            "Não foi possível ler o espaço livre em disco do servidor. "
            "Configure uma cota diagnóstica (storage_quota_mb) em Configurações ou nesta tela para ativar alertas."
        )

    return DocumentStatsOut(
        total_documents=total_docs,
        total_storage_bytes=total_bytes,
        total_purged_documents=purged_docs,
        total_occurrences=total_occs,
        oldest_report_date=oldest_date,
        newest_report_date=newest_date,
        original_storage_bytes=original_bytes,
        ocr_storage_bytes=ocr_bytes,
        total_with_binary_documents=with_binary_docs,
        database_size_bytes=database_size_bytes,
        disk_total_bytes=disk_total_bytes,
        disk_used_bytes=disk_used_bytes,
        disk_free_bytes=disk_free_bytes,
        disk_readable=disk_readable,
        storage_quota_mb=storage_quota_mb,
        storage_warning_pct=storage_warning_pct,
        storage_critical_pct=storage_critical_pct,
        effective_capacity_bytes=effective_capacity_bytes,
        effective_used_bytes=effective_used_bytes,
        effective_free_bytes=effective_free_bytes,
        used_percent=used_percent,
        capacity_source=capacity_source,
        health_status=health_status,
        diagnostic_message=diagnostic_message,
    )


@router.get("/calendar", response_model=DocumentCalendarOut)
async def get_documents_calendar(
    year: Optional[int] = Query(None, ge=2000, le=2100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Returns annual day-by-day coverage of occurrences and stored/purged PDFs (read-only diagnostic view)."""
    sys_settings = await get_system_settings(db)
    today_date = plant_now_naive(sys_settings.get("timezone")).date()
    target_year = year or today_date.year

    years_set: Set[int] = {today_date.year, target_year}

    # 1. Occurrences -> map id -> date, count per date, and date-divergence telemetry in target_year
    occ_res = await db.execute(
        select(
            Occurrence.id,
            Occurrence.data_abertura,
            Occurrence.abertura_timestamp,
            Occurrence.primeira_confirmacao_em,
            Occurrence.ultima_confirmacao_em,
        )
    )
    occ_dates_by_id: Dict[str, date] = {}
    occ_div_by_id: Dict[str, tuple[int, date]] = {}
    occ_count_by_date: Dict[date, int] = {}
    div_count_by_date: Dict[date, int] = {}
    div_sample_by_date: Dict[date, tuple[int, date]] = {}
    for occ_id, data_ab, ts_ab, p_conf, u_conf in occ_res.all():
        d_val: Optional[date] = data_ab if data_ab is not None else _dt_to_plant_date(ts_ab)
        if d_val is None:
            continue
        occ_id_s = str(occ_id)
        occ_dates_by_id[occ_id_s] = d_val
        years_set.add(d_val.year)
        if d_val.year == target_year:
            occ_count_by_date[d_val] = occ_count_by_date.get(d_val, 0) + 1
            exec_dt = u_conf or p_conf
            if exec_dt is not None:
                exec_d = _dt_to_plant_date(exec_dt)
                if exec_d is not None:
                    diff_days = (exec_d - d_val).days
                    if abs(diff_days) >= 30:
                        occ_div_by_id[occ_id_s] = (diff_days, exec_d)
                        div_count_by_date[d_val] = div_count_by_date.get(d_val, 0) + 1
                        prev_sample = div_sample_by_date.get(d_val)
                        if prev_sample is None or abs(diff_days) > abs(prev_sample[0]):
                            div_sample_by_date[d_val] = (diff_days, exec_d)

    # 2. PDF documents -> occurrence counts and covered dates
    docs_res = await db.execute(select(PdfDocument))
    docs = docs_res.scalars().all()
    docs_by_id = {str(d.id): d for d in docs}

    map_res = await db.execute(
        select(OccurrencePdfMapping.pdf_document_id, OccurrencePdfMapping.occurrence_id)
    )
    doc_occ_sets: Dict[str, Set[str]] = {}
    doc_covered_dates: Dict[str, Set[date]] = {}
    for doc_id_raw, occ_id_raw in map_res.all():
        doc_id_s = str(doc_id_raw)
        occ_id_s = str(occ_id_raw)
        doc_occ_sets.setdefault(doc_id_s, set()).add(occ_id_s)
        occ_d = occ_dates_by_id.get(occ_id_s)
        if occ_d is not None:
            doc_covered_dates.setdefault(doc_id_s, set()).add(occ_d)

    doc_info_cache: Dict[str, DocumentCalendarDocItem] = {}
    for doc_id_s, doc in docs_by_id.items():
        has_bin, sz = get_doc_file_info(doc)
        doc_occ_count = len(doc_occ_sets.get(doc_id_s, set()))
        doc_info_cache[doc_id_s] = DocumentCalendarDocItem(
            id=doc_id_s,
            filename=doc.filename,
            has_binary=has_bin,
            file_size_bytes=sz,
            occurrence_count=doc_occ_count,
            page_count=int(doc.page_count or 1),
            report_period_start=doc.report_period_start,
            emitted_at=doc.emitted_at,
        )

        anchor_d = (
            _dt_to_plant_date(doc.report_period_start)
            or _dt_to_plant_date(doc.emitted_at)
            or _dt_to_plant_date(doc.created_at)
        )
        if anchor_d is not None:
            years_set.add(anchor_d.year)
            doc_covered_dates.setdefault(doc_id_s, set()).add(anchor_d)
            end_d = _dt_to_plant_date(doc.report_period_end)
            if end_d is not None and 0 < (end_d - anchor_d).days <= 3:
                years_set.add(end_d.year)
                cur_d = anchor_d + timedelta(days=1)
                while cur_d <= end_d:
                    doc_covered_dates[doc_id_s].add(cur_d)
                    cur_d += timedelta(days=1)

    docs_by_date: Dict[date, List[DocumentCalendarDocItem]] = {}
    for doc_id_s, covered_set in doc_covered_dates.items():
        item = doc_info_cache.get(doc_id_s)
        if not item:
            continue
        for d_val in covered_set:
            if d_val.year == target_year:
                docs_by_date.setdefault(d_val, []).append(item)

    active_dates = sorted(
        {d for d in occ_count_by_date if d.year == target_year} | set(docs_by_date.keys())
    )

    days_out: List[DocumentCalendarDayOut] = []
    days_complete = 0
    days_records_without_pdf = 0
    days_pdf_without_records = 0

    for d_val in active_dates:
        occ_cnt = occ_count_by_date.get(d_val, 0)
        day_docs = sorted(
            docs_by_date.get(d_val, []),
            key=lambda x: (
                x.report_period_start.isoformat() if x.report_period_start else "",
                x.filename.lower(),
            ),
        )
        pdf_cnt = len(day_docs)
        with_bin_cnt = sum(1 for it in day_docs if it.has_binary)
        purged_cnt = pdf_cnt - with_bin_cnt
        div_cnt = div_count_by_date.get(d_val, 0)

        other_period_docs = [
            it.filename
            for it in day_docs
            if (_dt_to_plant_date(it.report_period_start) or _dt_to_plant_date(it.emitted_at)) != d_val
        ]
        day_note: Optional[str] = None
        if div_cnt > 0 and d_val in div_sample_by_date:
            s_diff, s_exec = div_sample_by_date[d_val]
            sign_str = f"+{s_diff}d" if s_diff >= 0 else f"{s_diff}d"
            doc_hint = f", via {other_period_docs[0]}" if other_period_docs else ""
            day_note = (
                f"Observação de data: {div_cnt} ocorrência(s) aberta(s) nesta data com "
                f"execução ≥30d depois (ex.: {sign_str} em {s_exec.strftime('%d/%m/%Y')}{doc_hint}). Apenas informativo."
            )
        elif occ_cnt > 0 and pdf_cnt > 0 and len(other_period_docs) == pdf_cnt:
            hint_names = ", ".join(other_period_docs[:2])
            day_note = (
                f"Observação de data: registros desta data foram ingeridos via PDF de outra janela ({hint_names})."
            )

        if occ_cnt > 0 and with_bin_cnt > 0:
            day_status = "complete"
            days_complete += 1
        elif occ_cnt > 0 and with_bin_cnt == 0:
            day_status = "records_without_pdf"
            days_records_without_pdf += 1
        elif occ_cnt == 0 and pdf_cnt > 0:
            day_status = "pdf_without_records"
            days_pdf_without_records += 1
        else:
            day_status = "empty"

        days_out.append(
            DocumentCalendarDayOut(
                date=d_val.isoformat(),
                occurrence_count=occ_cnt,
                pdf_count=pdf_cnt,
                pdf_with_binary_count=with_bin_cnt,
                pdf_purged_count=purged_cnt,
                divergent_date_count=div_cnt,
                note=day_note,
                status=day_status,
                documents=day_docs,
            )
        )

    total_days_in_year = 366 if calendar.isleap(target_year) else 365
    if target_year < today_date.year:
        elapsed_days = total_days_in_year
        active_elapsed = len(days_out)
    elif target_year == today_date.year:
        elapsed_days = (today_date - date(target_year, 1, 1)).days + 1
        active_elapsed = sum(1 for item in days_out if date.fromisoformat(item.date) <= today_date)
    else:
        elapsed_days = 0
        active_elapsed = 0

    days_empty_to_today = max(0, elapsed_days - active_elapsed)

    return DocumentCalendarOut(
        year=target_year,
        today=today_date.isoformat(),
        available_years=sorted(years_set, reverse=True),
        days=days_out,
        summary={
            "days_complete": days_complete,
            "days_records_without_pdf": days_records_without_pdf,
            "days_pdf_without_records": days_pdf_without_records,
            "days_empty_to_today": days_empty_to_today,
            "total_days_in_year": total_days_in_year,
        },
    )


@router.post("/cleanup/preview", response_model=DocumentCleanupPreviewOut)
async def preview_document_cleanup(
    req: DocumentCleanupRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(PdfDocument)
    has_scope = False

    if req.document_ids is not None:
        if len(req.document_ids) == 0:
            return DocumentCleanupPreviewOut(
                documents_count=0,
                total_bytes_to_free=0,
                occurrences_affected=0,
                documents=[],
            )
        query = query.where(PdfDocument.id.in_(req.document_ids))
        has_scope = True
    elif req.before_date:
        b_naive = parse_filter_datetime(req.before_date, is_end=True)
        if b_naive is not None:
            b_aware = b_naive.replace(tzinfo=get_plant_tz()).astimezone(timezone.utc)
            query = query.where(
                or_(
                    PdfDocument.report_period_start <= b_naive,
                    PdfDocument.emitted_at <= b_naive,
                    PdfDocument.created_at <= b_aware,
                )
            )
            has_scope = True
    elif req.older_than_days and req.older_than_days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=req.older_than_days)
        query = query.where(PdfDocument.created_at <= cutoff)
        has_scope = True

    if not has_scope:
        return DocumentCleanupPreviewOut(
            documents_count=0,
            total_bytes_to_free=0,
            occurrences_affected=0,
            documents=[],
        )

    res = await db.execute(query.order_by(desc(PdfDocument.created_at)))
    docs = res.scalars().all()

    # Optimized batch query for occurrence counts
    doc_ids = [d.id for d in docs]
    occ_counts: dict[str, int] = {}
    if doc_ids:
        occ_cnt_res = await db.execute(
            select(
                OccurrencePdfMapping.pdf_document_id,
                func.count(OccurrencePdfMapping.id),
            )
            .where(OccurrencePdfMapping.pdf_document_id.in_(doc_ids))
            .group_by(OccurrencePdfMapping.pdf_document_id)
        )
        occ_counts = dict(occ_cnt_res.fetchall())

    items: List[DocumentPreviewItem] = []
    total_bytes = 0
    total_occs = 0

    for d in docs:
        has_bin, sz = get_doc_file_info(d)
        occ_cnt = occ_counts.get(d.id, 0)
        total_bytes += sz
        total_occs += occ_cnt
        items.append(
            DocumentPreviewItem(
                id=d.id,
                filename=d.filename,
                file_size_bytes=sz,
                occurrence_count=occ_cnt,
                has_binary=has_bin,
                report_period_start=d.report_period_start,
                emitted_at=d.emitted_at,
            )
        )

    return DocumentCleanupPreviewOut(
        documents_count=len(docs),
        total_bytes_to_free=total_bytes,
        occurrences_affected=total_occs,
        documents=items,
    )


@router.post("/cleanup", response_model=DocumentCleanupResultOut)
async def execute_document_cleanup(
    req: DocumentCleanupRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso restrito: apenas administradores podem executar o saneamento ou expurgo de documentos.",
        )

    query = select(PdfDocument)
    has_scope = False

    if req.document_ids is not None:
        if len(req.document_ids) == 0:
            return DocumentCleanupResultOut(
                documents_affected=0,
                bytes_freed=0,
                occurrences_deleted=0,
                occurrences_preserved=0,
                message="Nenhum documento selecionado para saneamento.",
            )
        query = query.where(PdfDocument.id.in_(req.document_ids))
        has_scope = True
    elif req.before_date:
        b_naive = parse_filter_datetime(req.before_date, is_end=True)
        if b_naive is not None:
            b_aware = b_naive.replace(tzinfo=get_plant_tz()).astimezone(timezone.utc)
            query = query.where(
                or_(
                    PdfDocument.report_period_start <= b_naive,
                    PdfDocument.emitted_at <= b_naive,
                    PdfDocument.created_at <= b_aware,
                )
            )
            has_scope = True
    elif req.older_than_days and req.older_than_days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=req.older_than_days)
        query = query.where(PdfDocument.created_at <= cutoff)
        has_scope = True

    if not has_scope:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Operação bloqueada por segurança: nenhum escopo de documentos foi definido para o saneamento.",
        )

    res = await db.execute(query)
    docs = res.scalars().all()

    if not docs:
        return DocumentCleanupResultOut(
            documents_affected=0,
            bytes_freed=0,
            occurrences_deleted=0,
            occurrences_preserved=0,
            message="Nenhum documento encontrado para os critérios selecionados.",
        )

    bytes_freed = 0
    occs_deleted = 0
    occs_preserved = 0

    if req.action == "purge_binaries":
        # Delete ONLY physical files from disk, PRESERVE documents and occurrences in DB!
        for d in docs:
            freed = purge_doc_disk_files(d)
            bytes_freed += freed
            occ_cnt_res = await db.execute(
                select(func.count(OccurrencePdfMapping.id)).where(
                    OccurrencePdfMapping.pdf_document_id == d.id
                )
            )
            occs_preserved += occ_cnt_res.scalar() or 0
        await db.commit()
        message = (
            f"Otimização concluída: {len(docs)} arquivo(s) PDF liberado(s) do disco "
            f"({format_bytes(bytes_freed)} liberados). {occs_preserved} ocorrência(s) preservada(s) intactas no banco de dados."
        )

    else:  # delete_complete
        # Hardened safety checks: admin-only and explicit 2-tier challenge confirmation string
        if not req.confirmation_challenge or req.confirmation_challenge.strip().upper() != "EXPURGAR":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Confirmação obrigatória: digite a palavra 'EXPURGAR' para autorizar a exclusão definitiva.",
            )

        target_doc_ids = [d.id for d in docs]
        for d in docs:
            freed = purge_doc_disk_files(d)
            bytes_freed += freed

        if req.delete_occurrences:
            del_cnt, affected_fls = await remove_documents_occurrences_batch(db, target_doc_ids)
            occs_deleted += del_cnt
            if affected_fls:
                from app.services.functional_location_service import sync_functional_location_counts
                await sync_functional_location_counts(db, affected_fls)

        for d in docs:
            await db.delete(d)

        await db.commit()
        message = (
            f"Expurgo completo concluído: {len(docs)} documento(s) e {occs_deleted} ocorrência(s) "
            f"exclusiva(s) foram excluídos permanentemente ({format_bytes(bytes_freed)} liberados)."
        )

    return DocumentCleanupResultOut(
        documents_affected=len(docs),
        bytes_freed=bytes_freed,
        occurrences_deleted=occs_deleted,
        occurrences_preserved=occs_preserved,
        message=message,
    )


@router.post("/reprocess", response_model=DocumentReprocessOut)
async def reprocess_documents_endpoint(
    req: DocumentReprocessRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    if not req.all_documents and req.document_ids is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Informe 'document_ids' ou 'all_documents=true' para reprocessamento.",
        )
    summary = await reprocess_documents(
        db,
        document_ids=req.document_ids,
        all_documents=req.all_documents,
    )
    return DocumentReprocessOut(
        total_requested=summary["total_requested"],
        reprocessed_count=summary["reprocessed_count"],
        skipped_missing_count=summary["skipped_missing_count"],
        error_count=summary["error_count"],
        total_created=summary["total_created"],
        total_updated=summary["total_updated"],
        items=[DocumentReprocessItemOut(**it) for it in summary["items"]],
    )


@router.get("", response_model=PaginatedResponse[PdfDocumentOut])
async def list_documents(
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    total_res = await db.execute(select(func.count(PdfDocument.id)))
    total = total_res.scalar() or 0

    query = (
        select(PdfDocument)
        .order_by(PdfDocument.report_period_start.desc().nulls_last(), PdfDocument.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    docs_res = await db.execute(query)
    docs = docs_res.scalars().all()

    items: List[PdfDocumentOut] = []
    for d in docs:
        occ_cnt_res = await db.execute(
            select(func.count(OccurrencePdfMapping.id)).where(
                OccurrencePdfMapping.pdf_document_id == d.id
            )
        )
        occ_cnt = occ_cnt_res.scalar() or 0
        has_bin, sz = get_doc_file_info(d)
        items.append(
            PdfDocumentOut(
                id=d.id,
                filename=d.filename,
                file_hash_sha256=d.file_hash_sha256,
                report_period_start=d.report_period_start,
                report_period_end=d.report_period_end,
                emitted_at=d.emitted_at,
                page_count=d.page_count,
                ocr_applied=d.ocr_applied,
                ingestion_source=d.ingestion_source,
                created_at=d.created_at,
                occurrence_count=occ_cnt,
                file_size_bytes=sz,
                has_binary=has_bin,
                parse_warnings=d.parse_warnings or [],
                page_sizes=d.page_sizes or [],
            )
        )

    return PaginatedResponse(items=items, total=total)


@router.get("/{document_id}", response_model=PdfDocumentOut)
async def get_document(
    document_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    res = await db.execute(select(PdfDocument).where(PdfDocument.id == document_id))
    doc = res.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Documento não encontrado")

    occ_cnt_res = await db.execute(
        select(func.count(OccurrencePdfMapping.id)).where(
            OccurrencePdfMapping.pdf_document_id == doc.id
        )
    )
    occ_cnt = occ_cnt_res.scalar() or 0
    has_bin, sz = get_doc_file_info(doc)

    return PdfDocumentOut(
        id=doc.id,
        filename=doc.filename,
        file_hash_sha256=doc.file_hash_sha256,
        report_period_start=doc.report_period_start,
        report_period_end=doc.report_period_end,
        emitted_at=doc.emitted_at,
        page_count=doc.page_count,
        ocr_applied=doc.ocr_applied,
        ingestion_source=doc.ingestion_source,
        created_at=doc.created_at,
        occurrence_count=occ_cnt,
        file_size_bytes=sz,
        has_binary=has_bin,
        parse_warnings=doc.parse_warnings or [],
        page_sizes=doc.page_sizes or [],
    )


@router.get("/{document_id}/file")
async def get_document_file(
    document_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    res = await db.execute(select(PdfDocument).where(PdfDocument.id == document_id))
    doc = res.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Documento não encontrado")

    # Serve OCR version if available, otherwise original
    file_path = doc.ocr_storage_path or doc.storage_path
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Arquivo binário do PDF não localizado ou foi liberado para economia de espaço no servidor.",
        )

    return FileResponse(
        path=file_path,
        media_type="application/pdf",
        filename=doc.filename,
        headers={"Content-Disposition": f'inline; filename="{doc.filename}"'},
    )


@router.post("/{document_id}/reprocess", response_model=DocumentReprocessItemOut)
async def reprocess_single_document_endpoint(
    document_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    res = await db.execute(select(PdfDocument).where(PdfDocument.id == document_id))
    doc = res.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Documento não encontrado")

    result = await reprocess_pdf_document(db, doc)
    return DocumentReprocessItemOut(**result)


@router.delete("/{document_id}")
async def delete_document(
    document_id: str,
    purge_only: bool = Query(False),
    delete_occurrences: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Apenas administradores podem excluir documentos definitivamente ou liberar arquivos físicos do sistema.",
        )

    res = await db.execute(select(PdfDocument).where(PdfDocument.id == document_id))
    doc = res.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Documento não encontrado")

    freed = purge_doc_disk_files(doc)

    if purge_only:
        await db.commit()
        # Keep document record and occurrences in DB
        return {
            "ok": True,
            "message": f"Arquivo PDF físico removido do disco ({format_bytes(freed)} liberados). Ocorrências mantidas no sistema.",
            "bytes_freed": freed,
        }

    occs_deleted = 0
    if delete_occurrences:
        occs_deleted, affected_fls = await remove_documents_occurrences_batch(db, [doc.id])
        if affected_fls:
            from app.services.functional_location_service import sync_functional_location_counts
            await sync_functional_location_counts(db, affected_fls)

    await db.delete(doc)
    await db.commit()
    return {
        "ok": True,
        "message": f"Documento e {occs_deleted} ocorrência(s) exclusiva(s) excluídos ({format_bytes(freed)} liberados).",
        "bytes_freed": freed,
    }
