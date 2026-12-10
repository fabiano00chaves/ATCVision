from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Occurrence, OperationalUnit, OperationalUnitRule


def normalize_fl_code(value: Optional[str]) -> str:
    s = (value or "").strip().upper()
    if not s:
        return ""
    s = " ".join(s.split()).replace("/", "-")
    while "--" in s:
        s = s.replace("--", "-")
    return s.rstrip("-.,;:")


def escape_like(value: str) -> str:
    """Escapes SQL LIKE wildcards (\\, %, _) so literal underscores/percents match literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def build_fl_prefix_sql_condition(
    column: Any,
    raw_pattern: str,
    match_type: str = "prefix",
    *,
    arvore_column: Any = None,
    allow_non_bt_substring: bool = False,
) -> Any:
    """Builds a segment-safe SQL condition matching an FL node and all descendants below it."""
    norm = normalize_fl_code(raw_pattern)
    if not norm:
        return None
    norm_col = func.replace(func.upper(func.trim(column)), "/", "-")
    mtype = (match_type or "prefix").strip().lower()
    if mtype == "exact":
        return norm_col == norm

    escaped = escape_like(norm)
    clauses = [
        norm_col == norm,
        norm_col.like(f"{escaped}-%", escape="\\"),
    ]
    if arvore_column is not None:
        clauses.append(func.upper(func.trim(arvore_column)) == norm)
    if allow_non_bt_substring and not norm.startswith("BT-"):
        clauses.append(norm_col.like(f"%{escaped}%", escape="\\"))
    return or_(*clauses)


def normalize_unit_code(value: str) -> str:
    return (value or "").strip().upper()


def _clamp_str(value: Optional[str], max_len: int) -> Optional[str]:
    if value is None:
        return None
    s = str(value)
    return s[:max_len] if len(s) > max_len else s


def rule_matches_fl(fl_code: Optional[str], fl_pattern: str, match_type: str = "prefix") -> bool:
    """Segment-boundary functional location matcher.
    - exact:  code == pattern
    - prefix: code == pattern or code.startswith(pattern + "-")
    """
    code = normalize_fl_code(fl_code)
    pattern = normalize_fl_code(fl_pattern)
    if not code or not pattern:
        return False
    mtype = (match_type or "prefix").strip().lower()
    if mtype == "exact":
        return code == pattern
    return code == pattern or code.startswith(f"{pattern}-")


def patterns_overlap(
    pattern_a: str,
    match_type_a: str,
    pattern_b: str,
    match_type_b: str,
) -> bool:
    """Checks whether two rules can theoretically match at least one shared functional location."""
    a = normalize_fl_code(pattern_a)
    b = normalize_fl_code(pattern_b)
    if not a or not b:
        return False
    ta = "exact" if (match_type_a or "prefix").strip().lower() == "exact" else "prefix"
    tb = "exact" if (match_type_b or "prefix").strip().lower() == "exact" else "prefix"

    if a == b:
        return True
    if ta == "prefix" and rule_matches_fl(b, a, "prefix"):
        return True
    if tb == "prefix" and rule_matches_fl(a, b, "prefix"):
        return True
    return False


def rule_precedence_key(unit: OperationalUnit, rule: OperationalUnitRule) -> tuple:
    """Precedence: exact > prefix, longer pattern, higher rule priority, lower unit sort_order, code ASC."""
    mtype = (rule.match_type or "prefix").strip().lower()
    pat = normalize_fl_code(rule.fl_pattern)
    return (
        0 if mtype == "exact" else 1,
        -len(pat),
        -(int(rule.priority or 0)),
        int(unit.sort_order or 0),
        (unit.code or "").upper(),
    )


async def load_active_unit_rules(
    db: AsyncSession,
) -> List[Tuple[OperationalUnit, OperationalUnitRule]]:
    """Loads all rules from active OperationalUnits ordered from highest to lowest precedence."""
    res = await db.execute(
        select(OperationalUnit, OperationalUnitRule)
        .join(OperationalUnitRule, OperationalUnitRule.operational_unit_id == OperationalUnit.id)
        .where(OperationalUnit.is_active.is_(True))
        .execution_options(populate_existing=True)
    )
    pairs: List[Tuple[OperationalUnit, OperationalUnitRule]] = list(res.all())
    pairs.sort(key=lambda pair: rule_precedence_key(pair[0], pair[1]))
    return pairs


def resolve_fl_to_unit(
    fl_code: Optional[str],
    unit_rules: Sequence[Tuple[OperationalUnit, OperationalUnitRule]],
) -> Optional[OperationalUnit]:
    """Resolves a functional location string to the highest-precedence active OperationalUnit."""
    code = normalize_fl_code(fl_code)
    if not code:
        return None
    for unit, rule in unit_rules:
        if rule_matches_fl(code, rule.fl_pattern, rule.match_type):
            return unit
    return None


async def load_unit_maps(
    db: AsyncSession,
) -> Tuple[Dict[str, int], Dict[str, str], Dict[str, Dict[str, Any]]]:
    """Returns (order_map, label_map, meta_map) keyed by upper-cased active unit code."""
    res = await db.execute(
        select(OperationalUnit)
        .where(OperationalUnit.is_active.is_(True))
        .order_by(OperationalUnit.sort_order.asc(), OperationalUnit.code.asc())
    )
    order_map: Dict[str, int] = {}
    label_map: Dict[str, str] = {}
    meta_map: Dict[str, Dict[str, Any]] = {}
    for idx, unit in enumerate(res.scalars().all()):
        code_u = unit.code.upper()
        order_map[code_u] = int(unit.sort_order if unit.sort_order is not None else idx)
        label_map[code_u] = f"{unit.code} — {unit.name}" if unit.name and unit.name != unit.code else unit.code
        meta_map[code_u] = {
            "id": unit.id,
            "code": unit.code,
            "name": unit.name,
            "color": unit.color,
            "sort_order": int(unit.sort_order or 0),
        }
    return order_map, label_map, meta_map


async def preview_rule_matches(
    db: AsyncSession,
    fl_pattern: str,
    match_type: str = "prefix",
    exclude_unit_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Previews matching occurrences and overlapping rules in other units without modifying DB."""
    clean_pat = normalize_fl_code(fl_pattern)
    clean_mtype = "exact" if (match_type or "prefix").strip().lower() == "exact" else "prefix"

    pf_res = await db.execute(
        select(Occurrence.posicao_funcional, func.count(Occurrence.id))
        .where(Occurrence.posicao_funcional.isnot(None))
        .where(Occurrence.posicao_funcional != "")
        .group_by(Occurrence.posicao_funcional)
    )
    matched_positions: List[Tuple[str, int]] = []
    for pf, cnt in pf_res.all():
        if pf and rule_matches_fl(pf, clean_pat, clean_mtype):
            matched_positions.append((pf, int(cnt or 0)))

    matched_occurrences = sum(cnt for _, cnt in matched_positions)
    sample_positions = sorted(pf for pf, _ in matched_positions)[:15]

    unit_rules = await load_active_unit_rules(db)
    conflicts: List[Dict[str, Any]] = []
    for unit, rule in unit_rules:
        if exclude_unit_id and unit.id == exclude_unit_id:
            continue
        overlap_count = sum(
            cnt for pf, cnt in matched_positions if rule_matches_fl(pf, rule.fl_pattern, rule.match_type)
        )
        structural = patterns_overlap(clean_pat, clean_mtype, rule.fl_pattern, rule.match_type)
        if overlap_count > 0 or structural:
            other_mtype = "exact" if (rule.match_type or "prefix").strip().lower() == "exact" else "prefix"
            other_pat = normalize_fl_code(rule.fl_pattern)
            if clean_mtype == "exact" and other_mtype != "exact":
                note = f"Nova regra (exata) tem precedência sobre {unit.code} ({other_pat})."
            elif other_mtype == "exact" and clean_mtype != "exact":
                note = f"Regra de {unit.code} (exata) mantém precedência."
            elif len(clean_pat) > len(other_pat):
                note = f"Nova regra ({len(clean_pat)} chars) é mais específica e prevalecerá sobre {unit.code}."
            elif len(other_pat) > len(clean_pat):
                note = f"Regra de {unit.code} ({other_pat}) é mais específica e prevalecerá nos itens filhos."
            else:
                note = f"Sobreposição direta com regra {other_pat} de {unit.code} (desempate por prioridade/ordem)."
            conflicts.append(
                {
                    "unit_id": unit.id,
                    "unit_code": unit.code,
                    "unit_name": unit.name,
                    "rule_id": rule.id,
                    "fl_pattern": rule.fl_pattern,
                    "match_type": rule.match_type,
                    "overlap_count": overlap_count,
                    "resolution_note": note,
                }
            )

    return {
        "fl_pattern": clean_pat,
        "match_type": clean_mtype,
        "matched_occurrences": matched_occurrences,
        "sample_positions": sample_positions,
        "conflicts": conflicts,
    }


async def sync_occurrences_operational_units(
    db: AsyncSession,
    commit: bool = True,
) -> Dict[str, Any]:
    """Re-evaluates operational_unit_id and area_operacional across all stored occurrences."""
    unit_rules = await load_active_unit_rules(db)
    res = await db.execute(select(Occurrence))
    occurrences = res.scalars().all()

    total_scanned = len(occurrences)
    assigned_count = 0
    updated_count = 0
    unassigned_count = 0

    for occ in occurrences:
        unit = resolve_fl_to_unit(occ.posicao_funcional, unit_rules)
        target_id = _clamp_str(unit.id, 36) if unit else None
        target_code = _clamp_str(unit.code, 64) if unit else None

        if target_id is not None:
            assigned_count += 1
        else:
            unassigned_count += 1

        if occ.operational_unit_id != target_id or occ.area_operacional != target_code:
            occ.operational_unit_id = target_id
            occ.area_operacional = target_code
            updated_count += 1
        if (occ.teve_pane or (occ.duracao_pane_min or 0.0) > 0.0) and not occ.flag_relevante:
            occ.teve_pane = True
            occ.flag_relevante = True
            updated_count += 1

    await db.flush()
    if commit:
        await db.commit()

    return {
        "ok": True,
        "total_scanned": total_scanned,
        "assigned_count": assigned_count,
        "updated_count": updated_count,
        "unassigned_count": unassigned_count,
        "message": (
            f"Sincronização concluída: {assigned_count} de {total_scanned} ocorrência(s) "
            f"vinculadas a áreas operacionais ({updated_count} atualizada(s))."
        ),
    }


async def get_occurrence_counts_by_unit(db: AsyncSession) -> Dict[str, int]:
    res = await db.execute(
        select(Occurrence.operational_unit_id, func.count(Occurrence.id))
        .where(Occurrence.operational_unit_id.isnot(None))
        .group_by(Occurrence.operational_unit_id)
    )
    return {row[0]: int(row[1] or 0) for row in res.all() if row[0]}
