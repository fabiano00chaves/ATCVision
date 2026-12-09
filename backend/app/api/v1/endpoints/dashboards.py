from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.api.v1.endpoints.occurrences import build_summary_out
from app.db.models import Occurrence, User
from app.db.session import get_db
from app.schemas.dashboard import (
    BadActorItem,
    BadActorsOut,
    DayBreakdown,
    FailureModesOut,
    JumpsOut,
    KpisOut,
    MatrixCell,
    QualityCard,
)
from app.services.occurrence_service import apply_occurrence_filters, get_system_settings, plant_now_naive
from app.services.operational_unit_service import load_unit_maps

router = APIRouter()


@router.get("/kpis", response_model=KpisOut)
async def get_kpis(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    filters = dict(request.query_params)
    base_query = select(Occurrence)
    filtered = await apply_occurrence_filters(base_query, filters, db)

    res = await db.execute(filtered)
    occurrences = res.scalars().all()

    total = len(occurrences)
    by_tipo: Dict[str, int] = defaultdict(int)
    by_especialidade: Dict[str, int] = defaultdict(int)
    by_arvore_counts: Dict[str, int] = defaultdict(int)
    by_arvore_pane: Dict[str, float] = defaultdict(float)
    by_area_counts: Dict[str, int] = defaultdict(int)
    by_area_pane: Dict[str, float] = defaultdict(float)
    by_turno: Dict[str, int] = defaultdict(int)

    pane_count = 0
    pane_total_min = 0.0
    jump_count = 0
    jump_pendentes = 0
    meeting_count = 0
    relevant_count = 0
    hh_total_min = 0

    pane_durations: List[float] = []
    pane_durations_arvore: Dict[str, List[float]] = defaultdict(list)
    pane_durations_area: Dict[str, List[float]] = defaultdict(list)
    pane_durations_esp: Dict[str, List[float]] = defaultdict(list)

    by_day_dict: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {"CORRETIVA": 0, "NOTIFICACAO_GERAL": 0, "PREVENTIVA_CONDICAO": 0, "PREVENTIVA_TEMPO": 0, "pane_min": 0.0}
    )

    for o in occurrences:
        by_tipo[o.tipo_ocorrencia] += 1
        by_especialidade[o.especialidade] += 1
        arv = o.arvore_planta or "OUTRA"
        area_op = (o.area_operacional or o.arvore_planta or "OUTRA").strip() or "OUTRA"
        by_arvore_counts[arv] += 1
        by_area_counts[area_op] += 1
        if o.turno:
            by_turno[o.turno] += 1

        pane_dur = 0.0
        if o.teve_pane:
            pane_count += 1
            pane_dur = o.duracao_pane_min if (o.duracao_pane_min or 0) > 0 else (o.duracao_avaria_min or 0.0)
            pane_total_min += pane_dur
            by_arvore_pane[arv] += pane_dur
            by_area_pane[area_op] += pane_dur
            if pane_dur > 0:
                pane_durations.append(pane_dur)
                pane_durations_arvore[arv].append(pane_dur)
                pane_durations_area[area_op].append(pane_dur)
                pane_durations_esp[o.especialidade].append(pane_dur)

        if o.tem_jump_force:
            jump_count += 1
            if (o.jump_status or "PENDENTE") != "RETIRADO":
                jump_pendentes += 1

        if getattr(o, "flag_destaque_reuniao", False):
            meeting_count += 1
        if o.flag_relevante:
            relevant_count += 1

        hh_total_min += int(o.hh_total_minutos or 0)

        date_mode = str(filters.get("date_mode") or "abertura").lower()
        bucket_date = None
        if date_mode in ("confirmacao", "atividade") and getattr(o, "ultima_confirmacao_em", None):
            bucket_date = o.ultima_confirmacao_em.date()
        if bucket_date is None:
            bucket_date = o.data_abertura or (o.abertura_timestamp.date() if o.abertura_timestamp else None)
        if bucket_date:
            d_str = bucket_date.isoformat()
            by_day_dict[d_str][o.tipo_ocorrencia] = by_day_dict[d_str].get(o.tipo_ocorrencia, 0) + 1
            if o.teve_pane:
                by_day_dict[d_str]["pane_min"] += pane_dur

    mttr_min = round(sum(pane_durations) / len(pane_durations), 1) if pane_durations else None

    unit_order_map, _, unit_meta_map = await load_unit_maps(db)

    def _area_sort_key(item: Dict[str, Any]) -> tuple:
        code_u = str(item.get("area") or "").upper()
        if code_u in unit_order_map:
            return (0, unit_order_map[code_u], code_u)
        if code_u == "OUTRA":
            return (2, 0, code_u)
        return (1, 0, code_u)

    by_area_operacional = sorted(
        [
            {
                "area": k,
                "name": unit_meta_map.get(k.upper(), {}).get("name", k),
                "color": unit_meta_map.get(k.upper(), {}).get("color"),
                "count": v,
                "pane_min": round(by_area_pane[k], 1),
            }
            for k, v in by_area_counts.items()
        ],
        key=_area_sort_key,
    )
    mttr_by_area_operacional = sorted(
        [
            {
                "area": k,
                "name": unit_meta_map.get(k.upper(), {}).get("name", k),
                "color": unit_meta_map.get(k.upper(), {}).get("color"),
                "mttr_min": round(sum(durs) / len(durs), 1),
                "count": len(durs),
            }
            for k, durs in pane_durations_area.items()
        ],
        key=_area_sort_key,
    )

    mttr_by_arvore = sorted(
        [
            {"arvore": arv, "mttr_min": round(sum(durs) / len(durs), 1), "count": len(durs)}
            for arv, durs in pane_durations_arvore.items()
        ],
        key=lambda x: (-x["count"], x["arvore"]),
    )
    mttr_by_esp = sorted(
        [
            {"especialidade": esp, "mttr_min": round(sum(durs) / len(durs), 1), "count": len(durs)}
            for esp, durs in pane_durations_esp.items()
        ],
        key=lambda x: (-x["count"], x["especialidade"]),
    )

    by_day = [
        DayBreakdown(
            date=d,
            **{k: (round(v, 1) if k == "pane_min" else v) for k, v in data.items()},
        )
        for d, data in sorted(by_day_dict.items())
    ]

    return KpisOut(
        total=total,
        by_tipo=sorted([{"tipo": k, "count": v} for k, v in by_tipo.items()], key=lambda x: (-x["count"], x["tipo"])),
        by_especialidade=sorted([{"especialidade": k, "count": v} for k, v in by_especialidade.items()], key=lambda x: (-x["count"], x["especialidade"])),
        by_arvore=sorted([{"arvore": k, "count": v, "pane_min": round(by_arvore_pane[k], 1)} for k, v in by_arvore_counts.items()], key=lambda x: (-x["count"], x["arvore"])),
        by_area_operacional=by_area_operacional,
        by_turno=sorted([{"turno": k, "count": v} for k, v in by_turno.items()], key=lambda x: (-x["count"], x["turno"])),
        pane_count=pane_count,
        pane_total_min=round(pane_total_min, 1),
        jump_count=jump_count,
        jump_pendentes=jump_pendentes,
        meeting_count=meeting_count,
        relevant_count=relevant_count,
        hh_total_min=hh_total_min,
        mttr_min=mttr_min,
        mttr_by_arvore=mttr_by_arvore,
        mttr_by_area_operacional=mttr_by_area_operacional,
        mttr_by_especialidade=mttr_by_esp,
        by_day=by_day,
    )


@router.get("/bad-actors", response_model=BadActorsOut)
async def get_bad_actors(
    request: Request,
    days: Optional[int] = Query(None, ge=1, le=90),
    min_count: int = Query(2, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.core.config import settings
    sys_settings = await get_system_settings(db)
    if days is None:
        days = int(sys_settings.get("bad_actor_default_days", settings.BAD_ACTOR_DEFAULT_DAYS))

    filters = dict(request.query_params)
    filters.pop("days", None)
    filters.pop("min_count", None)

    has_explicit_window = bool(filters.get("start") or filters.get("end"))
    query = select(Occurrence).where(Occurrence.posicao_funcional.isnot(None))

    if not has_explicit_window:
        now_dt = plant_now_naive(sys_settings.get("timezone"))
        since_dt = now_dt - timedelta(days=days)
        query = query.where(Occurrence.abertura_timestamp >= since_dt)

    query = await apply_occurrence_filters(query, filters, db)
    query = query.order_by(Occurrence.abertura_timestamp.desc().nulls_last())

    res = await db.execute(query)
    occurrences = res.scalars().all()

    groups: Dict[str, List[Occurrence]] = defaultdict(list)
    for o in occurrences:
        if o.posicao_funcional:
            groups[o.posicao_funcional].append(o)

    bad_actors = []
    for pf, items in groups.items():
        if len(items) >= min_count:
            pane_sum = sum(
                (o.duracao_pane_min if (o.duracao_pane_min or 0) > 0 else (o.duracao_avaria_min or 0.0))
                for o in items
                if o.teve_pane
            )
            desc_str = next(
                (o.descricao_posicao_funcional or o.descricao_curta_objeto for o in items if o.descricao_posicao_funcional or o.descricao_curta_objeto),
                None,
            )
            arvore_str = next((o.arvore_planta for o in items if o.arvore_planta), None)
            bad_actors.append(
                BadActorItem(
                    posicao_funcional=pf,
                    descricao=desc_str,
                    arvore=arvore_str,
                    count=len(items),
                    pane_min=round(pane_sum, 1),
                    last_at=items[0].abertura_timestamp,
                    occurrences=[
                        {
                            "id": o.id,
                            "titulo": o.titulo,
                            "abertura_timestamp": o.abertura_timestamp,
                            "teve_pane": o.teve_pane,
                            "duracao_pane_min": o.duracao_pane_min if (o.duracao_pane_min or 0) > 0 else (o.duracao_avaria_min or 0.0),
                        }
                        for o in items[:5]
                    ],
                )
            )

    bad_actors.sort(key=lambda x: (x.count, x.pane_min), reverse=True)
    return BadActorsOut(days=days, items=bad_actors)


@router.get("/failure-modes", response_model=FailureModesOut)
async def get_failure_modes(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    filters = dict(request.query_params)
    base_query = select(Occurrence)
    filtered = await apply_occurrence_filters(base_query, filters, db)

    res = await db.execute(filtered)
    occurrences = res.scalars().all()

    matrix_counts: Dict[tuple[str, str], int] = defaultdict(int)
    top_defeitos: Dict[str, int] = defaultdict(int)
    top_causas: Dict[str, int] = defaultdict(int)

    causa_nao_encontrada = 0
    analise_nao_realizada = 0
    sem_causa = 0
    sem_defeito = 0
    poor_quality_count = 0

    for o in occurrences:
        d = (o.defeito or "").strip()
        c = (o.causa or "").strip()
        c_lower = c.lower()
        has_deficit = False

        if not d:
            sem_defeito += 1
            has_deficit = True
        else:
            top_defeitos[d] += 1

        if not c:
            sem_causa += 1
            has_deficit = True
        else:
            top_causas[c] += 1
            if "não encontrada" in c_lower or "nao encontrada" in c_lower:
                causa_nao_encontrada += 1
                has_deficit = True
            if "não realizado" in c_lower or "nao realizado" in c_lower or "não realizada" in c_lower or "nao realizada" in c_lower:
                analise_nao_realizada += 1
                has_deficit = True

        if has_deficit:
            poor_quality_count += 1

        if d and c:
            matrix_counts[(d, c)] += 1

    matrix = [
        MatrixCell(defeito=k[0], causa=k[1], count=v)
        for k, v in sorted(matrix_counts.items(), key=lambda kv: kv[1], reverse=True)[:30]
    ]

    total = len(occurrences)
    pct = round((poor_quality_count / total * 100), 1) if total > 0 else 0.0

    quality = QualityCard(
        total=total,
        causa_nao_encontrada=causa_nao_encontrada,
        analise_nao_realizada=analise_nao_realizada,
        sem_causa=sem_causa,
        sem_defeito=sem_defeito,
        pct_baixa_qualidade=pct,
    )

    top_d_list = [{"label": k, "count": v} for k, v in sorted(top_defeitos.items(), key=lambda kv: kv[1], reverse=True)[:10]]
    top_c_list = [{"label": k, "count": v} for k, v in sorted(top_causas.items(), key=lambda kv: kv[1], reverse=True)[:10]]

    return FailureModesOut(
        matrix=matrix,
        top_defeitos=top_d_list,
        top_causas=top_c_list,
        quality=quality,
    )


@router.get("/jumps", response_model=JumpsOut)
async def get_jumps(
    request: Request,
    jump_status: Optional[str] = Query("ALL"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    filters = dict(request.query_params)
    filters["only_jump"] = True
    if jump_status:
        filters["jump_status"] = jump_status

    base_query = (
        select(Occurrence)
        .options(
            selectinload(Occurrence.mappings),
            selectinload(Occurrence.comments),
        )
    )
    filtered = await apply_occurrence_filters(base_query, filters, db)
    filtered = filtered.order_by(Occurrence.abertura_timestamp.desc().nulls_last())

    res = await db.execute(filtered)
    occurrences = res.scalars().all()

    pf_counts: Dict[str, int] = defaultdict(int)
    for o in occurrences:
        if o.posicao_funcional:
            pf_counts[o.posicao_funcional] += 1

    items = [build_summary_out(o, pf_counts=pf_counts) for o in occurrences]
    return JumpsOut(items=items, total=len(items))
