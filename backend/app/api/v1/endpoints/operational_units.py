from __future__ import annotations

from typing import Dict, List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_admin, get_current_user
from app.db.models import Occurrence, OperationalUnit, OperationalUnitRule, User
from app.db.session import get_db
from app.schemas.common import MessageResponse
from app.schemas.operational_unit import (
    OperationalUnitCreate,
    OperationalUnitOut,
    OperationalUnitPreviewRequest,
    OperationalUnitPreviewResult,
    OperationalUnitRuleBatchCreate,
    OperationalUnitRuleOut,
    OperationalUnitSyncResult,
    OperationalUnitUpdate,
)
from app.services.operational_unit_service import (
    get_occurrence_counts_by_unit,
    preview_rule_matches,
    sync_occurrences_operational_units,
)

router = APIRouter()


async def _load_unit_out(db: AsyncSession, unit_id: str) -> OperationalUnitOut:
    res = await db.execute(
        select(OperationalUnit)
        .options(selectinload(OperationalUnit.rules))
        .where(OperationalUnit.id == unit_id)
        .execution_options(populate_existing=True)
    )
    unit = res.scalar_one_or_none()
    if not unit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unidade operacional não encontrada")
    cnt_res = await db.execute(
        select(func.count(Occurrence.id)).where(Occurrence.operational_unit_id == unit.id)
    )
    occ_count = int(cnt_res.scalar() or 0)
    return OperationalUnitOut(
        id=unit.id,
        code=unit.code,
        name=unit.name,
        description=unit.description,
        color=unit.color,
        sort_order=unit.sort_order,
        is_active=unit.is_active,
        created_at=unit.created_at,
        updated_at=unit.updated_at,
        rules=[OperationalUnitRuleOut.model_validate(r) for r in (unit.rules or [])],
        occurrence_count=occ_count,
    )


@router.get("", response_model=List[OperationalUnitOut])
async def list_operational_units(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    res = await db.execute(
        select(OperationalUnit)
        .options(selectinload(OperationalUnit.rules))
        .order_by(OperationalUnit.sort_order.asc(), OperationalUnit.code.asc())
    )
    units = res.scalars().all()
    counts: Dict[str, int] = await get_occurrence_counts_by_unit(db)
    return [
        OperationalUnitOut(
            id=u.id,
            code=u.code,
            name=u.name,
            description=u.description,
            color=u.color,
            sort_order=u.sort_order,
            is_active=u.is_active,
            created_at=u.created_at,
            updated_at=u.updated_at,
            rules=[OperationalUnitRuleOut.model_validate(r) for r in (u.rules or [])],
            occurrence_count=counts.get(u.id, 0),
        )
        for u in units
    ]


@router.post("/preview-matches", response_model=OperationalUnitPreviewResult)
async def preview_operational_unit_matches(
    payload: OperationalUnitPreviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await preview_rule_matches(
        db=db,
        fl_pattern=payload.fl_pattern,
        match_type=payload.match_type,
        exclude_unit_id=payload.exclude_unit_id,
    )
    return OperationalUnitPreviewResult(**result)


@router.post("/sync", response_model=OperationalUnitSyncResult)
async def sync_operational_units(
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    summary = await sync_occurrences_operational_units(db, commit=True)
    return OperationalUnitSyncResult(**summary)


@router.delete("/rules/{rule_id}", response_model=MessageResponse)
async def delete_operational_unit_rule(
    rule_id: str,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    res = await db.execute(select(OperationalUnitRule).where(OperationalUnitRule.id == rule_id))
    rule = res.scalar_one_or_none()
    if not rule:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Regra não encontrada")
    await db.delete(rule)
    await db.flush()
    await sync_occurrences_operational_units(db, commit=False)
    await db.commit()
    return MessageResponse(message="Regra removida e ocorrências sincronizadas", ok=True)


@router.post("", response_model=OperationalUnitOut, status_code=status.HTTP_201_CREATED)
async def create_operational_unit(
    payload: OperationalUnitCreate,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    dup_res = await db.execute(select(OperationalUnit).where(OperationalUnit.code == payload.code))
    if dup_res.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Já existe uma unidade operacional com código '{payload.code}'.",
        )

    unit = OperationalUnit(
        code=payload.code,
        name=payload.name,
        description=payload.description.strip() if payload.description else None,
        color=(payload.color or "#0ea5e9").strip(),
        sort_order=payload.sort_order,
        is_active=payload.is_active,
    )
    db.add(unit)
    await db.flush()

    if payload.rules:
        seen: set[tuple[str, str]] = set()
        for r in payload.rules:
            key = (r.fl_pattern, r.match_type)
            if key in seen:
                continue
            seen.add(key)
            db.add(
                OperationalUnitRule(
                    operational_unit_id=unit.id,
                    fl_pattern=r.fl_pattern,
                    match_type=r.match_type,
                    priority=r.priority,
                    notes=r.notes,
                )
            )
        await db.flush()

    await sync_occurrences_operational_units(db, commit=False)
    await db.commit()
    return await _load_unit_out(db, unit.id)


@router.patch("/{unit_id}", response_model=OperationalUnitOut)
async def update_operational_unit(
    unit_id: str,
    payload: OperationalUnitUpdate,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    res = await db.execute(select(OperationalUnit).where(OperationalUnit.id == unit_id))
    unit = res.scalar_one_or_none()
    if not unit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unidade operacional não encontrada")

    if payload.code is not None and payload.code != unit.code:
        dup_res = await db.execute(
            select(OperationalUnit).where(OperationalUnit.code == payload.code, OperationalUnit.id != unit_id)
        )
        if dup_res.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Já existe uma unidade operacional com código '{payload.code}'.",
            )
        unit.code = payload.code

    if payload.name is not None:
        unit.name = payload.name
    if payload.description is not None:
        unit.description = payload.description.strip() or None
    if payload.color is not None:
        unit.color = payload.color.strip() or "#0ea5e9"
    if payload.sort_order is not None:
        unit.sort_order = payload.sort_order
    if payload.is_active is not None:
        unit.is_active = payload.is_active

    await db.flush()
    await sync_occurrences_operational_units(db, commit=False)
    await db.commit()
    return await _load_unit_out(db, unit.id)


@router.delete("/{unit_id}", response_model=MessageResponse)
async def delete_operational_unit(
    unit_id: str,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    res = await db.execute(select(OperationalUnit).where(OperationalUnit.id == unit_id))
    unit = res.scalar_one_or_none()
    if not unit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unidade operacional não encontrada")
    await db.delete(unit)
    await db.flush()
    await sync_occurrences_operational_units(db, commit=False)
    await db.commit()
    return MessageResponse(message="Unidade operacional excluída e ocorrências sincronizadas", ok=True)


@router.post("/{unit_id}/rules", response_model=OperationalUnitOut)
async def add_operational_unit_rules(
    unit_id: str,
    payload: OperationalUnitRuleBatchCreate,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    res = await db.execute(
        select(OperationalUnit)
        .options(selectinload(OperationalUnit.rules))
        .where(OperationalUnit.id == unit_id)
    )
    unit = res.scalar_one_or_none()
    if not unit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unidade operacional não encontrada")

    existing_by_key = {(r.fl_pattern.upper(), r.match_type.lower()): r for r in (unit.rules or [])}
    for r in payload.rules:
        key = (r.fl_pattern, r.match_type)
        if key in existing_by_key:
            existing_rule = existing_by_key[key]
            existing_rule.priority = r.priority
            if r.notes is not None:
                existing_rule.notes = r.notes
        else:
            new_rule = OperationalUnitRule(
                operational_unit_id=unit.id,
                fl_pattern=r.fl_pattern,
                match_type=r.match_type,
                priority=r.priority,
                notes=r.notes,
            )
            unit.rules.append(new_rule)
            existing_by_key[key] = new_rule

    await db.flush()
    await sync_occurrences_operational_units(db, commit=False)
    await db.commit()
    return await _load_unit_out(db, unit.id)
