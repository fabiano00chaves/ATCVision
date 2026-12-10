from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

try:
    import pymupdf as fitz
except ImportError:
    import fitz
from sqlalchemy import (
    and_,
    case,
    delete,
    desc,
    exists,
    func,
    inspect as sa_inspect,
    not_,
    or_,
    select,
    update,
    String,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.db.models import (
    FilterPreset,
    Occurrence,
    OccurrenceComment,
    OccurrenceConfirmation,
    OccurrencePdfMapping,
    OperationalUnit,
    OperationalUnitRule,
    PdfDocument,
    SystemSetting,
    User,
)
from app.schemas.occurrence import OccurrencePatch
from app.services.operational_unit_service import (
    build_fl_prefix_sql_condition,
    load_active_unit_rules,
    resolve_fl_to_unit,
)
from app.services.pdf_extractor import (
    ExtractionResult,
    ParsedOccurrence,
    ensure_text_layer,
    extract_from_document,
    needs_ocr,
)

log = logging.getLogger("atc.occurrence_service")


def _clamp_str(value: Optional[str], max_len: int) -> Optional[str]:
    if value is None:
        return None
    s = str(value)
    return s[:max_len] if len(s) > max_len else s


def calculate_sha256(filepath: Path) -> str:
    hasher = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


_TEXT_CONFIRM_DT_RE = re.compile(
    r"(?:^|\n)\s*(\d{2})[./](\d{2})[./](\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?"
)


def compute_confirmation_bounds(
    confirmations: Iterable[Any],
    texto_confirmacao: Optional[str] = None,
) -> Tuple[Optional[datetime], Optional[datetime]]:
    """
    Computes the earliest and latest confirmation datetimes by combining
    structured SAP confirmation table rows and SAP confirmation text log headers
    (e.g. '10.11.2026 16:35:05 99021165'). If a date has both a 00:00:00 table row
    and an explicit time from confirmation text logs, preserves the explicit time.
    """
    candidates: List[datetime] = []

    for c in confirmations or []:
        d = getattr(c, "data_execucao", None)
        if d is None:
            continue
        t = getattr(c, "hora_execucao", None) or time(0, 0, 0)
        try:
            dt = datetime.combine(d, t)
            if 2000 <= dt.year <= 2100:
                candidates.append(dt)
        except Exception:
            pass

    if texto_confirmacao:
        for m in _TEXT_CONFIRM_DT_RE.finditer(texto_confirmacao):
            try:
                day_i, mon_i, year_i = int(m.group(1)), int(m.group(2)), int(m.group(3))
                if not (2000 <= year_i <= 2100):
                    continue
                hour_i = int(m.group(4)) if m.group(4) is not None else 0
                min_i = int(m.group(5)) if m.group(5) is not None else 0
                sec_i = int(m.group(6)) if m.group(6) is not None else 0
                dt = datetime(year_i, mon_i, day_i, hour_i, min_i, sec_i)
                candidates.append(dt)
            except ValueError:
                continue

    if not candidates:
        return None, None

    non_midnight_dates = {dt.date() for dt in candidates if dt.time() != time(0, 0, 0)}
    refined = [
        dt
        for dt in candidates
        if dt.time() != time(0, 0, 0) or dt.date() not in non_midnight_dates
    ]
    pool = refined or candidates
    return min(pool), max(pool)


def _to_naive_date(val: Any) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    return None


def compute_date_divergence(
    occ: Any,
    *,
    threshold_days: int = 30,
    primeira_conf: Optional[datetime] = None,
    ultima_conf: Optional[datetime] = None,
) -> Tuple[Optional[int], Optional[str]]:
    """Returns (diff_days, observational_note) when Nota opening and execution/confirmation
    dates differ by >= threshold_days (informational only, never critical).
    """
    open_d = _to_naive_date(getattr(occ, "data_abertura", None)) or _to_naive_date(
        getattr(occ, "abertura_timestamp", None)
    )
    if open_d is None:
        return None, None

    exec_d = (
        _to_naive_date(ultima_conf)
        or _to_naive_date(getattr(occ, "ultima_confirmacao_em", None))
        or _to_naive_date(primeira_conf)
        or _to_naive_date(getattr(occ, "primeira_confirmacao_em", None))
    )
    if exec_d is None:
        insp = sa_inspect(occ, raiseerr=False)
        confs_loaded = (insp is None) or ("confirmations" not in insp.unloaded)
        confs = (getattr(occ, "confirmations", None) or []) if confs_loaded else []
        conf_dates = [_to_naive_date(getattr(c, "data_execucao", None)) for c in confs]
        valid_dates = [d for d in conf_dates if d is not None]
        if valid_dates:
            exec_d = max(valid_dates)

    if exec_d is None:
        return None, None

    diff_days = (exec_d - open_d).days
    if abs(diff_days) < threshold_days:
        return None, None

    sign_str = f"+{diff_days}d" if diff_days >= 0 else f"{diff_days}d"
    note = (
        f"Obs. Data: Nota aberta em {open_d.strftime('%d/%m/%Y')}, "
        f"execução em {exec_d.strftime('%d/%m/%Y')} ({sign_str})"
    )
    return diff_days, note


def build_search_text(occ: Any, confirmations: Optional[Iterable[Any]] = None) -> str:
    parts = [
        getattr(occ, "titulo", None) or "",
        getattr(occ, "numero_nota", None) or "",
        getattr(occ, "numero_ordem", None) or "",
        getattr(occ, "posicao_funcional", None) or "",
        getattr(occ, "descricao_posicao_funcional", None) or "",
        getattr(occ, "descricao_curta_objeto", None) or "",
        getattr(occ, "descricao_longa_notificacao", None) or "",
        getattr(occ, "descricao_longa_ordem", None) or "",
        getattr(occ, "texto_confirmacao", None) or "",
        getattr(occ, "defeito", None) or "",
        getattr(occ, "causa", None) or "",
        getattr(occ, "observacoes_objeto", None) or "",
        getattr(occ, "equipamento_codigo", None) or "",
        getattr(occ, "equipamento_descricao", None) or "",
        getattr(occ, "reportado_por_id", None) or "",
        getattr(occ, "reportado_por_nome", None) or "",
        getattr(occ, "grupo_planejamento", None) or "",
    ]
    confs = confirmations if confirmations is not None else (getattr(occ, "confirmations", None) or [])
    for c in confs:
        nome = getattr(c, "nome_executante", None)
        mat = getattr(c, "matricula", None)
        ct = getattr(c, "centro_trabalho", None)
        if nome:
            parts.append(nome)
        if mat:
            parts.append(mat)
        if ct:
            parts.append(ct)
    return " ".join(p.strip() for p in parts if p)


async def get_system_settings(db: AsyncSession) -> Dict[str, Any]:
    defaults: Dict[str, Any] = {
        "daily_cutoff_start": settings.DAILY_CUTOFF_START,
        "daily_cutoff_end": settings.DAILY_CUTOFF_END,
        "default_home": settings.DEFAULT_HOME,
        "timezone": settings.TIMEZONE,
        "watch_folder_enabled": True,
        "watch_folder_path": str(settings.WATCH_FOLDER_DIR),
        "ocr_enabled": settings.OCR_ENABLED,
        "ocr_min_chars_per_page": settings.OCR_MIN_CHARS_PER_PAGE,
        "bad_actor_default_days": settings.BAD_ACTOR_DEFAULT_DAYS,
        "storage_quota_mb": None,
        "storage_warning_pct": 75,
        "storage_critical_pct": 90,
        "report_system_name": "ATC Vision",
        "report_company_name": "Confiabilidade & Auditoria SAP PM",
        "report_department": "",
        "report_author_default": "",
        "report_logo_data_url": None,
        "specialty_rules": {
            "ELETRICA": ["STGEET", "ELET", "AUTOM", "058/AT00"],
            "MECANICA": ["STGEMT", "MEC", "184/AT00", "068/AT00"],
        },
    }
    res = await db.execute(select(SystemSetting).where(SystemSetting.key == "general"))
    row = res.scalar_one_or_none()
    if row and row.value:
        return {**defaults, **row.value}
    return defaults


def _confirmation_dedup_key(c_obj: Any) -> Tuple[Any, ...]:
    return (
        getattr(c_obj, "data_execucao", None),
        getattr(c_obj, "hora_execucao", None),
        (getattr(c_obj, "centro_trabalho", None) or "").strip(),
        (getattr(c_obj, "matricula", None) or "").strip(),
        (getattr(c_obj, "nome_executante", None) or "").strip(),
        int(getattr(c_obj, "duracao_min", 0) or 0),
    )


async def _find_existing_occurrence(
    db: AsyncSession,
    parsed_occ: ParsedOccurrence,
) -> Optional[Occurrence]:
    key = parsed_occ.unique_sap_key
    if not key:
        return None

    occ_res = await db.execute(
        select(Occurrence)
        .options(selectinload(Occurrence.confirmations), selectinload(Occurrence.mappings))
        .where(Occurrence.unique_sap_key == key)
    )
    existing_occ = occ_res.scalar_one_or_none()

    # Fallback 1: consolidate Nota-only <-> Ordem-backed record via shared numero_nota
    if existing_occ is None and parsed_occ.numero_nota:
        nota_res = await db.execute(
            select(Occurrence)
            .options(selectinload(Occurrence.confirmations), selectinload(Occurrence.mappings))
            .where(Occurrence.numero_nota == parsed_occ.numero_nota)
        )
        for cand in nota_res.scalars().all():
            if (
                cand.numero_ordem is None
                or parsed_occ.numero_ordem is None
                or cand.numero_ordem == parsed_occ.numero_ordem
            ):
                return cand

    # Fallback 2: match by numero_ordem when existing record had numero_nota=None (or vice versa)
    if existing_occ is None and parsed_occ.numero_ordem:
        ord_res = await db.execute(
            select(Occurrence)
            .options(selectinload(Occurrence.confirmations), selectinload(Occurrence.mappings))
            .where(Occurrence.numero_ordem == parsed_occ.numero_ordem)
        )
        for cand in ord_res.scalars().all():
            if (
                cand.numero_nota is None
                or parsed_occ.numero_nota is None
                or cand.numero_nota == parsed_occ.numero_nota
            ):
                return cand

    return existing_occ


async def _upsert_parsed_occurrence(
    db: AsyncSession,
    pdf_doc: PdfDocument,
    parsed_occ: ParsedOccurrence,
    fl_items_to_learn: List[Dict[str, Any]],
    *,
    replace_sap_fields: bool = False,
    unit_rules: Optional[Sequence[Any]] = None,
) -> Tuple[int, int]:
    """Creates or updates one Occurrence + confirmations + PDF mapping.
    Returns (created_inc, updated_inc). Always preserves ATC human fields/comments/manual jump clearance.
    """
    key = parsed_occ.unique_sap_key
    if not key:
        return 0, 0

    if unit_rules is None:
        unit_rules = await load_active_unit_rules(db)

    existing_occ = await _find_existing_occurrence(db, parsed_occ)

    if existing_occ:
        other_count = 0
        if replace_sap_fields:
            other_res = await db.execute(
                select(func.count(OccurrencePdfMapping.id)).where(
                    OccurrencePdfMapping.occurrence_id == existing_occ.id,
                    OccurrencePdfMapping.pdf_document_id != pdf_doc.id,
                )
            )
            other_count = int(other_res.scalar() or 0)
        sole_source_refresh = replace_sap_fields and other_count == 0

        # Upgrade Nota-only key -> Ordem key cleanly without colliding with another existing row
        if parsed_occ.numero_ordem and (
            existing_occ.numero_ordem is None or existing_occ.unique_sap_key.startswith("N")
        ):
            safe_key = _clamp_str(key, 64) or key[:64]
            if safe_key != existing_occ.unique_sap_key:
                collision_res = await db.execute(
                    select(Occurrence.id).where(
                        Occurrence.unique_sap_key == safe_key,
                        Occurrence.id != existing_occ.id,
                    )
                )
                if collision_res.scalar_one_or_none() is None:
                    existing_occ.unique_sap_key = safe_key
                else:
                    log.warning(
                        "Skipped unique_sap_key upgrade %s -> %s for occurrence %s due to collision",
                        existing_occ.unique_sap_key,
                        safe_key,
                        existing_occ.id,
                    )

        existing_occ.tipo_ocorrencia = _clamp_str(parsed_occ.tipo_ocorrencia, 32) or "CORRETIVA"

        if sole_source_refresh:
            existing_occ.numero_nota = _clamp_str(parsed_occ.numero_nota, 32)
            existing_occ.numero_ordem = _clamp_str(parsed_occ.numero_ordem, 32)
            existing_occ.titulo = _clamp_str(parsed_occ.titulo, 512) or "(sem título)"
            existing_occ.status_ordem = _clamp_str(parsed_occ.status_ordem, 128)
            existing_occ.prioridade_sap = _clamp_str(parsed_occ.prioridade_sap, 64)
            existing_occ.tipo_ordem_sap = _clamp_str(parsed_occ.tipo_ordem_sap, 128)
            existing_occ.data_abertura = parsed_occ.data_abertura
            existing_occ.hora_abertura = parsed_occ.hora_abertura
            existing_occ.abertura_timestamp = parsed_occ.abertura_timestamp
            existing_occ.turno = _clamp_str(parsed_occ.turno, 32)
            existing_occ.grupo_planejamento = _clamp_str(parsed_occ.grupo_planejamento, 32)
            existing_occ.reportado_por_id = _clamp_str(parsed_occ.reportado_por_id, 64)
            existing_occ.reportado_por_nome = _clamp_str(parsed_occ.reportado_por_nome, 128)
            existing_occ.especialidade = _clamp_str(parsed_occ.especialidade, 32) or "OUTRA"
            existing_occ.posicao_funcional = _clamp_str(parsed_occ.posicao_funcional, 128)
            existing_occ.arvore_planta = _clamp_str(parsed_occ.arvore_planta, 32)
            existing_occ.descricao_posicao_funcional = parsed_occ.descricao_posicao_funcional
            existing_occ.descricao_curta_objeto = _clamp_str(parsed_occ.descricao_curta_objeto, 512)
            existing_occ.equipamento_codigo = _clamp_str(parsed_occ.equipamento_codigo, 64)
            existing_occ.equipamento_descricao = _clamp_str(parsed_occ.equipamento_descricao, 255)
            existing_occ.descricao_longa_notificacao = parsed_occ.descricao_longa_notificacao
            existing_occ.descricao_longa_ordem = parsed_occ.descricao_longa_ordem
            existing_occ.texto_confirmacao = parsed_occ.texto_confirmacao
            existing_occ.defeito = _clamp_str(parsed_occ.defeito, 255)
            existing_occ.causa = _clamp_str(parsed_occ.causa, 255)
            existing_occ.observacoes_objeto = parsed_occ.observacoes_objeto
            existing_occ.inicio_avaria = parsed_occ.inicio_avaria
            existing_occ.fim_avaria = parsed_occ.fim_avaria
            existing_occ.duracao_avaria_min = parsed_occ.duracao_avaria_min
            existing_occ.teve_pane = bool(parsed_occ.teve_pane)
            existing_occ.duracao_pane_min = float(parsed_occ.duracao_pane_min or 0.0)
            if existing_occ.teve_pane or existing_occ.duracao_pane_min > 0:
                existing_occ.teve_pane = True
                existing_occ.flag_relevante = True
            existing_occ.tem_jump_force = bool(parsed_occ.tem_jump_force)
            existing_occ.jump_origem = _clamp_str(parsed_occ.jump_origem, 32)
            existing_occ.detalhe_jump_tarefas = parsed_occ.detalhe_jump_tarefas
            # Preserve manual ATC jump clearance (jump_retirado_em or manual RETIRADO)
            if existing_occ.jump_retirado_em is not None or existing_occ.jump_status == "RETIRADO":
                existing_occ.jump_status = "RETIRADO"
            else:
                existing_occ.jump_status = _clamp_str(parsed_occ.jump_status, 32)
            existing_occ.operacoes = list(parsed_occ.operacoes or [])
            existing_occ.objetos = list(parsed_occ.objetos or [])

            await db.execute(
                delete(OccurrenceConfirmation).where(OccurrenceConfirmation.occurrence_id == existing_occ.id)
            )
            db.expire(existing_occ, ["confirmations"])
            merged_conf_rows: list[Any] = []
            for conf in parsed_occ.confirmations:
                new_c = OccurrenceConfirmation(
                    occurrence_id=existing_occ.id,
                    data_execucao=conf.data_execucao,
                    hora_execucao=conf.hora_execucao,
                    centro_trabalho=_clamp_str(conf.centro_trabalho, 64),
                    matricula=_clamp_str(conf.matricula, 32),
                    nome_executante=_clamp_str(conf.nome_executante, 128),
                    duracao_min=conf.duracao_min,
                )
                db.add(new_c)
                merged_conf_rows.append(new_c)

            existing_occ.hh_total_minutos = int(parsed_occ.hh_total_minutos or 0)
            existing_occ.quantidade_executantes = int(parsed_occ.quantidade_executantes or 0)
            conf_min, conf_max = compute_confirmation_bounds(
                merged_conf_rows,
                existing_occ.texto_confirmacao,
            )
            existing_occ.primeira_confirmacao_em = conf_min
            existing_occ.ultima_confirmacao_em = conf_max
        else:
            existing_occ.numero_nota = _clamp_str(parsed_occ.numero_nota, 32) or existing_occ.numero_nota
            existing_occ.numero_ordem = _clamp_str(parsed_occ.numero_ordem, 32) or existing_occ.numero_ordem
            if parsed_occ.titulo and parsed_occ.titulo != "(sem título)":
                existing_occ.titulo = _clamp_str(parsed_occ.titulo, 512) or "(sem título)"
            elif not existing_occ.titulo:
                existing_occ.titulo = _clamp_str(parsed_occ.titulo, 512) or "(sem título)"
            existing_occ.status_ordem = _clamp_str(parsed_occ.status_ordem, 128) or existing_occ.status_ordem
            existing_occ.prioridade_sap = _clamp_str(parsed_occ.prioridade_sap, 64) or existing_occ.prioridade_sap
            existing_occ.tipo_ordem_sap = _clamp_str(parsed_occ.tipo_ordem_sap, 128) or existing_occ.tipo_ordem_sap
            existing_occ.data_abertura = parsed_occ.data_abertura or existing_occ.data_abertura
            existing_occ.hora_abertura = parsed_occ.hora_abertura or existing_occ.hora_abertura
            existing_occ.abertura_timestamp = parsed_occ.abertura_timestamp or existing_occ.abertura_timestamp
            existing_occ.turno = _clamp_str(parsed_occ.turno, 32) or existing_occ.turno
            existing_occ.grupo_planejamento = _clamp_str(parsed_occ.grupo_planejamento, 32) or existing_occ.grupo_planejamento
            existing_occ.reportado_por_id = _clamp_str(parsed_occ.reportado_por_id, 64) or existing_occ.reportado_por_id
            existing_occ.reportado_por_nome = _clamp_str(parsed_occ.reportado_por_nome, 128) or existing_occ.reportado_por_nome
            if parsed_occ.especialidade and (parsed_occ.especialidade != "OUTRA" or not existing_occ.especialidade):
                existing_occ.especialidade = _clamp_str(parsed_occ.especialidade, 32) or "OUTRA"
            existing_occ.posicao_funcional = _clamp_str(parsed_occ.posicao_funcional, 128) or existing_occ.posicao_funcional
            existing_occ.arvore_planta = _clamp_str(parsed_occ.arvore_planta, 32) or existing_occ.arvore_planta
            existing_occ.descricao_posicao_funcional = (
                parsed_occ.descricao_posicao_funcional or existing_occ.descricao_posicao_funcional
            )
            existing_occ.descricao_curta_objeto = (
                _clamp_str(parsed_occ.descricao_curta_objeto, 512) or existing_occ.descricao_curta_objeto
            )
            existing_occ.equipamento_codigo = _clamp_str(parsed_occ.equipamento_codigo, 64) or existing_occ.equipamento_codigo
            existing_occ.equipamento_descricao = (
                _clamp_str(parsed_occ.equipamento_descricao, 255) or existing_occ.equipamento_descricao
            )
            existing_occ.descricao_longa_notificacao = (
                parsed_occ.descricao_longa_notificacao or existing_occ.descricao_longa_notificacao
            )
            existing_occ.descricao_longa_ordem = (
                parsed_occ.descricao_longa_ordem or existing_occ.descricao_longa_ordem
            )
            if parsed_occ.texto_confirmacao:
                if (
                    not existing_occ.texto_confirmacao
                    or existing_occ.texto_confirmacao in parsed_occ.texto_confirmacao
                ):
                    existing_occ.texto_confirmacao = parsed_occ.texto_confirmacao
                elif parsed_occ.texto_confirmacao not in existing_occ.texto_confirmacao:
                    existing_occ.texto_confirmacao = (
                        f"{existing_occ.texto_confirmacao}\n{parsed_occ.texto_confirmacao}"
                    )
            existing_occ.defeito = _clamp_str(parsed_occ.defeito, 255) or existing_occ.defeito
            existing_occ.causa = _clamp_str(parsed_occ.causa, 255) or existing_occ.causa
            if replace_sap_fields:
                existing_occ.observacoes_objeto = parsed_occ.observacoes_objeto
            else:
                existing_occ.observacoes_objeto = parsed_occ.observacoes_objeto or existing_occ.observacoes_objeto
            existing_occ.inicio_avaria = parsed_occ.inicio_avaria or existing_occ.inicio_avaria
            existing_occ.fim_avaria = parsed_occ.fim_avaria or existing_occ.fim_avaria
            if parsed_occ.duracao_avaria_min is not None:
                existing_occ.duracao_avaria_min = parsed_occ.duracao_avaria_min
            if parsed_occ.teve_pane is not None:
                existing_occ.teve_pane = bool(existing_occ.teve_pane or parsed_occ.teve_pane)
            if parsed_occ.duracao_pane_min is not None:
                existing_occ.duracao_pane_min = max(existing_occ.duracao_pane_min or 0.0, parsed_occ.duracao_pane_min)
            if existing_occ.teve_pane or (existing_occ.duracao_pane_min or 0.0) > 0:
                existing_occ.teve_pane = True
                existing_occ.flag_relevante = True
            if parsed_occ.tem_jump_force is not None:
                existing_occ.tem_jump_force = bool(existing_occ.tem_jump_force or parsed_occ.tem_jump_force)
            existing_occ.jump_origem = _clamp_str(parsed_occ.jump_origem, 32) or existing_occ.jump_origem
            existing_occ.detalhe_jump_tarefas = (
                parsed_occ.detalhe_jump_tarefas or existing_occ.detalhe_jump_tarefas
            )
            if (
                parsed_occ.jump_status
                and existing_occ.jump_retirado_em is None
                and (existing_occ.jump_status is None or existing_occ.jump_status == "PENDENTE")
            ):
                existing_occ.jump_status = _clamp_str(parsed_occ.jump_status, 32)

            if parsed_occ.operacoes:
                merged_ops: list[dict[str, str]] = list(existing_occ.operacoes or [])
                seen_op_nums = {str(op.get("numero") or ""): idx for idx, op in enumerate(merged_ops)}
                for op in parsed_occ.operacoes:
                    num = str(op.get("numero") or "")
                    if num and num in seen_op_nums:
                        merged_ops[seen_op_nums[num]] = op
                    elif op not in merged_ops:
                        seen_op_nums[num] = len(merged_ops)
                        merged_ops.append(op)
                existing_occ.operacoes = merged_ops
            if parsed_occ.objetos:
                merged_objs: list[dict[str, Any]] = list(existing_occ.objetos or [])
                seen_obj_keys = {
                    (o_it.get("posicao_funcional"), o_it.get("equipamento"), o_it.get("descricao"))
                    for o_it in merged_objs
                }
                for o_it in parsed_occ.objetos:
                    o_key = (o_it.get("posicao_funcional"), o_it.get("equipamento"), o_it.get("descricao"))
                    if o_key not in seen_obj_keys:
                        seen_obj_keys.add(o_key)
                        merged_objs.append(o_it)
                existing_occ.objetos = merged_objs

            merged_conf_rows = list(existing_occ.confirmations or [])
            if parsed_occ.confirmations:
                existing_by_key = {_confirmation_dedup_key(c_obj): c_obj for c_obj in merged_conf_rows}
                added_new = False
                for conf in parsed_occ.confirmations:
                    ck = _confirmation_dedup_key(conf)
                    if ck not in existing_by_key:
                        new_c = OccurrenceConfirmation(
                            occurrence_id=existing_occ.id,
                            data_execucao=conf.data_execucao,
                            hora_execucao=conf.hora_execucao,
                            centro_trabalho=_clamp_str(conf.centro_trabalho, 64),
                            matricula=_clamp_str(conf.matricula, 32),
                            nome_executante=_clamp_str(conf.nome_executante, 128),
                            duracao_min=conf.duracao_min,
                        )
                        db.add(new_c)
                        merged_conf_rows.append(new_c)
                        existing_by_key[ck] = new_c
                        added_new = True
                if added_new or existing_occ.hh_total_minutos == 0:
                    existing_occ.hh_total_minutos = sum(
                        int(getattr(c, "duracao_min", 0) or 0) for c in merged_conf_rows
                    )
                    exec_people = {
                        (getattr(c, "matricula", None) or getattr(c, "nome_executante", None) or "?")
                        for c in merged_conf_rows
                    }
                    existing_occ.quantidade_executantes = len(exec_people) if merged_conf_rows else 0
            elif parsed_occ.hh_total_minutos is not None:
                existing_occ.hh_total_minutos = max(existing_occ.hh_total_minutos or 0, parsed_occ.hh_total_minutos)
            if parsed_occ.quantidade_executantes is not None and not merged_conf_rows:
                existing_occ.quantidade_executantes = max(
                    existing_occ.quantidade_executantes or 0, parsed_occ.quantidade_executantes
                )

            conf_min, conf_max = compute_confirmation_bounds(
                merged_conf_rows,
                existing_occ.texto_confirmacao,
            )
            if conf_min is not None:
                if existing_occ.primeira_confirmacao_em is None or conf_min < existing_occ.primeira_confirmacao_em:
                    existing_occ.primeira_confirmacao_em = conf_min
            if conf_max is not None:
                if existing_occ.ultima_confirmacao_em is None or conf_max > existing_occ.ultima_confirmacao_em:
                    existing_occ.ultima_confirmacao_em = conf_max

        existing_occ.search_text = build_search_text(existing_occ, merged_conf_rows)
        matched_unit = resolve_fl_to_unit(existing_occ.posicao_funcional, unit_rules) if unit_rules else None
        existing_occ.operational_unit_id = _clamp_str(matched_unit.id, 36) if matched_unit else None
        existing_occ.area_operacional = _clamp_str(matched_unit.code, 64) if matched_unit else None

        db.add(
            OccurrencePdfMapping(
                occurrence_id=existing_occ.id,
                pdf_document_id=pdf_doc.id,
                start_page=parsed_occ.start_page,
                end_page=parsed_occ.end_page,
                field_bboxes=parsed_occ.field_bboxes,
            )
        )
        if existing_occ.posicao_funcional:
            fl_items_to_learn.append({
                "code": existing_occ.posicao_funcional,
                "description": existing_occ.descricao_posicao_funcional or existing_occ.descricao_curta_objeto,
                "arvore_planta": existing_occ.arvore_planta,
            })
        return 0, 1

    search_txt = build_search_text(parsed_occ)
    conf_min, conf_max = compute_confirmation_bounds(
        parsed_occ.confirmations,
        parsed_occ.texto_confirmacao,
    )
    matched_unit = resolve_fl_to_unit(parsed_occ.posicao_funcional, unit_rules) if unit_rules else None
    is_pane = bool(parsed_occ.teve_pane) or float(parsed_occ.duracao_pane_min or 0.0) > 0.0
    new_occ = Occurrence(
        unique_sap_key=_clamp_str(key, 64) or key[:64],
        tipo_ocorrencia=_clamp_str(parsed_occ.tipo_ocorrencia, 32) or "CORRETIVA",
        numero_nota=_clamp_str(parsed_occ.numero_nota, 32),
        numero_ordem=_clamp_str(parsed_occ.numero_ordem, 32),
        titulo=_clamp_str(parsed_occ.titulo, 512) or "(sem título)",
        status_ordem=_clamp_str(parsed_occ.status_ordem, 128),
        prioridade_sap=_clamp_str(parsed_occ.prioridade_sap, 64),
        tipo_ordem_sap=_clamp_str(parsed_occ.tipo_ordem_sap, 128),
        data_abertura=parsed_occ.data_abertura,
        hora_abertura=parsed_occ.hora_abertura,
        abertura_timestamp=parsed_occ.abertura_timestamp,
        turno=_clamp_str(parsed_occ.turno, 32),
        grupo_planejamento=_clamp_str(parsed_occ.grupo_planejamento, 32),
        reportado_por_id=_clamp_str(parsed_occ.reportado_por_id, 64),
        reportado_por_nome=_clamp_str(parsed_occ.reportado_por_nome, 128),
        especialidade=_clamp_str(parsed_occ.especialidade, 32) or "OUTRA",
        posicao_funcional=_clamp_str(parsed_occ.posicao_funcional, 128),
        arvore_planta=_clamp_str(parsed_occ.arvore_planta, 32),
        operational_unit_id=_clamp_str(matched_unit.id, 36) if matched_unit else None,
        area_operacional=_clamp_str(matched_unit.code, 64) if matched_unit else None,
        descricao_posicao_funcional=parsed_occ.descricao_posicao_funcional,
        descricao_curta_objeto=_clamp_str(parsed_occ.descricao_curta_objeto, 512),
        equipamento_codigo=_clamp_str(parsed_occ.equipamento_codigo, 64),
        equipamento_descricao=_clamp_str(parsed_occ.equipamento_descricao, 255),
        descricao_longa_notificacao=parsed_occ.descricao_longa_notificacao,
        descricao_longa_ordem=parsed_occ.descricao_longa_ordem,
        texto_confirmacao=parsed_occ.texto_confirmacao,
        defeito=_clamp_str(parsed_occ.defeito, 255),
        causa=_clamp_str(parsed_occ.causa, 255),
        observacoes_objeto=parsed_occ.observacoes_objeto,
        inicio_avaria=parsed_occ.inicio_avaria,
        fim_avaria=parsed_occ.fim_avaria,
        duracao_avaria_min=parsed_occ.duracao_avaria_min,
        teve_pane=is_pane,
        duracao_pane_min=parsed_occ.duracao_pane_min,
        tem_jump_force=parsed_occ.tem_jump_force,
        jump_origem=_clamp_str(parsed_occ.jump_origem, 32),
        detalhe_jump_tarefas=parsed_occ.detalhe_jump_tarefas,
        jump_status=_clamp_str(parsed_occ.jump_status, 32) or ("PENDENTE" if parsed_occ.tem_jump_force else None),
        hh_total_minutos=parsed_occ.hh_total_minutos,
        quantidade_executantes=parsed_occ.quantidade_executantes,
        primeira_confirmacao_em=conf_min,
        ultima_confirmacao_em=conf_max,
        operacoes=parsed_occ.operacoes,
        objetos=parsed_occ.objetos,
        flag_analisar=False,
        flag_relevante=is_pane,
        flag_destaque_reuniao=False,
        status_atc="NOVO",
        prioridade_atc=None,
        tags_customizadas=[],
        search_text=search_txt,
    )
    db.add(new_occ)
    await db.flush()

    for conf in parsed_occ.confirmations:
        db.add(
            OccurrenceConfirmation(
                occurrence_id=new_occ.id,
                data_execucao=conf.data_execucao,
                hora_execucao=conf.hora_execucao,
                centro_trabalho=_clamp_str(conf.centro_trabalho, 64),
                matricula=_clamp_str(conf.matricula, 32),
                nome_executante=_clamp_str(conf.nome_executante, 128),
                duracao_min=conf.duracao_min,
            )
        )

    db.add(
        OccurrencePdfMapping(
            occurrence_id=new_occ.id,
            pdf_document_id=pdf_doc.id,
            start_page=parsed_occ.start_page,
            end_page=parsed_occ.end_page,
            field_bboxes=parsed_occ.field_bboxes,
        )
    )
    if parsed_occ.posicao_funcional:
        fl_items_to_learn.append({
            "code": parsed_occ.posicao_funcional,
            "description": parsed_occ.descricao_posicao_funcional or parsed_occ.descricao_curta_objeto,
            "arvore_planta": parsed_occ.arvore_planta,
        })
    return 1, 0


async def _learn_locations_safe(db: AsyncSession, fl_items_to_learn: List[Dict[str, Any]]) -> None:
    if not fl_items_to_learn:
        return
    try:
        from app.services.functional_location_service import learn_functional_locations_batch

        # Isolate tree learning in a savepoint so any concurrent UniqueViolation or constraint error
        # never poisons the outer PostgreSQL transaction before commit().
        async with db.begin_nested():
            await learn_functional_locations_batch(db, fl_items_to_learn)
    except Exception as exc:
        log.warning("Failed to learn functional locations during ingestion: %s", exc)


async def ingest_pdf_file(
    db: AsyncSession,
    file_path: Path,
    original_filename: str,
    source: str = "MANUAL_UPLOAD",
    *,
    out_stats: Optional[Dict[str, Any]] = None,
    preextracted: Optional[Tuple[ExtractionResult, bool, List[str], Optional[Path]]] = None,
) -> Tuple[Optional[PdfDocument], int, int, str]:
    """Ingests a PDF file into the database.
    Returns (PdfDocument or None, created_count, updated_count, status_message).
    """
    file_hash = calculate_sha256(file_path)

    # Check for duplicate
    dup_res = await db.execute(select(PdfDocument).where(PdfDocument.file_hash_sha256 == file_hash))
    existing_doc = dup_res.scalar_one_or_none()
    if existing_doc:
        if out_stats is not None:
            out_stats["occurrences_extracted"] = 0
            out_stats["ocr_applied"] = bool(existing_doc.ocr_applied)
            out_stats["parse_warnings"] = list(existing_doc.parse_warnings or [])
        return existing_doc, 0, 0, "duplicate"

    sys_settings = await get_system_settings(db)
    ocr_enabled = sys_settings.get("ocr_enabled", True)
    ocr_min_chars = sys_settings.get("ocr_min_chars_per_page", 40)
    specialty_rules = sys_settings.get("specialty_rules")

    # Destination storage paths
    settings.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    stored_pdf_name = f"{file_hash[:16]}_{original_filename}"
    target_storage = settings.STORAGE_DIR / stored_pdf_name
    ocr_storage = settings.STORAGE_DIR / f"ocr_{stored_pdf_name}"

    def _cleanup_partial_files():
        if target_storage.exists() and file_path != target_storage:
            try:
                os.remove(target_storage)
            except OSError:
                pass
        if ocr_storage.exists():
            try:
                os.remove(ocr_storage)
            except OSError:
                pass

    try:
        if file_path != target_storage:
            shutil.copy2(file_path, target_storage)

        if preextracted is not None:
            extraction, ocr_applied, ocr_warnings, pre_ocr_path = preextracted
            if ocr_applied and pre_ocr_path and pre_ocr_path.exists() and pre_ocr_path != ocr_storage:
                shutil.copy2(pre_ocr_path, ocr_storage)
        else:
            # OCR step if needed
            viewable_path, ocr_applied, ocr_warnings = ensure_text_layer(
                target_storage, ocr_storage, enabled=ocr_enabled, min_chars_per_page=ocr_min_chars
            )

            # Extract data from viewable PDF (preserves coordinate alignment)
            with fitz.open(viewable_path) as doc:
                extraction = extract_from_document(doc, specialty_rules=specialty_rules)
    except Exception as exc:
        _cleanup_partial_files()
        raise exc

    all_warnings = ocr_warnings + extraction.warnings
    if out_stats is not None:
        out_stats["occurrences_extracted"] = len(extraction.occurrences)
        out_stats["ocr_applied"] = bool(ocr_applied)
        out_stats["parse_warnings"] = list(all_warnings)

    pdf_doc = PdfDocument(
        filename=_clamp_str(original_filename, 255) or original_filename[:255],
        file_hash_sha256=file_hash,
        storage_path=str(target_storage),
        ocr_storage_path=str(ocr_storage) if ocr_applied else None,
        report_period_start=extraction.report_period_start,
        report_period_end=extraction.report_period_end,
        emitted_at=extraction.emitted_at,
        page_count=extraction.page_count,
        ocr_applied=ocr_applied,
        ingestion_source=_clamp_str(source, 32) or "MANUAL",
        parse_warnings=all_warnings,
        page_sizes=extraction.page_sizes,
    )
    db.add(pdf_doc)
    try:
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            dup_race = await db.execute(select(PdfDocument).where(PdfDocument.file_hash_sha256 == file_hash))
            existing_race = dup_race.scalar_one_or_none()
            if existing_race:
                _cleanup_partial_files()
                return existing_race, 0, 0, "duplicate"
            raise

        created_count = 0
        updated_count = 0
        fl_items_to_learn: List[Dict[str, Any]] = []
        unit_rules = await load_active_unit_rules(db)

        for parsed_occ in extraction.occurrences:
            c_inc, u_inc = await _upsert_parsed_occurrence(
                db,
                pdf_doc,
                parsed_occ,
                fl_items_to_learn,
                replace_sap_fields=False,
                unit_rules=unit_rules,
            )
            created_count += c_inc
            updated_count += u_inc

        await _learn_locations_safe(db, fl_items_to_learn)
        await db.commit()
        await db.refresh(pdf_doc)
        return pdf_doc, created_count, updated_count, "created"
    except Exception as exc:
        await db.rollback()
        _cleanup_partial_files()
        raise exc


async def reprocess_pdf_document(
    db: AsyncSession,
    pdf_doc: PdfDocument,
) -> Dict[str, Any]:
    """Re-extracts SAP data & bounding boxes from an already ingested PdfDocument on disk.
    Preserves all ATC human fields, comments, custom tags, and manual jump clearances.
    Commits per document so batch failures stay isolated.
    """
    doc_id_str = str(pdf_doc.id)
    doc_filename = str(pdf_doc.filename)
    ocr_path = Path(pdf_doc.ocr_storage_path) if pdf_doc.ocr_storage_path else None
    orig_path = Path(pdf_doc.storage_path) if pdf_doc.storage_path else None

    has_ocr_file = bool(ocr_path and ocr_path.exists())
    has_orig_file = bool(orig_path and orig_path.exists())

    if not has_ocr_file and not has_orig_file:
        return {
            "document_id": doc_id_str,
            "filename": doc_filename,
            "status": "missing_file",
            "occurrences_extracted": 0,
            "created_count": 0,
            "updated_count": 0,
            "message": "Arquivo PDF não encontrado no disco (binário expurgado ou ausente).",
        }

    sys_settings = await get_system_settings(db)
    ocr_enabled = sys_settings.get("ocr_enabled", True)
    ocr_min_chars = sys_settings.get("ocr_min_chars_per_page", 40)
    specialty_rules = sys_settings.get("specialty_rules")

    try:
        ocr_warnings: List[str] = []
        ocr_applied = bool(pdf_doc.ocr_applied)

        if has_ocr_file:
            viewable_path = ocr_path  # type: ignore[assignment]
        else:
            viewable_path = orig_path  # type: ignore[assignment]

        doc_still_needs_ocr = False
        if ocr_enabled:
            with fitz.open(viewable_path) as probe_doc:
                doc_still_needs_ocr = needs_ocr(probe_doc, ocr_min_chars)

        if ocr_enabled and (not ocr_applied or doc_still_needs_ocr):
            ocr_source = orig_path if has_orig_file else viewable_path
            if has_orig_file:
                ocr_dst = orig_path.parent / f"ocr_{orig_path.name}"  # type: ignore[union-attr]
            else:
                ocr_dst = viewable_path.parent / f"reocr_{viewable_path.name}"
            new_viewable, ran_ocr, ocr_warnings = ensure_text_layer(
                ocr_source, ocr_dst, enabled=True, min_chars_per_page=ocr_min_chars  # type: ignore[arg-type]
            )
            if ran_ocr:
                viewable_path = new_viewable
                ocr_applied = True
                pdf_doc.ocr_storage_path = str(viewable_path)

        with fitz.open(viewable_path) as doc:
            extraction = extract_from_document(doc, specialty_rules=specialty_rules)

        pdf_doc.report_period_start = extraction.report_period_start
        pdf_doc.report_period_end = extraction.report_period_end
        pdf_doc.emitted_at = extraction.emitted_at
        pdf_doc.page_count = extraction.page_count
        pdf_doc.ocr_applied = ocr_applied
        pdf_doc.parse_warnings = ocr_warnings + extraction.warnings
        pdf_doc.page_sizes = extraction.page_sizes

        # Replace only this document's old spatial/occurrence mappings before upserting
        await db.execute(
            delete(OccurrencePdfMapping).where(OccurrencePdfMapping.pdf_document_id == pdf_doc.id)
        )
        await db.flush()

        created_count = 0
        updated_count = 0
        fl_items_to_learn: List[Dict[str, Any]] = []
        unit_rules = await load_active_unit_rules(db)

        for parsed_occ in extraction.occurrences:
            c_inc, u_inc = await _upsert_parsed_occurrence(
                db,
                pdf_doc,
                parsed_occ,
                fl_items_to_learn,
                replace_sap_fields=True,
                unit_rules=unit_rules,
            )
            created_count += c_inc
            updated_count += u_inc

        await _learn_locations_safe(db, fl_items_to_learn)
        await db.commit()
        return {
            "document_id": doc_id_str,
            "filename": doc_filename,
            "status": "reprocessed",
            "occurrences_extracted": len(extraction.occurrences),
            "created_count": created_count,
            "updated_count": updated_count,
            "message": None,
        }
    except Exception as exc:
        await db.rollback()
        log.exception("Failed to reprocess PDF document %s (%s)", doc_id_str, doc_filename)
        return {
            "document_id": doc_id_str,
            "filename": doc_filename,
            "status": "error",
            "occurrences_extracted": 0,
            "created_count": 0,
            "updated_count": 0,
            "message": str(exc),
        }


async def reprocess_documents(
    db: AsyncSession,
    *,
    document_ids: Optional[List[str]] = None,
    all_documents: bool = False,
    filename_filter: Optional[str] = None,
) -> Dict[str, Any]:
    """Reprocesses selected or all PdfDocuments in chronological order with per-document isolation."""
    if document_ids is not None:
        if len(document_ids) == 0:
            return {
                "total_requested": 0,
                "reprocessed_count": 0,
                "skipped_missing_count": 0,
                "error_count": 0,
                "total_created": 0,
                "total_updated": 0,
                "items": [],
            }
        stmt = select(PdfDocument).where(PdfDocument.id.in_(document_ids))
    elif filename_filter:
        stmt = select(PdfDocument).where(PdfDocument.filename.ilike(f"%{filename_filter}%"))
    elif all_documents:
        stmt = select(PdfDocument)
    else:
        return {
            "total_requested": 0,
            "reprocessed_count": 0,
            "skipped_missing_count": 0,
            "error_count": 0,
            "total_created": 0,
            "total_updated": 0,
            "items": [],
        }

    stmt = stmt.order_by(PdfDocument.report_period_start.asc().nulls_last(), PdfDocument.created_at.asc())
    res = await db.execute(select(PdfDocument.id).where(PdfDocument.id.in_(select(stmt.with_only_columns(PdfDocument.id).subquery().c.id))) if False else stmt)
    doc_ids = [d.id for d in res.scalars().all()]

    items: List[Dict[str, Any]] = []
    reprocessed_count = 0
    skipped_missing_count = 0
    error_count = 0
    total_created = 0
    total_updated = 0

    for did in doc_ids:
        doc = await db.get(PdfDocument, did)
        if not doc:
            continue
        item = await reprocess_pdf_document(db, doc)
        items.append(item)
        if item["status"] == "reprocessed":
            reprocessed_count += 1
        elif item["status"] == "missing_file":
            skipped_missing_count += 1
        else:
            error_count += 1
        total_created += int(item.get("created_count", 0))
        total_updated += int(item.get("updated_count", 0))

    return {
        "total_requested": len(doc_ids),
        "reprocessed_count": reprocessed_count,
        "skipped_missing_count": skipped_missing_count,
        "error_count": error_count,
        "total_created": total_created,
        "total_updated": total_updated,
        "items": items,
    }


def parse_csv_param(val: Any) -> List[str]:
    if not val:
        return []
    if isinstance(val, list):
        out: List[str] = []
        for v in val:
            out.extend(parse_csv_param(v))
        return out
    s = str(val).strip()
    if (s.startswith("[") and s.endswith("]")) or (s.startswith("(") and s.endswith(")")):
        try:
            import json
            parsed = json.loads(s)
            if isinstance(parsed, list):
                return parse_csv_param(parsed)
        except Exception:
            pass
        s = s.strip("[]()").strip()
    tokens = re.split(r"[,;\n\r]+", s)
    return [p.strip().strip("'\"") for p in tokens if p.strip().strip("'\"")]


def get_plant_tz(tz_name: Optional[str] = None) -> tzinfo:
    """Returns tzinfo for the configured plant timezone, falling back to UTC-3 on systems without tzdata."""
    name = tz_name or settings.TIMEZONE or "America/Sao_Paulo"
    try:
        return ZoneInfo(name)
    except Exception:
        if name in ("America/Sao_Paulo", "America/Fortaleza", "America/Recife", "Brazil/East"):
            return timezone(timedelta(hours=-3))
        return timezone.utc


def plant_now_naive(tz_name: Optional[str] = None) -> datetime:
    """Returns current plant-local datetime as naive (matching SAP naive columns)."""
    return datetime.now(get_plant_tz(tz_name)).replace(tzinfo=None)


def parse_filter_datetime(
    val: Any,
    is_end: bool = False,
    tz_name: Optional[str] = None,
) -> Optional[datetime]:
    if not val:
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        clean = s.replace("Z", "+00:00").replace("z", "+00:00")
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is not None:
            dt = dt.astimezone(get_plant_tz(tz_name)).replace(tzinfo=None)
        if is_end and len(s) == 10:
            dt = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
        return dt
    except Exception:
        try:
            d = datetime.strptime(s[:10], "%Y-%m-%d")
            if is_end:
                d = d.replace(hour=23, minute=59, second=59, microsecond=999999)
            return d
        except Exception:
            return None


async def apply_occurrence_filters(
    query,
    filters: Dict[str, Any],
    db: AsyncSession,
):
    """Applies shared filters to an Occurrence select statement."""
    # Preset handling
    preset_id = filters.get("preset_id")
    if preset_id:
        p_res = await db.execute(select(FilterPreset).where(FilterPreset.id == str(preset_id)))
        preset = p_res.scalar_one_or_none()
        if preset and preset.filter_payload:
            payload = preset.filter_payload
            caller_has_fl = "fl_prefixes" in filters and filters["fl_prefixes"] is not None
            # Merge preset payload with caller filters (only fill missing/None keys;
            # never overwrite explicit False, [], or empty overrides).
            for k, v in payload.items():
                if k == "functional_locations_prefixes" and caller_has_fl:
                    continue
                if k not in filters or filters[k] is None:
                    filters[k] = v

    dt_start = parse_filter_datetime(filters.get("start"), is_end=False)
    dt_end = parse_filter_datetime(filters.get("end"), is_end=True)

    if dt_start is not None or dt_end is not None:
        date_mode = str(filters.get("date_mode") or "abertura").lower()

        opening_conds = []
        if dt_start is not None:
            opening_conds.append(Occurrence.abertura_timestamp >= dt_start)
        if dt_end is not None:
            opening_conds.append(Occurrence.abertura_timestamp <= dt_end)
        opening_clause = and_(*opening_conds) if opening_conds else None

        if date_mode in ("confirmacao", "atividade"):
            start_date = dt_start.date() if dt_start is not None else None
            end_date = dt_end.date() if dt_end is not None else None
            # For midnight-only SAP confirmation dates (no explicit clock time), a morning shift cutoff
            # like 2026-11-11T06:00:00 must not pull in date-only confirmations from 2026-11-11.
            midnight_end_date = end_date
            if dt_end is not None and end_date is not None:
                is_full_day_end = dt_end.time() >= time(23, 59, 0)
                if not is_full_day_end and (start_date is None or end_date > start_date) and dt_end.time() < time(12, 0, 0):
                    midnight_end_date = end_date - timedelta(days=1)

            is_midnight_conf = and_(
                func.extract("hour", Occurrence.ultima_confirmacao_em) == 0,
                func.extract("minute", Occurrence.ultima_confirmacao_em) == 0,
                func.extract("second", Occurrence.ultima_confirmacao_em) == 0,
            )
            exact_conf_conds = [
                Occurrence.ultima_confirmacao_em.isnot(None),
                not_(is_midnight_conf),
            ]
            if dt_start is not None:
                exact_conf_conds.append(Occurrence.ultima_confirmacao_em >= dt_start)
            if dt_end is not None:
                exact_conf_conds.append(Occurrence.ultima_confirmacao_em <= dt_end)

            midnight_conds = [
                Occurrence.ultima_confirmacao_em.isnot(None),
                is_midnight_conf,
            ]
            if start_date is not None:
                midnight_conds.append(Occurrence.ultima_confirmacao_em >= datetime.combine(start_date, time(0, 0, 0)))
            if midnight_end_date is not None:
                midnight_conds.append(Occurrence.ultima_confirmacao_em <= datetime.combine(midnight_end_date, time(0, 0, 0)))

            conf_row_conds = [
                OccurrenceConfirmation.occurrence_id == Occurrence.id,
                OccurrenceConfirmation.data_execucao.isnot(None),
                or_(
                    OccurrenceConfirmation.hora_execucao.is_(None),
                    OccurrenceConfirmation.hora_execucao == time(0, 0, 0),
                ),
            ]
            if start_date is not None:
                conf_row_conds.append(OccurrenceConfirmation.data_execucao >= start_date)
            if midnight_end_date is not None:
                conf_row_conds.append(OccurrenceConfirmation.data_execucao <= midnight_end_date)

            conf_clause = or_(
                and_(*exact_conf_conds),
                and_(*midnight_conds),
                exists(select(OccurrenceConfirmation.id).where(*conf_row_conds)),
            )

            if date_mode == "confirmacao":
                query = query.where(conf_clause)
            else:  # "atividade": opened OR confirmed within the period
                query = query.where(or_(opening_clause, conf_clause))
        else:
            if opening_clause is not None:
                query = query.where(opening_clause)

    doc_ids = parse_csv_param(filters.get("document_ids"))
    if doc_ids:
        query = query.where(
            exists(
                select(OccurrencePdfMapping.id).where(
                    OccurrencePdfMapping.occurrence_id == Occurrence.id,
                    OccurrencePdfMapping.pdf_document_id.in_(doc_ids),
                )
            )
        )

    q = filters.get("q")
    keywords = parse_csv_param(filters.get("keywords"))
    all_keywords = []
    if q and str(q).strip():
        all_keywords.append(str(q).strip())
    all_keywords.extend(keywords)

    if all_keywords:
        for kw in all_keywords:
            pattern = f"%{kw}%"
            query = query.where(
                or_(
                    Occurrence.titulo.ilike(pattern),
                    Occurrence.search_text.ilike(pattern),
                    Occurrence.posicao_funcional.ilike(pattern),
                    Occurrence.descricao_posicao_funcional.ilike(pattern),
                    Occurrence.defeito.ilike(pattern),
                    Occurrence.causa.ilike(pattern),
                )
            )

    nota = filters.get("nota")
    if nota:
        query = query.where(Occurrence.numero_nota.ilike(f"%{nota}%"))

    ordem = filters.get("ordem")
    if ordem:
        query = query.where(Occurrence.numero_ordem.ilike(f"%{ordem}%"))

    raw_fl_prefixes = (
        filters["fl_prefixes"]
        if ("fl_prefixes" in filters and isinstance(filters["fl_prefixes"], list))
        else (filters.get("fl_prefixes") or filters.get("functional_locations_prefixes"))
    )
    fl_prefixes = parse_csv_param(raw_fl_prefixes)
    if fl_prefixes:
        conditions = []
        for p in fl_prefixes:
            p_clean = p.strip()
            if not p_clean:
                continue
            cond = build_fl_prefix_sql_condition(
                Occurrence.posicao_funcional,
                p_clean,
                "prefix",
                arvore_column=Occurrence.arvore_planta,
                allow_non_bt_substring=True,
            )
            if cond is not None:
                conditions.append(cond)
        if conditions:
            query = query.where(or_(*conditions))

    arvores = parse_csv_param(filters.get("arvores"))
    if arvores:
        query = query.where(Occurrence.arvore_planta.in_(arvores))

    areas_op = parse_csv_param(filters.get("areas_operacionais"))
    if areas_op:
        areas_norm = [a.strip().upper() for a in areas_op if a and a.strip()]
        if areas_norm:
            rules_res = await db.execute(
                select(OperationalUnitRule)
                .join(OperationalUnit, OperationalUnitRule.operational_unit_id == OperationalUnit.id)
                .where(
                    OperationalUnit.is_active.is_(True),
                    func.upper(func.trim(OperationalUnit.code)).in_(areas_norm),
                )
            )
            matched_rules = rules_res.scalars().all()
            rule_conds = []
            for r in matched_rules:
                r_cond = build_fl_prefix_sql_condition(
                    Occurrence.posicao_funcional,
                    r.fl_pattern,
                    r.match_type,
                    allow_non_bt_substring=False,
                )
                if r_cond is not None:
                    rule_conds.append(r_cond)

            fallback_targets = [
                func.upper(func.trim(Occurrence.arvore_planta)).in_(areas_norm),
                *rule_conds,
            ]
            query = query.where(
                or_(
                    func.upper(func.trim(Occurrence.area_operacional)).in_(areas_norm),
                    and_(
                        or_(
                            Occurrence.area_operacional.is_(None),
                            func.trim(Occurrence.area_operacional) == "",
                        ),
                        or_(*fallback_targets),
                    ),
                )
            )

    fl_desc = filters.get("fl_desc")
    if fl_desc:
        query = query.where(Occurrence.descricao_posicao_funcional.ilike(f"%{fl_desc}%"))

    specialties = parse_csv_param(filters.get("specialties"))
    if specialties:
        query = query.where(Occurrence.especialidade.in_(specialties))

    turnos = parse_csv_param(filters.get("turnos"))
    if turnos:
        query = query.where(Occurrence.turno.in_(turnos))

    planning_groups = parse_csv_param(filters.get("planning_groups"))
    if planning_groups:
        query = query.where(Occurrence.grupo_planejamento.in_(planning_groups))

    reportado_por_ids = parse_csv_param(filters.get("reportado_por_ids"))
    if reportado_por_ids:
        query = query.where(Occurrence.reportado_por_id.in_(reportado_por_ids))

    tipos = parse_csv_param(filters.get("tipos"))
    if tipos:
        query = query.where(Occurrence.tipo_ocorrencia.in_(tipos))

    status_atc = parse_csv_param(filters.get("status_atc"))
    if status_atc:
        query = query.where(Occurrence.status_atc.in_(status_atc))

    prioridade_atc = parse_csv_param(filters.get("prioridade_atc"))
    if prioridade_atc:
        query = query.where(Occurrence.prioridade_atc.in_(prioridade_atc))

    prioridade_sap = parse_csv_param(filters.get("prioridade_sap"))
    if prioridade_sap:
        query = query.where(Occurrence.prioridade_sap.in_(prioridade_sap))

    jump_status = filters.get("jump_status")
    if jump_status and str(jump_status).upper() != "ALL":
        js_upper = str(jump_status).upper()
        if js_upper == "PENDENTE":
            query = query.where(
                Occurrence.tem_jump_force.is_(True),
                or_(Occurrence.jump_status == "PENDENTE", Occurrence.jump_status.is_(None)),
            )
        else:
            query = query.where(Occurrence.jump_status == js_upper)

    tags = parse_csv_param(filters.get("tags"))
    if tags:
        for t in tags:
            query = query.where(func.cast(Occurrence.tags_customizadas, String).ilike(f"%{t}%"))

    def to_bool(val: Any) -> bool:
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.lower() in ("true", "1", "t", "yes")
        return bool(val)

    if to_bool(filters.get("only_pane")):
        query = query.where(Occurrence.teve_pane.is_(True))

    if to_bool(filters.get("only_jump")):
        query = query.where(Occurrence.tem_jump_force.is_(True))

    if to_bool(filters.get("only_relevant")):
        query = query.where(Occurrence.flag_relevante.is_(True))

    if to_bool(filters.get("only_analyze")):
        query = query.where(Occurrence.flag_analisar.is_(True))

    if to_bool(filters.get("only_meeting")):
        query = query.where(Occurrence.flag_destaque_reuniao.is_(True))

    return query


def apply_occurrence_sorting(query, sort_key: Optional[str] = "abertura_desc"):
    if sort_key == "abertura_asc":
        return query.order_by(
            Occurrence.abertura_timestamp.asc().nulls_last(),
            Occurrence.numero_ordem.asc().nulls_last(),
        )
    elif sort_key == "confirmacao_desc":
        return query.order_by(
            Occurrence.ultima_confirmacao_em.desc().nulls_last(),
            Occurrence.abertura_timestamp.desc().nulls_last(),
        )
    elif sort_key == "confirmacao_asc":
        return query.order_by(
            Occurrence.ultima_confirmacao_em.asc().nulls_last(),
            Occurrence.abertura_timestamp.asc().nulls_last(),
        )
    elif sort_key == "atividade_desc":
        return query.order_by(
            func.coalesce(Occurrence.ultima_confirmacao_em, Occurrence.abertura_timestamp).desc().nulls_last(),
            Occurrence.abertura_timestamp.desc().nulls_last(),
        )
    elif sort_key == "arvore_asc":
        return query.order_by(
            Occurrence.arvore_planta.asc().nulls_last(),
            Occurrence.posicao_funcional.asc().nulls_last(),
            Occurrence.abertura_timestamp.desc().nulls_last(),
            Occurrence.numero_ordem.asc().nulls_last(),
        )
    elif sort_key == "arvore_desc":
        return query.order_by(
            Occurrence.arvore_planta.desc().nulls_last(),
            Occurrence.posicao_funcional.desc().nulls_last(),
            Occurrence.abertura_timestamp.desc().nulls_last(),
        )
    elif sort_key == "arvore_abertura_asc":
        return query.order_by(
            Occurrence.arvore_planta.asc().nulls_last(),
            Occurrence.posicao_funcional.asc().nulls_last(),
            Occurrence.abertura_timestamp.asc().nulls_last(),
            Occurrence.numero_ordem.asc().nulls_last(),
        )
    elif sort_key == "data_desc_arvore":
        return query.order_by(
            Occurrence.data_abertura.desc().nulls_last(),
            Occurrence.arvore_planta.asc().nulls_last(),
            Occurrence.posicao_funcional.asc().nulls_last(),
            Occurrence.hora_abertura.asc().nulls_last(),
            Occurrence.numero_ordem.asc().nulls_last(),
        )
    elif sort_key == "data_asc_arvore":
        return query.order_by(
            Occurrence.data_abertura.asc().nulls_last(),
            Occurrence.arvore_planta.asc().nulls_last(),
            Occurrence.posicao_funcional.asc().nulls_last(),
            Occurrence.hora_abertura.asc().nulls_last(),
            Occurrence.numero_ordem.asc().nulls_last(),
        )
    elif sort_key == "pane_desc":
        return query.order_by(
            Occurrence.duracao_pane_min.desc(),
            Occurrence.abertura_timestamp.desc().nulls_last(),
        )
    elif sort_key == "relevance":
        return query.order_by(
            Occurrence.flag_destaque_reuniao.desc(),
            Occurrence.flag_relevante.desc(),
            Occurrence.flag_analisar.desc(),
            Occurrence.abertura_timestamp.desc().nulls_last(),
        )
    else:  # abertura_desc default
        return query.order_by(
            Occurrence.abertura_timestamp.desc().nulls_last(),
            Occurrence.numero_ordem.desc().nulls_last(),
        )
