from __future__ import annotations

import base64
import csv
import html
import io
import json
import math
import re
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (
    HRFlowable,
    Image as RLImage,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.db.models import Occurrence
from app.services.occurrence_service import compute_date_divergence, plant_now_naive
from app.services.pdf_extractor import TIPO_LABELS, arvore_from_fl, strip_sap_header_status_pollution

FIELD_DEFINITIONS = [
    {"key": "nota_ordem", "label": "Nota / Ordem", "default": True},
    {"key": "numero_nota", "label": "Número da Nota", "default": False},
    {"key": "numero_ordem", "label": "Número da Ordem", "default": False},
    {"key": "posicao_funcional", "label": "Posição Funcional + Descrição Curta", "default": True},
    {"key": "arvore_completa", "label": "Árvore Completa da Posição Funcional", "default": False},
    {"key": "arvore_planta", "label": "Área / Planta (Árvore)", "default": False},
    {"key": "area_operacional", "label": "Área Operacional", "default": True},
    {"key": "titulo_resumo", "label": "Título e Resumo da Intervenção", "default": True},
    {"key": "descricao_notificacao", "label": "Descrição da Notificação", "default": True},
    {"key": "texto_confirmacao", "label": "Textos das Confirmações", "default": True},
    {"key": "pane", "label": "Status de Pane / Duração", "default": True},
    {"key": "jump", "label": "Alerta de By-pass / Jump", "default": True},
    {"key": "comentarios_atc", "label": "Comentários e Parecer Técnico do ATC", "default": True},
    {"key": "executantes_hh", "label": "Lista de Executantes / HH", "default": False},
    {"key": "defeito_causa", "label": "Defeito e Causa", "default": False},
    {"key": "status_atc", "label": "Status ATC", "default": False},
    {"key": "flags_atc", "label": "Sinalizações ATC", "default": False},
    {"key": "turno_abertura", "label": "Turno e Data/Hora Abertura", "default": False},
    {"key": "datas_cronologia", "label": "Abertura e Confirmação", "default": False},
    {"key": "tipo", "label": "Tipo de Ocorrência", "default": False},
    {"key": "especialidade", "label": "Especialidade", "default": False},
    {"key": "equipamento", "label": "Equipamento", "default": False},
    {"key": "status_ordem", "label": "Status SAP da Ordem", "default": False},
    {"key": "prioridade_sap", "label": "Prioridade SAP", "default": False},
    {"key": "duracao_avaria_min", "label": "Duração da Avaria (min)", "default": False},
    {"key": "reportado_por", "label": "Reportado por", "default": False},
    {"key": "grupo_planejamento", "label": "Grupo de Planejamento", "default": False},
    {"key": "descricoes_longas", "label": "Descrições Longas / Confirmação", "default": False},
]

STATUS_ATC_LABELS: Dict[str, str] = {
    "NOVO": "Novo",
    "EM_ANALISE": "Em Análise",
    "AGUARDANDO_PARADA": "Aguardando Parada",
    "ENCAMINHADO_INSPECAO": "Encaminhado p/ Inspeção",
    "JUMP_ATIVO": "Jump Ativo",
    "CONCLUIDO": "Concluído",
}

SPECIALTY_LABELS: Dict[str, str] = {
    "ELETRICA": "ELÉTRICA",
    "MECANICA": "MECÂNICA",
    "INSTRUMENTACAO": "INSTRUMENTAÇÃO",
    "AUTOMACAO": "AUTOMAÇÃO",
    "UTILIDADES": "UTILIDADES",
    "CIVIL": "CIVIL",
    "LUBRIFICACAO": "LUBRIFICAÇÃO",
    "CALDEIRARIA": "CALDEIRARIA",
    "OUTRA": "OUTRA",
}

_WINANSI_CHAR_MAP: Dict[str, str] = {
    "\u2192": "->",
    "\u2190": "<-",
    "\u2194": "<->",
    "\u2265": ">=",
    "\u2264": "<=",
    "\u2260": "!=",
    "\u2248": "~",
    "\u2500": "-",
    "\u2501": "-",
    "\u2502": "|",
    "\u25aa": "-",
    "\u25b8": ">",
    "\u25ba": ">",
    "\u25cf": "-",
    "\u25cb": "-",
    "\u25e6": "-",
    "\u2714": "[OK]",
    "\u2705": "[OK]",
    "\u274c": "X",
    "\u2716": "X",
}
_INVISIBLE_UNICODE_RE = re.compile(r"[\ufe0e\ufe0f\u200b-\u200f\u2060\ufeff]")

_NARRATIVE_FIELD_KEYS = {
    "descricao_notificacao",
    "texto_confirmacao",
    "descricoes_longas",
    "comentarios_atc",
    "arvore_completa",
}

_PDF_COL_WEIGHTS: Dict[str, float] = {
    "nota_ordem": 1.25,
    "numero_nota": 1.0,
    "numero_ordem": 1.0,
    "posicao_funcional": 1.85,
    "arvore_completa": 2.0,
    "arvore_planta": 0.9,
    "area_operacional": 1.05,
    "titulo_resumo": 2.1,
    "descricao_notificacao": 2.6,
    "texto_confirmacao": 2.5,
    "pane": 1.05,
    "jump": 1.65,
    "comentarios_atc": 2.15,
    "executantes_hh": 1.5,
    "defeito_causa": 1.65,
    "status_atc": 1.1,
    "flags_atc": 1.05,
    "turno_abertura": 1.2,
    "datas_cronologia": 1.3,
    "tipo": 1.1,
    "especialidade": 0.95,
    "equipamento": 1.45,
    "status_ordem": 1.0,
    "prioridade_sap": 0.9,
    "duracao_avaria_min": 0.95,
    "reportado_por": 1.25,
    "grupo_planejamento": 0.95,
    "descricoes_longas": 2.6,
}

_XLSX_WIDTH_BOUNDS: Dict[str, tuple[int, int]] = {
    "nota_ordem": (18, 26),
    "numero_nota": (16, 20),
    "numero_ordem": (16, 20),
    "posicao_funcional": (24, 38),
    "arvore_completa": (32, 55),
    "arvore_planta": (14, 22),
    "area_operacional": (16, 28),
    "titulo_resumo": (28, 48),
    "descricao_notificacao": (42, 65),
    "texto_confirmacao": (42, 65),
    "descricoes_longas": (42, 65),
    "comentarios_atc": (32, 55),
    "pane": (14, 22),
    "jump": (20, 42),
    "executantes_hh": (22, 40),
    "defeito_causa": (22, 42),
}

_ILLEGAL_CHARACTERS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_TURNO_DUP_RE = re.compile(r"^(?:Turno\s+)+", re.I)


def _clean_turno_label(raw: Optional[str]) -> str:
    if not raw:
        return ""
    return _TURNO_DUP_RE.sub("Turno ", raw.strip())


def _format_specialty(raw: Optional[str]) -> str:
    clean = (raw or "").strip().upper()
    if not clean:
        return "OUTRA"
    return SPECIALTY_LABELS.get(clean, clean)


def _pf_description(occ: Occurrence, fl_desc_map: Optional[Dict[str, str]] = None) -> str:
    """Resolves functional location description from occurrence fields or FunctionalLocation fallback."""
    desc = (
        getattr(occ, "descricao_curta_objeto", None)
        or getattr(occ, "descricao_posicao_funcional", None)
        or ""
    ).strip()
    if not desc and fl_desc_map and getattr(occ, "posicao_funcional", None):
        desc = (fl_desc_map.get(occ.posicao_funcional.strip().upper()) or "").strip()
    if desc:
        desc = desc.splitlines()[0].strip()
        desc = strip_sap_header_status_pollution(desc) or ""
    return desc


def _date_divergence_note(occ: Any, threshold_days: int = 30) -> Tuple[Optional[int], Optional[str]]:
    return compute_date_divergence(occ, threshold_days=threshold_days)


_BRAND_LOGO_RE = re.compile(r"^data:(image/(?:png|jpeg|jpg));base64,([A-Za-z0-9+/=\s]+)$", re.I)


def _resolve_brand_config(brand_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    cfg = dict(brand_config or {})
    return {
        "system_name": str(cfg.get("system_name") or "ATC Vision").strip() or "ATC Vision",
        "company_name": str(cfg.get("company_name") or "Confiabilidade & Auditoria SAP PM").strip()
        or "Confiabilidade & Auditoria SAP PM",
        "department": str(cfg.get("department") or "").strip(),
        "author_name": str(cfg.get("author_name") or "").strip(),
        "logo_data_url": cfg.get("logo_data_url"),
    }


def _decode_brand_logo(logo_data_url: Optional[str]) -> Optional[Tuple[str, bytes]]:
    if not logo_data_url or not isinstance(logo_data_url, str):
        return None
    m = _BRAND_LOGO_RE.match(logo_data_url.strip())
    if not m:
        return None
    mime = m.group(1).lower()
    if mime == "image/jpg":
        mime = "image/jpeg"
    b64_data = re.sub(r"\s+", "", m.group(2))
    try:
        raw = base64.b64decode(b64_data, validate=True)
    except Exception:
        return None
    if not raw or len(raw) > 600_000:
        return None
    return mime, raw


def _winansi_safe(text: str) -> str:
    """Normalizes/strips characters outside WinAnsi/cp1252 so ReportLab Type1 Helvetica never renders '?'."""
    if not text:
        return text
    cleaned = _INVISIBLE_UNICODE_RE.sub("", text)
    out: List[str] = []
    for ch in cleaned:
        mapped = _WINANSI_CHAR_MAP.get(ch)
        if mapped is not None:
            out.append(mapped)
            continue
        try:
            ch.encode("cp1252")
            out.append(ch)
            continue
        except UnicodeEncodeError:
            pass
        if ord(ch) > 0xFFFF or unicodedata.category(ch) in ("So", "Sk", "Sm", "Cf"):
            continue
        nfkd = unicodedata.normalize("NFKD", ch)
        ascii_fb = "".join(
            c for c in nfkd if not unicodedata.combining(c) and ord(c) < 128
        )
        if ascii_fb:
            out.append(ascii_fb)
    joined = "".join(out)
    if "\n" in joined:
        return "\n".join(re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in joined.splitlines())
    return re.sub(r"[ \t]{2,}", " ", joined).strip()


def _effective_pane_minutes(occ: Occurrence) -> float:
    if not occ.teve_pane:
        return 0.0
    if occ.duracao_pane_min and occ.duracao_pane_min > 0:
        return float(occ.duracao_pane_min)
    return float(occ.duracao_avaria_min or 0.0)


def compute_report_kpis(occurrences: List[Occurrence]) -> Dict[str, Any]:
    """Computes summary KPIs consistent with the dashboard KPI endpoint."""
    total = len(occurrences)
    pane_count = 0
    pane_total_min = 0.0
    pane_durations: List[float] = []
    jump_count = 0
    jump_pendentes = 0
    relevant_count = 0
    analyze_count = 0
    meeting_count = 0
    hh_total_min = 0

    for o in occurrences:
        if o.teve_pane:
            pane_count += 1
            dur = _effective_pane_minutes(o)
            pane_total_min += dur
            if dur > 0:
                pane_durations.append(dur)
        if o.tem_jump_force:
            jump_count += 1
            if (o.jump_status or "PENDENTE") != "RETIRADO":
                jump_pendentes += 1
        if o.flag_relevante:
            relevant_count += 1
        if o.flag_analisar:
            analyze_count += 1
        if getattr(o, "flag_destaque_reuniao", False):
            meeting_count += 1
        hh_total_min += int(o.hh_total_minutos or 0)

    mttr_min = round(sum(pane_durations) / len(pane_durations), 1) if pane_durations else None
    return {
        "total": total,
        "pane_count": pane_count,
        "pane_total_min": round(pane_total_min, 1),
        "mttr_min": mttr_min,
        "jump_count": jump_count,
        "jump_pendentes": jump_pendentes,
        "relevant_count": relevant_count,
        "analyze_count": analyze_count,
        "meeting_count": meeting_count,
        "hh_total_min": hh_total_min,
    }


def sanitize_spreadsheet_formula(val: str) -> str:
    """Neutralizes formula injection (CWE-1236) in CSV/Excel cells without mangling '-' placeholders."""
    if not val:
        return val
    clean = val.strip()
    if clean and clean.strip("-") == "":
        return val
    if val[0] in ("\t", "\r") or (clean and clean[0] in ("=", "+", "-", "@")):
        return f"'{val}"
    return val


def sanitize_excel_cell(val: Any) -> Any:
    """Removes XML-incompatible control characters and formula injection prefixes."""
    if isinstance(val, str):
        cleaned = _ILLEGAL_CHARACTERS_RE.sub("", val)
        return sanitize_spreadsheet_formula(cleaned)
    return val


def _resolve_fields(selected_fields: Optional[List[str]]) -> List[Dict[str, Any]]:
    if not selected_fields:
        return [f for f in FIELD_DEFINITIONS if f["default"]]
    selected_set = set(selected_fields)
    fields = [f for f in FIELD_DEFINITIONS if f["key"] in selected_set]
    return fields if fields else [f for f in FIELD_DEFINITIONS if f["default"]]


_EPOCH_NAIVE = datetime(1970, 1, 1)
TREE_SORT_KEYS = frozenset({
    "arvore_abertura_asc",
    "arvore_asc",
    "data_asc_arvore",
    "data_desc_arvore",
})


def _natural_segments(value: Optional[str]) -> tuple:
    """Splits an identifier into natural sort tokens with numeric segments compared as integers."""
    text = (value or "").strip()
    if not text:
        return ()
    tokens = []
    for part in re.split(r"(\d+)", text):
        if not part:
            continue
        if part.isdigit():
            tokens.append((0, int(part), part.zfill(12)))
        else:
            upper = part.upper()
            tokens.append((1, upper, upper))
    return tuple(tokens)


def _natural_tree_key(occ: Occurrence) -> tuple:
    """Hierarchical registered-tree sort key: plant tree first, then natural PF segments."""
    pf = (occ.posicao_funcional or "").strip()
    arvore = (occ.arvore_planta or arvore_from_fl(pf) or "").strip()
    return (
        0 if arvore else 1,
        _natural_segments(arvore),
        0 if pf else 1,
        _natural_segments(pf),
    )


def _occ_dt_seconds(occ: Occurrence) -> Optional[float]:
    dt = occ.abertura_timestamp
    if dt is None and occ.data_abertura is not None:
        dt = datetime.combine(occ.data_abertura, occ.hora_abertura or datetime.min.time())
    if dt is None:
        return None
    return (dt.replace(tzinfo=None) - _EPOCH_NAIVE).total_seconds()


def _occ_date_ordinal(occ: Occurrence) -> Optional[int]:
    if occ.data_abertura is not None:
        return occ.data_abertura.toordinal()
    if occ.abertura_timestamp is not None:
        return occ.abertura_timestamp.date().toordinal()
    return None


def _occ_time_seconds(occ: Occurrence) -> Optional[float]:
    t = occ.hora_abertura
    if t is None and occ.abertura_timestamp is not None:
        t = occ.abertura_timestamp.time()
    if t is None:
        return None
    return t.hour * 3600 + t.minute * 60 + t.second + t.microsecond / 1_000_000.0


def _ordem_asc_key(occ: Occurrence) -> tuple:
    ordem = (occ.numero_ordem or "").strip()
    return (0 if ordem else 1, _natural_segments(ordem), occ.id or 0)


def _occurrence_sort_key(occ: Occurrence, sort_key: str) -> tuple:
    if sort_key == "arvore_abertura_asc":
        sec = _occ_dt_seconds(occ)
        return (_natural_tree_key(occ), (0, sec) if sec is not None else (1, 0.0), _ordem_asc_key(occ))
    if sort_key == "arvore_asc":
        sec = _occ_dt_seconds(occ)
        return (_natural_tree_key(occ), (0, -sec) if sec is not None else (1, 0.0), _ordem_asc_key(occ))
    if sort_key == "data_asc_arvore":
        ord_day = _occ_date_ordinal(occ)
        sec_day = _occ_time_seconds(occ)
        return (
            (0, ord_day) if ord_day is not None else (1, 0),
            _natural_tree_key(occ),
            (0, sec_day) if sec_day is not None else (1, 0.0),
            _ordem_asc_key(occ),
        )
    if sort_key == "data_desc_arvore":
        ord_day = _occ_date_ordinal(occ)
        sec_day = _occ_time_seconds(occ)
        return (
            (0, -ord_day) if ord_day is not None else (1, 0),
            _natural_tree_key(occ),
            (0, sec_day) if sec_day is not None else (1, 0.0),
            _ordem_asc_key(occ),
        )
    return ()


def get_grouping_key(
    occ: Occurrence,
    grouping_field: Optional[str],
    area_label_map: Optional[Dict[str, str]] = None,
    fl_desc_map: Optional[Dict[str, str]] = None,
) -> str:
    """Extracts a human-readable grouping key from an occurrence."""
    if not grouping_field or grouping_field in ("nenhum", "none"):
        return ""
    if grouping_field == "area_operacional":
        raw = (
            getattr(occ, "area_operacional", None)
            or occ.arvore_planta
            or arvore_from_fl(occ.posicao_funcional)
            or ""
        ).strip()
        if not raw:
            return "Sem Área"
        if area_label_map:
            return area_label_map.get(raw.upper(), raw)
        return raw
    if grouping_field == "arvore_planta":
        return (
            occ.arvore_planta
            or arvore_from_fl(occ.posicao_funcional)
            or occ.posicao_funcional
            or "Sem Área"
        ).strip()
    if grouping_field == "posicao_funcional":
        pf = (occ.posicao_funcional or "").strip()
        if not pf:
            return "Sem Local"
        raw_desc = (
            getattr(occ, "posicao_funcional_desc", None)
            or _pf_description(occ, fl_desc_map=fl_desc_map)
            or ""
        ).strip()
        if raw_desc:
            raw_desc = raw_desc.splitlines()[0].strip()
        return f"{pf} — {raw_desc}" if raw_desc else pf
    if grouping_field in ("tipo", "tipo_ocorrencia"):
        raw_tipo = occ.tipo_ocorrencia or ""
        return TIPO_LABELS.get(raw_tipo, raw_tipo.replace("_", " ") or "Sem Tipo")
    if grouping_field == "especialidade":
        return _format_specialty(occ.especialidade)
    if grouping_field == "status_atc":
        raw_status = occ.status_atc or ""
        return STATUS_ATC_LABELS.get(raw_status, raw_status or "Sem Status")
    if grouping_field == "turno":
        return _clean_turno_label(occ.turno) or "Sem Turno"
    return str(getattr(occ, grouping_field, "") or "")


def _group_sort_key(
    occ: Occurrence,
    grouping_field: str,
    area_order_map: Optional[Dict[str, int]] = None,
    area_label_map: Optional[Dict[str, str]] = None,
    fl_desc_map: Optional[Dict[str, str]] = None,
) -> tuple:
    if grouping_field == "area_operacional":
        raw = (
            getattr(occ, "area_operacional", None)
            or occ.arvore_planta
            or arvore_from_fl(occ.posicao_funcional)
            or ""
        ).strip().upper()
        if not raw:
            return (2, 0, ())
        if area_order_map and raw in area_order_map:
            return (0, area_order_map[raw], _natural_segments(raw))
        return (1, 0, _natural_segments(raw))
    g_key = get_grouping_key(
        occ,
        grouping_field,
        area_label_map=area_label_map,
        fl_desc_map=fl_desc_map,
    )
    if grouping_field in ("arvore_planta", "posicao_funcional"):
        is_missing = 1 if g_key in ("Sem Área", "Sem Local", "") else 0
        return (is_missing, _natural_segments(g_key))
    return (0, g_key)


def _order_occurrences(
    occurrences: List[Occurrence],
    grouping_field: Optional[str],
    sort_key: Optional[str] = None,
    area_order_map: Optional[Dict[str, int]] = None,
    area_label_map: Optional[Dict[str, str]] = None,
    fl_desc_map: Optional[Dict[str, str]] = None,
) -> List[Occurrence]:
    """Applies tree/date sort order when requested and stably groups by grouping_key when active."""
    ordered = list(occurrences)
    if sort_key in TREE_SORT_KEYS:
        ordered.sort(key=lambda o: _occurrence_sort_key(o, sort_key))
    if grouping_field and grouping_field not in ("nenhum", "none"):
        ordered.sort(
            key=lambda o: _group_sort_key(
                o,
                grouping_field,
                area_order_map=area_order_map,
                area_label_map=area_label_map,
                fl_desc_map=fl_desc_map,
            )
        )
    return ordered


def _notification_description_text(occ: Occurrence) -> str:
    notif = (getattr(occ, "descricao_longa_notificacao", None) or "").strip()
    if notif:
        return notif
    ordem_desc = (getattr(occ, "descricao_longa_ordem", None) or "").strip()
    if ordem_desc:
        return f"[Ordem] {ordem_desc}"
    ops = getattr(occ, "operacoes", None) or []
    op_lines = []
    for op in ops:
        if isinstance(op, dict):
            num = (op.get("numero") or "").strip()
            desc = (op.get("descricao") or "").strip()
            if desc:
                op_lines.append(f"[Op. {num}] {desc}" if num else desc)
    return "\n".join(op_lines) if op_lines else "-"


def _confirmation_details_text(occ: Occurrence) -> str:
    parts: List[str] = []
    confs = getattr(occ, "confirmations", None) or []
    conf_lines: List[str] = []
    for c in confs:
        dt_parts = []
        if getattr(c, "data_execucao", None):
            dt_parts.append(c.data_execucao.strftime("%d/%m/%Y"))
        if getattr(c, "hora_execucao", None):
            dt_parts.append(c.hora_execucao.strftime("%H:%M"))
        when = " ".join(dt_parts)
        who = (getattr(c, "nome_executante", None) or getattr(c, "matricula", None) or "").strip()
        dur = getattr(c, "duracao_min", 0) or 0
        seg = " - ".join(p for p in [when, who] if p)
        if dur:
            seg = f"{seg} ({dur} min)" if seg else f"{dur} min"
        if seg:
            conf_lines.append(f"• {seg}")
    if conf_lines:
        parts.append("Executantes:\n" + "\n".join(conf_lines))

    txt = (getattr(occ, "texto_confirmacao", None) or "").strip()
    if txt:
        parts.append(txt)

    return "\n\n".join(parts) if parts else "-"


def format_cell_value(
    occ: Occurrence,
    field_key: str,
    include_comments: bool = True,
    fl_desc_map: Optional[Dict[str, str]] = None,
) -> str:
    if field_key == "nota_ordem":
        nota = occ.numero_nota or "-"
        ordem = occ.numero_ordem or "-"
        return f"Nota: {nota}\nOrdem: {ordem}"

    elif field_key == "numero_nota":
        return occ.numero_nota or "-"

    elif field_key == "numero_ordem":
        return occ.numero_ordem or "-"

    elif field_key == "posicao_funcional":
        pf = (occ.posicao_funcional or "").strip()
        if not pf:
            return "-"
        desc = _pf_description(occ, fl_desc_map=fl_desc_map)
        return f"{pf} — {desc}" if desc else pf

    elif field_key == "arvore_completa":
        pf = occ.posicao_funcional or ""
        arv = occ.arvore_planta or arvore_from_fl(pf) or ""
        desc = _pf_description(occ, fl_desc_map=fl_desc_map)
        if not pf and not arv:
            return "-"
        parts = [p.strip() for p in pf.split("-") if p.strip()] if pf else []
        hierarchy = " > ".join("-".join(parts[: i + 1]) for i in range(len(parts))) if parts else pf
        prefix = f"[{arv}] " if arv else ""
        line1 = f"{prefix}{hierarchy}".strip()
        return f"{line1}\n{desc}" if desc else line1

    elif field_key == "arvore_planta":
        return occ.arvore_planta or arvore_from_fl(occ.posicao_funcional) or "-"

    elif field_key == "area_operacional":
        return getattr(occ, "area_operacional", None) or occ.arvore_planta or arvore_from_fl(occ.posicao_funcional) or "-"

    elif field_key == "titulo_resumo":
        return occ.titulo or "-"

    elif field_key == "descricao_notificacao":
        return _notification_description_text(occ)

    elif field_key == "texto_confirmacao":
        return _confirmation_details_text(occ)

    elif field_key == "pane":
        if occ.teve_pane:
            dur = int(round(_effective_pane_minutes(occ)))
            esp = _format_specialty(occ.especialidade)
            return f"SIM — PANE (Perda de Produção) ({dur} min) [{esp}]"
        return "NÃO"

    elif field_key == "jump":
        if occ.tem_jump_force:
            status = occ.jump_status or "PENDENTE"
            detail = (occ.detalhe_jump_tarefas or "").strip()
            return f"SIM [{status}]\n{detail}" if detail else f"SIM [{status}]"
        return "NÃO"

    elif field_key == "comentarios_atc":
        if not include_comments or not occ.comments:
            return "-"
        return "\n".join(f"• {c.author_name}: {c.comment_text}" for c in occ.comments)

    elif field_key == "executantes_hh":
        hh = f"{int(occ.hh_total_minutos or 0)} min"
        raw_execs = [
            c.nome_executante.strip()
            for c in (occ.confirmations or [])
            if c.nome_executante and c.nome_executante.strip()
        ]
        unique_execs = list(dict.fromkeys(raw_execs))
        if unique_execs:
            return f"{hh}\n({', '.join(unique_execs)})"
        return hh

    elif field_key == "defeito_causa":
        d = occ.defeito or "-"
        c = occ.causa or "-"
        return f"Defeito: {d}\nCausa: {c}"

    elif field_key == "status_atc":
        st_label = STATUS_ATC_LABELS.get(occ.status_atc or "", occ.status_atc or "-")
        prio = f" [{occ.prioridade_atc}]" if occ.prioridade_atc else ""
        return f"{st_label}{prio}"

    elif field_key == "flags_atc":
        flags = []
        if getattr(occ, "flag_destaque_reuniao", False):
            flags.append("Reunião")
        if occ.flag_relevante:
            flags.append("Relevante")
        if occ.flag_analisar:
            flags.append("Analisar")
        return ", ".join(flags) if flags else "-"

    elif field_key == "turno_abertura":
        t = _clean_turno_label(occ.turno) or "-"
        dt = occ.abertura_timestamp.strftime("%d/%m/%Y %H:%M") if occ.abertura_timestamp else "-"
        return f"{t}\nAb: {dt}"

    elif field_key == "datas_cronologia":
        ab = occ.abertura_timestamp.strftime("%d/%m/%Y %H:%M") if occ.abertura_timestamp else "-"
        p_conf = getattr(occ, "primeira_confirmacao_em", None)
        u_conf = getattr(occ, "ultima_confirmacao_em", None)
        if p_conf and u_conf and p_conf != u_conf:
            base = f"Ab: {ab}\n1ª Cf: {p_conf.strftime('%d/%m/%Y %H:%M')}\nÚlt. Cf: {u_conf.strftime('%d/%m/%Y %H:%M')}"
        else:
            cf = u_conf.strftime("%d/%m/%Y %H:%M") if u_conf else "Sem conf."
            base = f"Ab: {ab}\nCf: {cf}"
        _, div_note = _date_divergence_note(occ)
        if div_note:
            return f"{base}\n{div_note}"
        return base

    elif field_key == "tipo":
        raw_tipo = occ.tipo_ocorrencia or ""
        return TIPO_LABELS.get(raw_tipo, raw_tipo.replace("_", " ") or "-")

    elif field_key == "especialidade":
        return _format_specialty(occ.especialidade)

    elif field_key == "equipamento":
        code = (occ.equipamento_codigo or "").strip()
        desc = (occ.equipamento_descricao or "").strip()
        if code and desc:
            return f"{code}\n{desc}"
        return code or desc or "-"

    elif field_key == "status_ordem":
        return occ.status_ordem or "-"

    elif field_key == "prioridade_sap":
        return occ.prioridade_sap or "-"

    elif field_key == "duracao_avaria_min":
        if occ.duracao_avaria_min is None:
            return "-"
        return f"{int(round(occ.duracao_avaria_min))} min"

    elif field_key == "reportado_por":
        nome = (occ.reportado_por_nome or "").strip()
        rid = (occ.reportado_por_id or "").strip()
        if nome and rid and nome != rid:
            return f"{nome} ({rid})"
        return nome or rid or "-"

    elif field_key == "grupo_planejamento":
        return occ.grupo_planejamento or "-"

    elif field_key == "descricoes_longas":
        blocks = []
        if occ.descricao_longa_notificacao:
            blocks.append(f"Notif.: {occ.descricao_longa_notificacao.strip()}")
        if occ.descricao_longa_ordem:
            blocks.append(f"Ordem: {occ.descricao_longa_ordem.strip()}")
        if occ.observacoes_objeto:
            blocks.append(f"Obs.: {occ.observacoes_objeto.strip()}")
        if occ.texto_confirmacao:
            blocks.append(f"Conf.: {occ.texto_confirmacao.strip()}")
        return "\n".join(blocks) if blocks else "-"

    return "-"


class _NumberedCanvas(rl_canvas.Canvas):
    """Canvas subclass that renders consistent page footers with 'Página X de Y'."""

    def __init__(self, *args, footer_left: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states: List[Dict[str, Any]] = []
        self._footer_left = footer_left

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_footer(num_pages)
            super().showPage()
        super().save()

    def _draw_footer(self, page_count: int):
        page_w = self._pagesize[0]
        self.saveState()
        self.setStrokeColor(colors.HexColor("#cbd5e1"))
        self.setLineWidth(0.5)
        self.line(24, 24, page_w - 24, 24)
        self.setFont("Helvetica", 7.5)
        self.setFillColor(colors.HexColor("#64748b"))
        self.drawString(24, 13, _winansi_safe(self._footer_left)[:120])
        self.drawRightString(page_w - 24, 13, f"Página {self._pageNumber} de {page_count}")
        self.restoreState()


def _compute_pdf_col_widths(fields: List[Dict[str, Any]], total_width: float) -> List[float]:
    weights = [_PDF_COL_WEIGHTS.get(f["key"], 1.1) for f in fields]
    weight_sum = sum(weights) or 1.0
    widths = [total_width * (w / weight_sum) for w in weights]
    min_w = 54.0
    if len(widths) * min_w < total_width:
        deficit = 0.0
        flexible_indices: List[int] = []
        for idx, w in enumerate(widths):
            if w < min_w:
                deficit += min_w - w
                widths[idx] = min_w
            else:
                flexible_indices.append(idx)
        if deficit > 0 and flexible_indices:
            flex_sum = sum(widths[i] for i in flexible_indices)
            if flex_sum > deficit:
                scale = (flex_sum - deficit) / flex_sum
                for i in flexible_indices:
                    widths[i] *= scale
    return widths


def _format_group_subtotal(group_items: List[Occurrence]) -> str:
    """Formats a compact KPI subtotal line for one report group."""
    gk = compute_report_kpis(group_items)
    total = gk["total"]
    occ_lbl = f"{total} ocorrência" if total == 1 else f"{total} ocorrências"
    if gk["pane_count"] > 0:
        pane_lbl = f"{gk['pane_count']} pane(s) ({int(round(gk['pane_total_min']))} min)"
    else:
        pane_lbl = "0 panes"
    hh_h = round(gk["hh_total_min"] / 60.0, 1)
    parts = [occ_lbl, pane_lbl, f"{hh_h}h HH"]
    if gk["jump_pendentes"] > 0:
        parts.append(f"{gk['jump_pendentes']} jump(s) pend.")
    return " | ".join(parts)


def _bucket_grouped_occurrences(
    ordered: List[Occurrence],
    grouping_field: Optional[str],
    area_label_map: Optional[Dict[str, str]] = None,
    fl_desc_map: Optional[Dict[str, str]] = None,
) -> List[tuple[str, List[Occurrence]]]:
    """Partitions already-ordered occurrences into consecutive (group_key, items) buckets."""
    has_grouping = bool(grouping_field and grouping_field not in ("nenhum", "none"))
    if not has_grouping:
        return [("", ordered)]
    buckets: List[tuple[str, List[Occurrence]]] = []
    current_key: Optional[str] = None
    current_items: List[Occurrence] = []
    for occ in ordered:
        g_key = get_grouping_key(
            occ,
            grouping_field,
            area_label_map=area_label_map,
            fl_desc_map=fl_desc_map,
        )
        if g_key != current_key:
            if current_items:
                buckets.append((current_key or "", current_items))
            current_key = g_key
            current_items = [occ]
        else:
            current_items.append(occ)
    if current_items:
        buckets.append((current_key or "", current_items))
    return buckets


def _build_pdf_card(
    idx: int,
    occ: Occurrence,
    fields: List[Dict[str, Any]],
    include_atc_comments: bool,
    available_width: float,
    styles: Dict[str, ParagraphStyle],
    grid_cols: int = 3,
    hide_empty_fields: bool = False,
    fl_desc_map: Optional[Dict[str, str]] = None,
) -> Table:
    """Renders an occurrence as a structured, readable dossier card without cramped columns."""
    ncols = 2 if grid_cols == 2 else 3

    # Header left: index, PF + description, Nota/Ordem
    pf = (occ.posicao_funcional or "").strip() or "Sem Posição Funcional"
    pf_desc = _pf_description(occ, fl_desc_map=fl_desc_map)
    arv = getattr(occ, "area_operacional", None) or occ.arvore_planta or arvore_from_fl(occ.posicao_funcional) or ""
    pf_code_with_desc = f"{pf} — {pf_desc}" if (occ.posicao_funcional and pf_desc) else pf
    pf_badge = f"[{arv}] {pf_code_with_desc}" if arv else pf_code_with_desc
    num_parts = []
    if occ.numero_nota:
        num_parts.append(f"Nota: {occ.numero_nota}")
    if occ.numero_ordem:
        num_parts.append(f"Ordem: {occ.numero_ordem}")
    nums_str = " | ".join(num_parts) if num_parts else "Sem Nota/Ordem"

    hdr_left = Paragraph(
        f"<b>#{idx} &nbsp; {html.escape(_winansi_safe(pf_badge))}</b>"
        f"&nbsp;&nbsp;<font color='#475569'>({html.escape(_winansi_safe(nums_str))})</font>",
        styles["card_hdr"],
    )

    # Header right: status badges + ALWAYS show specialty
    esp_label = _format_specialty(occ.especialidade)
    badges: List[str] = []
    if occ.teve_pane:
        badges.append(
            f"<font color='#dc2626'><b>PANE (Perda de Produção) &middot; {int(round(_effective_pane_minutes(occ)))} min</b></font>"
        )
    if occ.tem_jump_force:
        jst = occ.jump_status or "PENDENTE"
        badges.append(f"<font color='#b45309'><b>JUMP [{html.escape(_winansi_safe(jst))}]</b></font>")
    if getattr(occ, "flag_destaque_reuniao", False):
        badges.append("<font color='#0369a1'><b>REUNIÃO</b></font>")
    if occ.flag_relevante:
        badges.append("<font color='#047857'><b>RELEVANTE</b></font>")
    if getattr(occ, "flag_analisar", False):
        badges.append("<font color='#6d28d9'><b>ANALISAR</b></font>")
    badges.append(f"<font color='#1e293b'><b>[{html.escape(_winansi_safe(esp_label))}]</b></font>")

    hdr_right = Paragraph(" &nbsp;&nbsp;&nbsp; ".join(badges), styles["card_hdr_right"])

    col_w = available_width / float(ncols)
    if ncols == 2:
        rows: List[List[Any]] = [[hdr_left, hdr_right]]
        t_styles: List[tuple] = []
    else:
        rows = [[hdr_left, "", hdr_right]]
        t_styles = [("SPAN", (0, 0), (1, 0))]

    last_col = ncols - 1
    t_styles.extend([
        ("BACKGROUND", (0, 0), (last_col, 0), colors.HexColor("#f1f5f9")),
        ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#cbd5e1")),
        ("LINEBELOW", (0, 0), (last_col, 0), 0.6, colors.HexColor("#cbd5e1")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ])

    # Row 1: Title
    title_str = html.escape(_winansi_safe(occ.titulo or "(sem título)"))
    title_html = f"<b>{title_str}</b>"
    rows.append([Paragraph(title_html, styles["card_title"])] + [""] * last_col)
    t_styles.append(("SPAN", (0, 1), (last_col, 1)))
    t_styles.append(("LINEBELOW", (0, 1), (last_col, 1), 0.4, colors.HexColor("#e2e8f0")))

    _, div_note = _date_divergence_note(occ)
    if div_note:
        obs_row_idx = len(rows)
        rows.append(
            [
                Paragraph(
                    f"<font color='#0369a1'><b>Obs. Data (Informativo):</b></font> "
                    f"<font color='#334155'>{html.escape(_winansi_safe(div_note.replace('Obs. Data: ', '')))}</font>",
                    styles["cell"],
                )
            ]
            + [""] * last_col
        )
        t_styles.append(("SPAN", (0, obs_row_idx), (last_col, obs_row_idx)))
        t_styles.append(("BACKGROUND", (0, obs_row_idx), (last_col, obs_row_idx), colors.HexColor("#f0f9ff")))
        t_styles.append(("LINEBELOW", (0, obs_row_idx), (last_col, obs_row_idx), 0.35, colors.HexColor("#bae6fd")))

    header_covered = {"nota_ordem", "numero_nota", "numero_ordem", "titulo_resumo", "posicao_funcional"}
    meta_cells: List[Paragraph] = []
    narrative_fields: List[Dict[str, Any]] = []

    for f in fields:
        fk = f["key"]
        if fk in header_covered:
            continue
        val = format_cell_value(
            occ, fk, include_comments=include_atc_comments, fl_desc_map=fl_desc_map
        )
        is_empty_val = (val or "").strip() in ("-", "")
        if fk in _NARRATIVE_FIELD_KEYS or (fk == "jump" and occ.tem_jump_force and (occ.detalhe_jump_tarefas or "").strip()):
            if hide_empty_fields and is_empty_val:
                continue
            narrative_fields.append(f)
            continue
        if hide_empty_fields and is_empty_val:
            continue
        esc_val = html.escape(_winansi_safe(val)).replace("\n", " | ")
        if fk == "pane" and occ.teve_pane:
            esc_val = f"<font color='#dc2626'><b>{esc_val}</b></font>"
        elif fk == "jump" and occ.tem_jump_force:
            esc_val = f"<font color='#b45309'><b>{esc_val}</b></font>"
        meta_cells.append(
            Paragraph(f"<b>{html.escape(_winansi_safe(f['label']))}:</b> {esc_val}", styles["cell"])
        )

    for start_i in range(0, len(meta_cells), ncols):
        chunk = list(meta_cells[start_i : start_i + ncols])
        filled_count = len(chunk)
        while len(chunk) < ncols:
            chunk.append(Paragraph("", styles["cell"]))
        r_idx = len(rows)
        rows.append(chunk)
        t_styles.append(("BACKGROUND", (0, r_idx), (last_col, r_idx), colors.HexColor("#f8fafc")))
        t_styles.append(("INNERGRID", (0, r_idx), (last_col, r_idx), 0.35, colors.HexColor("#e2e8f0")))
        t_styles.append(("LINEBELOW", (0, r_idx), (last_col, r_idx), 0.35, colors.HexColor("#e2e8f0")))
        if filled_count < ncols and filled_count >= 1:
            t_styles.append(("SPAN", (filled_count - 1, r_idx), (last_col, r_idx)))

    for f in narrative_fields:
        fk = f["key"]
        val = format_cell_value(
            occ, fk, include_comments=include_atc_comments, fl_desc_map=fl_desc_map
        )
        if val == "-" and fk in ("comentarios_atc", "descricoes_longas") and not include_atc_comments:
            continue
        if hide_empty_fields and (val or "").strip() in ("-", ""):
            continue
        r_idx = len(rows)
        esc_val = html.escape(_winansi_safe(val)).replace("\n", "<br/>")
        lbl = html.escape(_winansi_safe(f["label"]))
        rows.append([Paragraph(f"<b>{lbl}:</b><br/>{esc_val}", styles["cell"])] + [""] * last_col)
        t_styles.append(("SPAN", (0, r_idx), (last_col, r_idx)))
        if fk == "jump" and occ.tem_jump_force:
            t_styles.append(("BACKGROUND", (0, r_idx), (last_col, r_idx), colors.HexColor("#fffbeb")))
        elif fk == "comentarios_atc" and val != "-":
            t_styles.append(("BACKGROUND", (0, r_idx), (last_col, r_idx), colors.HexColor("#f8fafc")))
        t_styles.append(("LINEBELOW", (0, r_idx), (last_col, r_idx), 0.35, colors.HexColor("#e2e8f0")))

    card = Table(
        rows,
        colWidths=[col_w] * ncols,
        splitByRow=1,
        splitInRow=1,
    )
    card.setStyle(TableStyle(t_styles))
    return card


def generate_pdf_report(
    occurrences: List[Occurrence],
    selected_fields: List[str],
    header_title: str = "ATC Vision — Relatório de Confiabilidade",
    include_atc_comments: bool = True,
    grouping_field: str = "arvore_planta",
    tz_name: Optional[str] = None,
    sort_key: Optional[str] = None,
    area_order_map: Optional[Dict[str, int]] = None,
    area_label_map: Optional[Dict[str, str]] = None,
    orientation: str = "landscape",
    page_break_per_group: bool = False,
    layout_mode: str = "auto",
    show_kpis: bool = True,
    hide_empty_fields: bool = False,
    subtitle: Optional[str] = None,
    fl_desc_map: Optional[Dict[str, str]] = None,
    brand_config: Optional[Dict[str, Any]] = None,
) -> bytes:
    buffer = io.BytesIO()
    is_portrait = (orientation or "landscape").strip().lower() == "portrait"
    pagesize = A4 if is_portrait else landscape(A4)
    doc = SimpleDocTemplate(
        buffer,
        pagesize=pagesize,
        leftMargin=24,
        rightMargin=24,
        topMargin=22,
        bottomMargin=36,
    )

    base_styles = getSampleStyleSheet()
    eyebrow_style = ParagraphStyle(
        "ReportEyebrow",
        parent=base_styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.0,
        leading=10.5,
        textColor=colors.HexColor("#0369a1"),
    )
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=base_styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=14.5,
        leading=18,
        textColor=colors.HexColor("#0f172a"),
        spaceBefore=1,
        spaceAfter=1,
    )
    meta_style = ParagraphStyle(
        "ReportMeta",
        parent=base_styles["Normal"],
        fontName="Helvetica",
        fontSize=8.2,
        leading=11,
        textColor=colors.HexColor("#475569"),
    )
    subtitle_style = ParagraphStyle(
        "ReportSubtitle",
        parent=base_styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9.0,
        leading=12,
        textColor=colors.HexColor("#334155"),
    )
    kpi_style = ParagraphStyle(
        "ReportKpi",
        parent=base_styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#0f172a"),
    )
    card_styles = {
        "cell": ParagraphStyle(
            "ReportCell",
            parent=base_styles["Normal"],
            fontName="Helvetica",
            fontSize=8.0,
            leading=10.5,
            textColor=colors.HexColor("#1e293b"),
        ),
        "cell_bold": ParagraphStyle(
            "ReportCellBold",
            parent=base_styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.0,
            leading=10.5,
            textColor=colors.HexColor("#0f172a"),
        ),
        "card_hdr": ParagraphStyle(
            "CardHdr",
            parent=base_styles["Normal"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=11,
            textColor=colors.HexColor("#0f172a"),
            alignment=TA_LEFT,
        ),
        "card_hdr_right": ParagraphStyle(
            "CardHdrRight",
            parent=base_styles["Normal"],
            fontName="Helvetica",
            fontSize=8.0,
            leading=11,
            textColor=colors.HexColor("#334155"),
            alignment=TA_RIGHT,
        ),
        "card_title": ParagraphStyle(
            "CardTitle",
            parent=base_styles["Normal"],
            fontName="Helvetica",
            fontSize=9.0,
            leading=12,
            textColor=colors.HexColor("#0f172a"),
        ),
        "group": ParagraphStyle(
            "ReportGroup",
            parent=base_styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9.0,
            leading=12,
            textColor=colors.HexColor("#ffffff"),
        ),
        "group_kpi": ParagraphStyle(
            "ReportGroupKpi",
            parent=base_styles["Normal"],
            fontName="Helvetica",
            fontSize=8.0,
            leading=11,
            textColor=colors.HexColor("#cbd5e1"),
            alignment=TA_RIGHT,
        ),
    }

    story: List[Any] = []
    brand = _resolve_brand_config(brand_config)
    now_str = plant_now_naive(tz_name).strftime("%d/%m/%Y %H:%M")
    kpis = compute_report_kpis(list(occurrences))
    mttr_str = f"{kpis['mttr_min']} min" if kpis["mttr_min"] is not None else "-"
    hh_hours = round(kpis["hh_total_min"] / 60.0, 1)
    available_width = max(doc.width - 14, 400.0)

    eyebrow_parts = [brand["system_name"], brand["company_name"]]
    if brand["department"]:
        eyebrow_parts.append(brand["department"])
    eyebrow_text = "  |  ".join(p for p in eyebrow_parts if p)

    clean_subtitle = (subtitle or "").strip()
    meta_parts = [f"Gerado em: {now_str}"]
    if brand["author_name"]:
        meta_parts.append(f"Emitente: {brand['author_name']}")
    meta_parts.append(f"Total de Ocorrências: {kpis['total']}")
    meta_parts.append("Domínio: vision.fk.adm.br")
    meta_line = "  |  ".join(meta_parts)

    masthead_text_items: List[Any] = [
        Paragraph(html.escape(_winansi_safe(eyebrow_text.upper())), eyebrow_style),
        Paragraph(html.escape(_winansi_safe(header_title)), title_style),
    ]
    if clean_subtitle:
        masthead_text_items.append(Paragraph(html.escape(_winansi_safe(clean_subtitle)), subtitle_style))
    masthead_text_items.append(Paragraph(html.escape(_winansi_safe(meta_line)), meta_style))

    logo_flowable = None
    decoded_logo = _decode_brand_logo(brand.get("logo_data_url"))
    if decoded_logo is not None:
        try:
            _, logo_bytes = decoded_logo
            logo_flowable = RLImage(io.BytesIO(logo_bytes), width=92, height=44, kind="proportional")
            logo_flowable.hAlign = "CENTER"
        except Exception:
            logo_flowable = None

    if logo_flowable is not None:
        logo_col_w = 104.0
        text_col_w = max(available_width - logo_col_w, 280.0)
        masthead_tbl = Table(
            [[logo_flowable, masthead_text_items]],
            colWidths=[logo_col_w, text_col_w],
        )
        masthead_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                    ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#cbd5e1")),
                    ("LINEBELOW", (0, 0), (-1, 0), 1.8, colors.HexColor("#0284c7")),
                    ("LINEAFTER", (0, 0), (0, 0), 0.5, colors.HexColor("#e2e8f0")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (0, 0), (0, 0), "CENTER"),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
    else:
        masthead_tbl = Table([[masthead_text_items]], colWidths=[available_width])
        masthead_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                    ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#cbd5e1")),
                    ("LINEBELOW", (0, 0), (-1, 0), 1.8, colors.HexColor("#0284c7")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
    story.append(masthead_tbl)
    story.append(Spacer(1, 6))

    if show_kpis:
        kpi_cells = [
            Paragraph(f"<b>Total:</b> {kpis['total']}", kpi_style),
            Paragraph(f"<b>Panes:</b> {kpis['pane_count']} ({int(round(kpis['pane_total_min']))} min)", kpi_style),
            Paragraph(f"<b>MTTR:</b> {mttr_str}", kpi_style),
            Paragraph(f"<b>Jumps:</b> {kpis['jump_count']} ({kpis['jump_pendentes']} pend.)", kpi_style),
            Paragraph(f"<b>Relevantes:</b> {kpis['relevant_count']} | <b>Reunião:</b> {kpis['meeting_count']}", kpi_style),
            Paragraph(f"<b>HH Total:</b> {kpis['hh_total_min']} min ({hh_hours}h)", kpi_style),
        ]
        kpi_table = Table([kpi_cells], colWidths=[available_width / len(kpi_cells)] * len(kpi_cells))
        kpi_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                    ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#cbd5e1")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(kpi_table)
        story.append(Spacer(1, 8))
    story.append(HRFlowable(width="100%", thickness=1.2, color=colors.HexColor("#cbd5e1"), spaceAfter=8))

    fields = _resolve_fields(selected_fields)
    ordered = _order_occurrences(
        occurrences,
        grouping_field,
        sort_key=sort_key,
        area_order_map=area_order_map,
        area_label_map=area_label_map,
        fl_desc_map=fl_desc_map,
    )
    has_grouping = bool(grouping_field and grouping_field not in ("nenhum", "none"))
    group_buckets = _bucket_grouped_occurrences(
        ordered,
        grouping_field,
        area_label_map=area_label_map,
        fl_desc_map=fl_desc_map,
    )

    if not ordered:
        empty_tbl = Table(
            [[Paragraph("Nenhuma ocorrência encontrada para os filtros selecionados.", card_styles["cell"])]],
            colWidths=[available_width],
        )
        empty_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("TOPPADDING", (0, 0), (-1, -1), 12),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ]
            )
        )
        story.append(empty_tbl)
    else:
        has_narrative = any(f["key"] in _NARRATIVE_FIELD_KEYS for f in fields)
        mode_norm = (layout_mode or "auto").strip().lower()
        if mode_norm == "table":
            use_compact_table = True
        elif mode_norm == "cards":
            use_compact_table = False
        else:
            use_compact_table = len(fields) <= 5 and not has_narrative

        def _make_group_banner(g_key: str, g_items: List[Occurrence]) -> Table:
            subtotal = _format_group_subtotal(g_items)
            banner = Table(
                [
                    [
                        Paragraph(html.escape(_winansi_safe(f"Grupo: {g_key}")), card_styles["group"]),
                        Paragraph(html.escape(_winansi_safe(subtotal)), card_styles["group_kpi"]),
                    ]
                ],
                colWidths=[available_width * 0.55, available_width * 0.45],
            )
            banner.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#1e293b")),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                        ("LEFTPADDING", (0, 0), (-1, -1), 8),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ]
                )
            )
            return banner

        if use_compact_table:
            col_count = len(fields)
            col_widths = _compute_pdf_col_widths(fields, available_width)
            headers = [
                Paragraph(f"<b>{html.escape(_winansi_safe(f['label']))}</b>", card_styles["cell_bold"])
                for f in fields
            ]
            base_tbl_styles = [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
            grp_banner_style = ParagraphStyle(
                "TblGrp", parent=base_styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, leading=11, textColor=colors.HexColor("#1e293b")
            )

            def _build_occ_row(occ: Occurrence) -> List[Paragraph]:
                row = []
                for f in fields:
                    val = _winansi_safe(
                        format_cell_value(
                            occ,
                            f["key"],
                            include_comments=include_atc_comments,
                            fl_desc_map=fl_desc_map,
                        )
                    )
                    esc_val = html.escape(val).replace("\n", "<br/>")
                    if f["key"] == "pane" and occ.teve_pane:
                        p_text = f"<font color='#dc2626'><b>{esc_val}</b></font>"
                    elif f["key"] == "jump" and occ.tem_jump_force:
                        p_text = f"<font color='#d97706'><b>{esc_val}</b></font>"
                    else:
                        p_text = esc_val
                    row.append(Paragraph(p_text, card_styles["cell"]))
                return row

            if has_grouping and page_break_per_group:
                for g_idx, (g_key, g_items) in enumerate(group_buckets):
                    if g_idx > 0:
                        story.append(PageBreak())
                    story.append(_make_group_banner(g_key, g_items))
                    story.append(Spacer(1, 5))
                    tbl_rows: List[List[Any]] = [list(headers)] + [_build_occ_row(occ) for occ in g_items]
                    t = Table(tbl_rows, colWidths=col_widths, repeatRows=1, splitByRow=1, splitInRow=1)
                    t.setStyle(TableStyle(base_tbl_styles))
                    story.append(t)
            else:
                table_data: List[List[Any]] = [list(headers)]
                extra_styles: List[tuple] = []
                for g_key, g_items in group_buckets:
                    if has_grouping:
                        grp_row_idx = len(table_data)
                        subtotal = _format_group_subtotal(g_items)
                        grp_label = html.escape(_winansi_safe(f"Grupo: {g_key}  —  {subtotal}"))
                        table_data.append([Paragraph(f"<b>{grp_label}</b>", grp_banner_style)] + [""] * (col_count - 1))
                        if col_count > 1:
                            extra_styles.append(("SPAN", (0, grp_row_idx), (col_count - 1, grp_row_idx)))
                        extra_styles.append(("BACKGROUND", (0, grp_row_idx), (-1, grp_row_idx), colors.HexColor("#e2e8f0")))
                    for occ in g_items:
                        table_data.append(_build_occ_row(occ))

                t = Table(table_data, colWidths=col_widths, repeatRows=1, splitByRow=1, splitInRow=1)
                t.setStyle(TableStyle(base_tbl_styles + extra_styles))
                story.append(t)
        else:
            # Structured Executive Dossier Cards: zero mid-tag wrapping, clear visual hierarchy
            grid_cols = 2 if is_portrait else 3
            running_idx = 0
            for g_idx, (g_key, g_items) in enumerate(group_buckets):
                if has_grouping:
                    if page_break_per_group and g_idx > 0:
                        story.append(PageBreak())
                    story.append(_make_group_banner(g_key, g_items))
                    story.append(Spacer(1, 5))

                for occ in g_items:
                    running_idx += 1
                    card = _build_pdf_card(
                        running_idx,
                        occ,
                        fields,
                        include_atc_comments,
                        available_width,
                        card_styles,
                        grid_cols=grid_cols,
                        hide_empty_fields=hide_empty_fields,
                        fl_desc_map=fl_desc_map,
                    )
                    try:
                        _, card_h = card.wrap(available_width, doc.height)
                    except Exception:
                        card_h = doc.height
                    if card_h <= doc.height * 0.85:
                        story.append(KeepTogether([card, Spacer(1, 7)]))
                    else:
                        story.append(card)
                        story.append(Spacer(1, 7))

    footer_brand = brand["system_name"]
    if brand["company_name"] and brand["company_name"].lower() not in footer_brand.lower():
        footer_brand = f"{footer_brand} · {brand['company_name']}"
    footer_left = f"{footer_brand} | {header_title} | Gerado em {now_str}"
    doc.build(
        story,
        canvasmaker=lambda *args, **kwargs: _NumberedCanvas(*args, footer_left=footer_left, **kwargs),
    )
    buffer.seek(0)
    return buffer.getvalue()


def _estimate_row_height(row_values: List[str], col_widths: List[float]) -> float:
    max_lines = 1
    for val, col_w in zip(row_values, col_widths):
        eff_chars = max(int(col_w) - 3, 12)
        total_lines = 0
        for raw_line in (val or "").split("\n"):
            total_lines += max(1, math.ceil(len(raw_line) / eff_chars))
        max_lines = max(max_lines, total_lines)
    return min(max(max_lines * 13.5 + 8.0, 22.0), 409.0)


def generate_excel_report(
    occurrences: List[Occurrence],
    selected_fields: List[str],
    header_title: str = "ATC Vision — Relatório de Confiabilidade",
    include_atc_comments: bool = True,
    grouping_field: Optional[str] = None,
    tz_name: Optional[str] = None,
    sort_key: Optional[str] = None,
    area_order_map: Optional[Dict[str, int]] = None,
    area_label_map: Optional[Dict[str, str]] = None,
    orientation: str = "landscape",
    show_kpis: bool = True,
    subtitle: Optional[str] = None,
    fl_desc_map: Optional[Dict[str, str]] = None,
    brand_config: Optional[Dict[str, Any]] = None,
) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ocorrências"
    ws.page_setup.orientation = (
        ws.ORIENTATION_PORTRAIT if (orientation or "landscape").strip().lower() == "portrait" else ws.ORIENTATION_LANDSCAPE
    )

    fields = _resolve_fields(selected_fields)
    brand = _resolve_brand_config(brand_config)
    now_str = plant_now_naive(tz_name).strftime("%d/%m/%Y %H:%M")
    kpis = compute_report_kpis(list(occurrences))
    mttr_str = f"{kpis['mttr_min']} min" if kpis["mttr_min"] is not None else "-"
    ordered = _order_occurrences(
        occurrences,
        grouping_field,
        sort_key=sort_key,
        area_order_map=area_order_map,
        area_label_map=area_label_map,
        fl_desc_map=fl_desc_map,
    )

    has_datas_col = any(f["key"] == "datas_cronologia" for f in fields)
    div_notes_by_occ = [_date_divergence_note(o)[1] for o in ordered]
    include_obs_col = (not has_datas_col) and any(n is not None for n in div_notes_by_occ)
    total_cols = len(fields) + (1 if include_obs_col else 0)

    # Row 1: Brand + Title banner
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=total_cols)
    clean_subtitle = (subtitle or "").strip()
    brand_prefix = f"{brand['system_name']} — {brand['company_name']}"
    if brand["department"]:
        brand_prefix = f"{brand_prefix} ({brand['department']})"
    title_core = f"{header_title} — {clean_subtitle}" if clean_subtitle else header_title
    author_suffix = f" | Emitente: {brand['author_name']}" if brand["author_name"] else ""
    raw_title = f"[{brand_prefix}] {title_core} (Gerado: {now_str}{author_suffix})"
    title_text = sanitize_excel_cell(raw_title)
    title_cell = ws.cell(row=1, column=1, value=title_text)
    title_cell.font = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    title_cell.fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30

    # Row 2: Executive KPI summary banner (or compact scope summary when show_kpis=False)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=total_cols)
    if show_kpis:
        kpi_text = sanitize_excel_cell(
            f"Total: {kpis['total']} | Panes: {kpis['pane_count']} ({int(round(kpis['pane_total_min']))} min) | "
            f"MTTR: {mttr_str} | Jumps: {kpis['jump_count']} ({kpis['jump_pendentes']} pendentes) | "
            f"Relevantes: {kpis['relevant_count']} | Reunião: {kpis['meeting_count']} | HH Total: {kpis['hh_total_min']} min"
        )
    else:
        kpi_text = sanitize_excel_cell(f"Total de Ocorrências: {kpis['total']} | Emitido em {now_str}")
    kpi_cell = ws.cell(row=2, column=1, value=kpi_text)
    kpi_cell.font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    kpi_cell.fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    kpi_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 22

    # Row 3: Column Headers
    header_row = 3
    header_fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    export_headers = [f["label"] for f in fields] + (["Observação de Data"] if include_obs_col else [])
    for col_idx, lbl in enumerate(export_headers, 1):
        cell = ws.cell(row=header_row, column=col_idx, value=lbl)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border
    ws.row_dimensions[header_row].height = 26

    # Data Rows
    pane_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    jump_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    obs_date_fill = PatternFill(start_color="F0F9FF", end_color="F0F9FF", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

    row_safe_texts: List[List[str]] = []

    for offset_idx, occ in enumerate(ordered):
        row_idx = header_row + 1 + offset_idx
        row_vals: List[str] = []
        for col_idx, f in enumerate(fields, 1):
            val = format_cell_value(
                occ, f["key"], include_comments=include_atc_comments, fl_desc_map=fl_desc_map
            )
            safe_val = sanitize_excel_cell(val)
            row_vals.append(str(safe_val or ""))
            cell = ws.cell(row=row_idx, column=col_idx, value=safe_val)
            cell.font = Font(name="Calibri", size=9.5)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = thin_border

            if f["key"] == "pane" and occ.teve_pane:
                cell.fill = pane_fill
                cell.font = Font(name="Calibri", size=9.5, bold=True, color="B91C1C")
            elif f["key"] == "jump" and occ.tem_jump_force:
                cell.fill = jump_fill
                cell.font = Font(name="Calibri", size=9.5, bold=True, color="B45309")
            elif offset_idx % 2 == 1:
                cell.fill = zebra_fill
        if include_obs_col:
            obs_text = sanitize_excel_cell(div_notes_by_occ[offset_idx] or "-")
            row_vals.append(str(obs_text or "-"))
            obs_cell = ws.cell(row=row_idx, column=total_cols, value=obs_text)
            obs_cell.font = Font(name="Calibri", size=9.5, color="0369A1" if div_notes_by_occ[offset_idx] else "475569")
            obs_cell.alignment = Alignment(vertical="top", wrap_text=True)
            obs_cell.border = thin_border
            if div_notes_by_occ[offset_idx]:
                obs_cell.fill = obs_date_fill
            elif offset_idx % 2 == 1:
                obs_cell.fill = zebra_fill
        row_safe_texts.append(row_vals)

    # Smart column widths (skipping merged banner rows 1..2)
    col_widths: List[float] = []
    width_keys = [f["key"] for f in fields] + (["datas_cronologia"] if include_obs_col else [])
    for col_idx, (w_key, hdr_lbl) in enumerate(zip(width_keys, export_headers), 1):
        min_w, max_w = _XLSX_WIDTH_BOUNDS.get(w_key, (16, 48))
        max_len = len(hdr_lbl)
        for row_vals in row_safe_texts:
            for line in row_vals[col_idx - 1].split("\n"):
                max_len = max(max_len, len(line))
        computed_w = float(min(max(max_len + 3, min_w), max_w))
        col_widths.append(computed_w)
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = computed_w

    # Calculated row heights so multi-line descriptions/confirmations are never cut off
    for offset_idx, row_vals in enumerate(row_safe_texts):
        row_idx = header_row + 1 + offset_idx
        ws.row_dimensions[row_idx].height = _estimate_row_height(row_vals, col_widths)

    # Freeze Title + KPI + Header rows and enable autofilter
    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = f"A{header_row}:{openpyxl.utils.get_column_letter(total_cols)}{header_row + len(ordered)}"

    # Second sheet with structured KPIs
    ws_kpi = wb.create_sheet(title="Resumo KPIs")
    kpi_rows = [
        ("Indicador", "Valor"),
        ("Sistema", sanitize_excel_cell(brand["system_name"])),
        ("Empresa / Planta", sanitize_excel_cell(brand["company_name"])),
        ("Departamento / Área", sanitize_excel_cell(brand["department"] or "-")),
        ("Emitente", sanitize_excel_cell(brand["author_name"] or "-")),
        ("Título do Relatório", sanitize_excel_cell(header_title)),
        ("Gerado em", now_str),
        ("Total de Ocorrências", kpis["total"]),
        ("Ocorrências com Obs. Data (≥30d)", sum(1 for n in div_notes_by_occ if n)),
        ("Total de Panes", kpis["pane_count"]),
        ("Minutos em Pane", kpis["pane_total_min"]),
        ("MTTR (min)", kpis["mttr_min"] if kpis["mttr_min"] is not None else "-"),
        ("Jumps / Forces (Total)", kpis["jump_count"]),
        ("Jumps Pendentes", kpis["jump_pendentes"]),
        ("Ocorrências Relevantes", kpis["relevant_count"]),
        ("Ocorrências para Análise", kpis["analyze_count"]),
        ("Destaques de Reunião", kpis["meeting_count"]),
        ("HH Total (min)", kpis["hh_total_min"]),
    ]
    for r_i, (k_label, k_val) in enumerate(kpi_rows, 1):
        c1 = ws_kpi.cell(row=r_i, column=1, value=k_label)
        c2 = ws_kpi.cell(row=r_i, column=2, value=k_val)
        c1.border = thin_border
        c2.border = thin_border
        if r_i == 1:
            c1.font = header_font
            c2.font = header_font
            c1.fill = header_fill
            c2.fill = header_fill
    ws_kpi.column_dimensions["A"].width = 30
    ws_kpi.column_dimensions["B"].width = 45

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()


def generate_csv_report(
    occurrences: List[Occurrence],
    selected_fields: List[str],
    include_atc_comments: bool = True,
    grouping_field: Optional[str] = None,
    include_bom: bool = True,
    sort_key: Optional[str] = None,
    area_order_map: Optional[Dict[str, int]] = None,
    area_label_map: Optional[Dict[str, str]] = None,
    fl_desc_map: Optional[Dict[str, str]] = None,
) -> str:
    fields = _resolve_fields(selected_fields)

    output = io.StringIO()
    if include_bom:
        output.write("\ufeff")
    writer = csv.writer(output, delimiter=";", quoting=csv.QUOTE_MINIMAL)

    ordered = _order_occurrences(
        occurrences,
        grouping_field,
        sort_key=sort_key,
        area_order_map=area_order_map,
        area_label_map=area_label_map,
        fl_desc_map=fl_desc_map,
    )
    has_datas_col = any(f["key"] == "datas_cronologia" for f in fields)
    div_notes_by_occ = [_date_divergence_note(o)[1] for o in ordered]
    include_obs_col = (not has_datas_col) and any(n is not None for n in div_notes_by_occ)

    writer.writerow([f["label"] for f in fields] + (["Observação de Data"] if include_obs_col else []))
    for idx_o, occ in enumerate(ordered):
        row = [
            str(
                sanitize_excel_cell(
                    format_cell_value(
                        occ, f["key"], include_comments=include_atc_comments, fl_desc_map=fl_desc_map
                    )
                )
            ).replace("\n", " | ")
            for f in fields
        ]
        if include_obs_col:
            row.append(str(sanitize_excel_cell(div_notes_by_occ[idx_o] or "-")))
        writer.writerow(row)

    return output.getvalue()


def generate_whatsapp_teams_report(
    occurrences: List[Occurrence],
    header_title: str = "ATC Vision — Relatório Diário de Turno",
    include_atc_comments: bool = True,
    grouping_field: Optional[str] = None,
    selected_fields: Optional[List[str]] = None,
    is_markdown: bool = False,
    tz_name: Optional[str] = None,
    sort_key: Optional[str] = None,
    area_order_map: Optional[Dict[str, int]] = None,
    area_label_map: Optional[Dict[str, str]] = None,
    fl_desc_map: Optional[Dict[str, str]] = None,
    brand_config: Optional[Dict[str, Any]] = None,
) -> str:
    now_str = plant_now_naive(tz_name).strftime("%d/%m/%Y %H:%M")
    kpis = compute_report_kpis(list(occurrences))
    mttr_str = f"{kpis['mttr_min']} min" if kpis["mttr_min"] is not None else "-"
    b = "**" if is_markdown else "*"
    brand = _resolve_brand_config(brand_config)
    brand_meta = f"{brand['system_name']} — {brand['company_name']}"
    if brand["department"]:
        brand_meta += f" ({brand['department']})"
    author_part = f" | {b}Emitente:{b} {brand['author_name']}" if brand["author_name"] else ""

    if is_markdown:
        lines = [
            f"# {header_title}",
            f"_{brand_meta}_",
            "",
            f"- **Emissão:** {now_str}{author_part} | **Total:** {kpis['total']} ocorrências",
            f"- **Panes Operacionais:** {kpis['pane_count']} ({int(round(kpis['pane_total_min']))} min | MTTR: {mttr_str})",
            f"- **Jumps / Forces:** {kpis['jump_count']} ({kpis['jump_pendentes']} pendentes)",
            f"- **Foco ATC:** {kpis['relevant_count']} relevantes | {kpis['meeting_count']} em pauta | **HH Total:** {kpis['hh_total_min']} min",
            "",
            "---",
            "",
        ]
    else:
        lines = [
            f"📊 *{header_title.upper()}*",
            f"🏭 _{brand_meta}_",
            f"🗓️ *Emissão:* {now_str}{author_part} | *Total:* {kpis['total']} ocorrências",
            "",
            f"🚨 *Panes Operacionais:* {kpis['pane_count']} ({int(round(kpis['pane_total_min']))} min | MTTR: {mttr_str})",
            f"⚠️ *Jumps / Forces:* {kpis['jump_count']} ({kpis['jump_pendentes']} pendentes)",
            f"⭐ *Foco ATC:* {kpis['relevant_count']} relevantes | {kpis['meeting_count']} em pauta | ⏱️ *HH:* {kpis['hh_total_min']} min",
            "──────────────────────────────",
        ]

    ordered = _order_occurrences(
        occurrences,
        grouping_field,
        sort_key=sort_key,
        area_order_map=area_order_map,
        area_label_map=area_label_map,
        fl_desc_map=fl_desc_map,
    )
    has_grouping = bool(grouping_field and grouping_field not in ("nenhum", "none"))
    use_selected = bool(selected_fields)
    fields = _resolve_fields(selected_fields) if use_selected else []

    current_group = None
    for idx, occ in enumerate(ordered, 1):
        if has_grouping:
            g_key = get_grouping_key(
                occ,
                grouping_field,
                area_label_map=area_label_map,
                fl_desc_map=fl_desc_map,
            )
            if g_key != current_group:
                current_group = g_key
                if is_markdown:
                    lines.append(f"### Grupo: {current_group}")
                    lines.append("")
                else:
                    lines.append(f"📁 *Grupo: {current_group}*")
                    lines.append("──────────────────────────────")

        pf_code = (occ.posicao_funcional or "").strip()
        pf_desc = _pf_description(occ, fl_desc_map=fl_desc_map)
        pf = f"{pf_code} — {pf_desc}" if (pf_code and pf_desc) else (pf_code or "Área Geral")
        esp_label = _format_specialty(occ.especialidade)
        icons = []
        if occ.teve_pane:
            dur_p = int(round(_effective_pane_minutes(occ)))
            icons.append(
                f"PANE (Perda de Produção) ({dur_p}m)"
                if is_markdown
                else f"🛑 PANE (Perda de Produção) ({dur_p}m)"
            )
        if occ.tem_jump_force:
            jst = occ.jump_status or "PENDENTE"
            icons.append(f"JUMP [{jst}]" if is_markdown else f"⚠️ JUMP [{jst}]")
        if getattr(occ, "flag_destaque_reuniao", False):
            icons.append("REUNIÃO" if is_markdown else "📌 REUNIÃO")
        if occ.flag_relevante:
            icons.append("RELEVANTE" if is_markdown else "⭐ RELEVANTE")
        if occ.flag_analisar:
            icons.append("ANALISAR" if is_markdown else "🔍 ANALISAR")
        icons.append(esp_label)

        icon_header = f" [{' | '.join(icons)}]" if icons else ""

        if is_markdown:
            lines.append(f"#### {idx}. {pf}{icon_header}")
        else:
            lines.append(f"*{idx}. {pf}*{icon_header}")

        if use_selected:
            has_datas_sel = any(f["key"] == "datas_cronologia" for f in fields)
            for f in fields:
                val = format_cell_value(
                    occ, f["key"], include_comments=include_atc_comments, fl_desc_map=fl_desc_map
                )
                single_line = val.replace("\n", " | ")
                lines.append(f"- {b}{f['label']}:{b} {single_line}" if is_markdown else f"   • *{f['label']}:* {single_line}")
            if not has_datas_sel:
                _, div_note = _date_divergence_note(occ)
                if div_note:
                    lines.append(
                        f"- {b}Obs. Data:{b} {div_note.replace('Obs. Data: ', '')}"
                        if is_markdown
                        else f"   • ℹ️ *Obs. Data:* {div_note.replace('Obs. Data: ', '')}"
                    )
        else:
            lines.append(
                f"- {b}Nota:{b} {occ.numero_nota or '-'} | {b}Ordem:{b} {occ.numero_ordem or '-'}"
                if is_markdown
                else f"   • *Nota:* {occ.numero_nota or '-'} | *Ordem:* {occ.numero_ordem or '-'}"
            )
            lines.append(
                f"- {b}Título:{b} {occ.titulo or '-'}"
                if is_markdown
                else f"   • *Título:* {occ.titulo or '-'}"
            )
            _, div_note = _date_divergence_note(occ)
            if div_note:
                lines.append(
                    f"- {b}Obs. Data:{b} {div_note.replace('Obs. Data: ', '')}"
                    if is_markdown
                    else f"   • ℹ️ *Obs. Data:* {div_note.replace('Obs. Data: ', '')}"
                )
            if pf_desc and not pf_code:
                lines.append(
                    f"- {b}Local:{b} {pf_desc}"
                    if is_markdown
                    else f"   • *Local:* {pf_desc}"
                )
            desc_notif = _notification_description_text(occ)
            if desc_notif != "-":
                single_desc = desc_notif.replace("\n", " | ")
                lines.append(
                    f"- {b}Descrição da Notificação:{b} {single_desc}"
                    if is_markdown
                    else f"   • *Descrição da Notificação:* {single_desc}"
                )
            conf_txt = _confirmation_details_text(occ)
            if conf_txt != "-":
                single_conf = conf_txt.replace("\n", " | ")
                lines.append(
                    f"- {b}Confirmações:{b} {single_conf}"
                    if is_markdown
                    else f"   • *Confirmações:* {single_conf}"
                )
            if occ.defeito or occ.causa:
                lines.append(
                    f"- {b}Modo de Falha:{b} {occ.defeito or '-'} / Causa: {occ.causa or '-'}"
                    if is_markdown
                    else f"   • *Modo de Falha:* {occ.defeito or '-'} / Causa: {occ.causa or '-'}"
                )
            if occ.tem_jump_force and occ.detalhe_jump_tarefas:
                lines.append(
                    f"- {b}Detalhe Jump:{b} {occ.detalhe_jump_tarefas}"
                    if is_markdown
                    else f"   • *Detalhe Jump:* {occ.detalhe_jump_tarefas}"
                )
            if include_atc_comments and occ.comments:
                for c in occ.comments:
                    lines.append(
                        f"- {b}ATC ({c.author_name}):{b} {c.comment_text}"
                        if is_markdown
                        else f"   • 💬 *ATC ({c.author_name}):* {c.comment_text}"
                    )
        lines.append("")

    if is_markdown:
        lines.append("---")
        lines.append("Auditoria visual completa: https://vision.fk.adm.br")
    else:
        lines.append("──────────────────────────────")
        lines.append("🔗 Acesse a auditoria visual completa: https://vision.fk.adm.br")
    return "\n".join(lines)


def generate_html_report(
    occurrences: List[Occurrence],
    selected_fields: List[str],
    header_title: str = "ATC Vision — Relatório de Confiabilidade",
    include_atc_comments: bool = True,
    grouping_field: Optional[str] = None,
    tz_name: Optional[str] = None,
    sort_key: Optional[str] = None,
    area_order_map: Optional[Dict[str, int]] = None,
    area_label_map: Optional[Dict[str, str]] = None,
    orientation: str = "landscape",
    page_break_per_group: bool = False,
    layout_mode: str = "auto",
    show_kpis: bool = True,
    hide_empty_fields: bool = False,
    subtitle: Optional[str] = None,
    fl_desc_map: Optional[Dict[str, str]] = None,
    brand_config: Optional[Dict[str, Any]] = None,
) -> str:
    fields = _resolve_fields(selected_fields)
    brand = _resolve_brand_config(brand_config)
    now_str = plant_now_naive(tz_name).strftime("%d/%m/%Y %H:%M")
    kpis = compute_report_kpis(list(occurrences))
    mttr_str = f"{kpis['mttr_min']} min" if kpis["mttr_min"] is not None else "-"
    hh_hours = round(kpis["hh_total_min"] / 60.0, 1)
    ordered = _order_occurrences(
        occurrences,
        grouping_field,
        sort_key=sort_key,
        area_order_map=area_order_map,
        area_label_map=area_label_map,
        fl_desc_map=fl_desc_map,
    )
    has_grouping = bool(grouping_field and grouping_field not in ("nenhum", "none"))
    group_buckets = _bucket_grouped_occurrences(
        ordered,
        grouping_field,
        area_label_map=area_label_map,
        fl_desc_map=fl_desc_map,
    )

    is_portrait = (orientation or "landscape").strip().lower() == "portrait"
    page_orientation = "portrait" if is_portrait else "landscape"
    container_max_width = "900px" if is_portrait else "1280px"
    grid_columns_css = "repeat(2, minmax(0, 1fr))" if is_portrait else "repeat(auto-fit, minmax(220px, 1fr))"

    has_narrative = any(f["key"] in _NARRATIVE_FIELD_KEYS for f in fields)
    mode_norm = (layout_mode or "auto").strip().lower()
    if mode_norm == "table":
        use_compact_table = True
    elif mode_norm == "cards":
        use_compact_table = False
    else:
        use_compact_table = len(fields) <= 5 and not has_narrative

    header_covered = {"nota_ordem", "numero_nota", "numero_ordem", "titulo_resumo", "posicao_funcional"}
    body_blocks: List[str] = []

    if not ordered:
        body_blocks.append('<div class="empty">Nenhuma ocorrência encontrada para os filtros selecionados.</div>')
    elif use_compact_table:
        th_html = "".join(f"<th>{html.escape(f['label'])}</th>" for f in fields)

        def _render_tr(occ: Occurrence) -> str:
            tds: List[str] = []
            for f in fields:
                val = format_cell_value(
                    occ, f["key"], include_comments=include_atc_comments, fl_desc_map=fl_desc_map
                )
                esc_val = html.escape(val).replace("\n", "<br/>")
                cls = ""
                if f["key"] == "pane" and occ.teve_pane:
                    cls = ' class="td-pane"'
                elif f["key"] == "jump" and occ.tem_jump_force:
                    cls = ' class="td-jump"'
                tds.append(f"<td{cls}>{esc_val}</td>")
            return f"<tr>{''.join(tds)}</tr>"

        if has_grouping and page_break_per_group:
            for g_idx, (g_key, g_items) in enumerate(group_buckets):
                brk_cls = " group-page-break" if g_idx > 0 else ""
                subtotal = _format_group_subtotal(g_items)
                body_blocks.append(
                    f'<div class="group-banner{brk_cls}"><span>Grupo: {html.escape(g_key)}</span>'
                    f'<span class="group-kpi">{html.escape(subtotal)}</span></div>'
                )
                trs = "\n".join(_render_tr(occ) for occ in g_items)
                body_blocks.append(
                    f'<table class="data-table"><thead><tr>{th_html}</tr></thead><tbody>{trs}</tbody></table>'
                )
        else:
            all_trs: List[str] = []
            for g_key, g_items in group_buckets:
                if has_grouping:
                    subtotal = _format_group_subtotal(g_items)
                    all_trs.append(
                        f'<tr class="grp-row"><td colspan="{len(fields)}">Grupo: {html.escape(g_key)} '
                        f'<span class="grp-row-kpi">&mdash; {html.escape(subtotal)}</span></td></tr>'
                    )
                for occ in g_items:
                    all_trs.append(_render_tr(occ))
            body_blocks.append(
                f'<table class="data-table"><thead><tr>{th_html}</tr></thead><tbody>{"".join(all_trs)}</tbody></table>'
            )
    else:
        running_idx = 0
        for g_idx, (g_key, g_items) in enumerate(group_buckets):
            if has_grouping:
                brk_cls = " group-page-break" if (page_break_per_group and g_idx > 0) else ""
                subtotal = _format_group_subtotal(g_items)
                body_blocks.append(
                    f'<div class="group-banner{brk_cls}"><span>Grupo: {html.escape(g_key)}</span>'
                    f'<span class="group-kpi">{html.escape(subtotal)}</span></div>'
                )

            for occ in g_items:
                running_idx += 1
                pf = (occ.posicao_funcional or "").strip() or "Sem Posição Funcional"
                pf_desc = _pf_description(occ, fl_desc_map=fl_desc_map)
                arv = getattr(occ, "area_operacional", None) or occ.arvore_planta or arvore_from_fl(occ.posicao_funcional) or ""
                pf_with_desc = f"{pf} — {pf_desc}" if (occ.posicao_funcional and pf_desc) else pf
                pf_label = f"[{arv}] {pf_with_desc}" if arv else pf_with_desc
                nota_s = occ.numero_nota or "-"
                ordem_s = occ.numero_ordem or "-"

                esp_label = _format_specialty(occ.especialidade)
                badges: List[str] = []
                if occ.teve_pane:
                    badges.append(
                        f'<span class="badge badge-pane">PANE (Perda de Produção) ({int(round(_effective_pane_minutes(occ)))} min)</span>'
                    )
                if occ.tem_jump_force:
                    jst = occ.jump_status or "PENDENTE"
                    badges.append(f'<span class="badge badge-jump">JUMP [{html.escape(jst)}]</span>')
                if getattr(occ, "flag_destaque_reuniao", False):
                    badges.append('<span class="badge badge-meeting">REUNIÃO</span>')
                if occ.flag_relevante:
                    badges.append('<span class="badge badge-relevant">RELEVANTE</span>')
                if occ.flag_analisar:
                    badges.append('<span class="badge badge-analyze">ANALISAR</span>')
                div_days, div_note = _date_divergence_note(occ)
                if div_days is not None:
                    sign_str = f"+{div_days}d" if div_days >= 0 else f"{div_days}d"
                    badges.append(
                        f'<span class="badge badge-obs-date" title="{html.escape(div_note or "")}">Obs. Data ({html.escape(sign_str)})</span>'
                    )
                badges.append(f'<span class="badge badge-esp">{html.escape(esp_label)}</span>')

                pf_desc_html = ""
                obs_date_html = (
                    f'<div class="obs-date-note"><strong>Obs. Data (Informativo):</strong> '
                    f'{html.escape((div_note or "").replace("Obs. Data: ", ""))}</div>'
                    if div_note
                    else ""
                )

                meta_items: List[str] = []
                narrative_items: List[str] = []

                for f in fields:
                    fk = f["key"]
                    if fk in header_covered:
                        continue
                    val = format_cell_value(
                        occ, fk, include_comments=include_atc_comments, fl_desc_map=fl_desc_map
                    )
                    is_empty_val = (val or "").strip() in ("-", "")
                    if fk in _NARRATIVE_FIELD_KEYS or (fk == "jump" and occ.tem_jump_force and (occ.detalhe_jump_tarefas or "").strip()):
                        if val == "-" and fk in ("comentarios_atc", "descricoes_longas") and not include_atc_comments:
                            continue
                        if hide_empty_fields and is_empty_val:
                            continue
                        extra_cls = " narrative-jump" if (fk == "jump" and occ.tem_jump_force) else ""
                        narrative_items.append(
                            f'<div class="narrative{extra_cls}"><div class="narrative-lbl">{html.escape(f["label"])}</div>'
                            f'<div class="narrative-body">{html.escape(val)}</div></div>'
                        )
                    else:
                        if hide_empty_fields and is_empty_val:
                            continue
                        meta_items.append(
                            f'<div class="meta-cell"><span class="meta-lbl">{html.escape(f["label"])}:</span> '
                            f'<span class="meta-val">{html.escape(val).replace(chr(10), " | ")}</span></div>'
                        )

                meta_grid_html = f'<div class="meta-grid">{"".join(meta_items)}</div>' if meta_items else ""
                narratives_html = "".join(narrative_items)

                body_blocks.append(
                    f"""<article class="occ-card">
  <div class="occ-hdr">
    <div class="occ-hdr-left">
      <span class="occ-idx">#{running_idx}</span>
      <span class="occ-pf">{html.escape(pf_label)}</span>
      <span class="occ-nums">Nota: <b>{html.escape(nota_s)}</b> &middot; Ordem: <b>{html.escape(ordem_s)}</b></span>
    </div>
    <div class="occ-badges">{"".join(badges)}</div>
  </div>
  <div class="occ-title">{html.escape(occ.titulo or "(sem título)")}{pf_desc_html}</div>
  {obs_date_html}
  {meta_grid_html}
  {narratives_html}
</article>"""
                )

    body_content = "\n".join(body_blocks)
    clean_subtitle = (subtitle or "").strip()
    subtitle_html = f'<div class="subtitle">{html.escape(clean_subtitle)}</div>' if clean_subtitle else ""
    eyebrow_parts = [brand["system_name"], brand["company_name"]]
    if brand["department"]:
        eyebrow_parts.append(brand["department"])
    eyebrow_html = html.escape(" · ".join(p for p in eyebrow_parts if p))
    decoded_logo = _decode_brand_logo(brand.get("logo_data_url"))
    logo_html = (
        f'<div class="masthead-logo-wrap"><img class="masthead-logo" src="{html.escape(str(brand["logo_data_url"]))}" alt="Logo" /></div>'
        if decoded_logo is not None
        else ""
    )
    meta_strip_parts = [f"Emitido em: {now_str}"]
    if brand["author_name"]:
        meta_strip_parts.append(f"Emitente: {html.escape(brand['author_name'])}")
    meta_strip_parts.append(f"Total de Ocorrências: {kpis['total']}")
    meta_strip_parts.append("Domínio: vision.fk.adm.br")
    meta_strip_html = " &middot; ".join(meta_strip_parts)
    kpis_html = (
        f"""<div class="kpis">
      <div class="kpi"><b>Total</b><span>{kpis['total']}</span></div>
      <div class="kpi"><b>Panes</b><span>{kpis['pane_count']} ({int(round(kpis['pane_total_min']))} min)</span></div>
      <div class="kpi"><b>MTTR</b><span>{mttr_str}</span></div>
      <div class="kpi"><b>Jumps</b><span>{kpis['jump_count']} ({kpis['jump_pendentes']} pend.)</span></div>
      <div class="kpi"><b>Foco ATC</b><span>{kpis['relevant_count']} rel. / {kpis['meeting_count']} pauta</span></div>
      <div class="kpi"><b>HH Total</b><span>{kpis['hh_total_min']} min ({hh_hours}h)</span></div>
    </div>"""
        if show_kpis
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(header_title)}</title>
<style>
  @page {{ size: A4 {page_orientation}; margin: 12mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; margin: 24px auto; max-width: {container_max_width}; padding: 0 16px; background: #f8fafc; }}
  .container {{ max-width: {container_max_width}; margin: 0 auto; }}
  .report-hdr {{ background: #fff; border: 1px solid #cbd5e1; border-top: 3px solid #0284c7; border-radius: 10px; padding: 18px 20px; margin-bottom: 16px; }}
  .masthead {{ display: flex; align-items: center; gap: 16px; margin-bottom: 12px; }}
  .masthead-logo-wrap {{ flex-shrink: 0; border-right: 1px solid #e2e8f0; padding-right: 16px; display: flex; align-items: center; justify-content: center; }}
  .masthead-logo {{ max-height: 52px; max-width: 140px; object-fit: contain; display: block; }}
  .masthead-main {{ min-width: 0; flex: 1; }}
  .masthead-eyebrow {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: #0369a1; margin-bottom: 3px; }}
  h1 {{ font-size: 20px; margin: 0 0 4px 0; color: #0f172a; }}
  .subtitle {{ font-size: 13px; font-weight: 600; color: #334155; margin-bottom: 4px; }}
  .meta {{ font-size: 12px; color: #64748b; margin-bottom: 0; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-top: 12px; }}
  .kpi {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 8px 12px; font-size: 12px; }}
  .kpi b {{ display: block; font-size: 11px; color: #64748b; text-transform: uppercase; margin-bottom: 2px; }}
  .kpi span {{ font-size: 14px; font-weight: 700; color: #0f172a; }}
  .group-banner {{ background: #1e293b; color: #fff; font-weight: 700; font-size: 13px; padding: 7px 12px; border-radius: 6px; margin: 16px 0 8px 0; page-break-after: avoid; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }}
  .group-kpi {{ font-size: 11px; font-weight: 500; color: #cbd5e1; }}
  .group-page-break {{ margin-top: 28px; border-top: 2px dashed #94a3b8; }}
  .data-table {{ width: 100%; border-collapse: collapse; background: #fff; font-size: 12px; margin-bottom: 14px; border: 1px solid #cbd5e1; }}
  .data-table thead {{ display: table-header-group; background: #f1f5f9; }}
  .data-table th {{ text-align: left; padding: 8px 10px; border: 1px solid #cbd5e1; font-size: 11px; color: #0f172a; font-weight: 700; }}
  .data-table td {{ padding: 7px 10px; border: 1px solid #cbd5e1; vertical-align: top; color: #1e293b; }}
  .data-table tr.grp-row td {{ background: #e2e8f0; font-weight: 700; color: #0f172a; }}
  .grp-row-kpi {{ font-weight: 500; font-size: 11px; color: #475569; }}
  .td-pane {{ color: #b91c1c; font-weight: 700; background: #fef2f2; }}
  .td-jump {{ color: #b45309; font-weight: 700; background: #fffbeb; }}
  .occ-card {{ background: #fff; border: 1px solid #cbd5e1; border-radius: 8px; margin-bottom: 12px; overflow: hidden; box-shadow: 0 1px 2px rgba(15,23,42,0.04); break-inside: avoid; page-break-inside: avoid; }}
  .occ-hdr {{ background: #f1f5f9; border-bottom: 1px solid #cbd5e1; padding: 8px 12px; display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; page-break-after: avoid; }}
  .occ-hdr-left {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 12px; }}
  .occ-idx {{ background: #0f172a; color: #fff; font-weight: 700; padding: 2px 7px; border-radius: 4px; font-size: 11px; }}
  .occ-pf {{ font-weight: 700; color: #0f172a; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }}
  .occ-nums {{ color: #475569; }}
  .occ-badges {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .badge {{ font-size: 10px; font-weight: 700; padding: 2px 7px; border-radius: 999px; }}
  .badge-pane {{ background: #fee2e2; color: #b91c1c; border: 1px solid #fecaca; }}
  .badge-jump {{ background: #fef3c7; color: #b45309; border: 1px solid #fde68a; }}
  .badge-meeting {{ background: #e0f2fe; color: #0369a1; border: 1px solid #bae6fd; }}
  .badge-relevant {{ background: #d1fae5; color: #047857; border: 1px solid #a7f3d0; }}
  .badge-analyze {{ background: #ede9fe; color: #6d28d9; border: 1px solid #ddd6fe; }}
  .badge-obs-date {{ background: #f0f9ff; color: #0369a1; border: 1px solid #bae6fd; }}
  .badge-esp {{ background: #e2e8f0; color: #1e293b; border: 1px solid #cbd5e1; }}
  .occ-title {{ padding: 10px 12px; font-size: 14px; font-weight: 700; color: #0f172a; border-bottom: 1px solid #e2e8f0; page-break-after: avoid; }}
  .obs-date-note {{ padding: 6px 12px; background: #f0f9ff; border-bottom: 1px solid #bae6fd; font-size: 11.5px; color: #334155; }}
  .obs-date-note strong {{ color: #0369a1; }}
  .card-sub {{ font-size: 12px; font-weight: 400; color: #475569; margin-top: 2px; }}
  .meta-grid {{ display: grid; grid-template-columns: {grid_columns_css}; gap: 6px 12px; padding: 8px 12px; background: #f8fafc; border-bottom: 1px solid #e2e8f0; font-size: 12px; break-inside: avoid; }}
  .meta-lbl {{ font-weight: 600; color: #475569; }}
  .meta-val {{ color: #0f172a; }}
  .narrative {{ padding: 9px 12px; border-bottom: 1px solid #e2e8f0; font-size: 12px; }}
  .narrative:last-child {{ border-bottom: none; }}
  .narrative-jump {{ background: #fffbeb; }}
  .narrative-lbl {{ font-weight: 700; font-size: 11px; text-transform: uppercase; letter-spacing: 0.03em; color: #475569; margin-bottom: 4px; }}
  .narrative-body {{ white-space: pre-wrap; line-height: 1.45; color: #1e293b; overflow-wrap: anywhere; }}
  .empty {{ background: #fff; border: 1px solid #cbd5e1; border-radius: 8px; text-align: center; color: #64748b; padding: 28px; }}
  @media print {{
    body {{ background: #fff; margin: 0; max-width: none; padding: 0; }}
    .container {{ max-width: none; }}
    .report-hdr, .occ-card {{ box-shadow: none; break-inside: avoid; page-break-inside: avoid; }}
    .occ-hdr, .occ-title, .meta-grid {{ break-inside: avoid; }}
    .group-page-break {{ page-break-before: always; break-before: page; margin-top: 0; border-top: none; }}
  }}
</style>
</head>
<body>
<div class="container">
  <header class="report-hdr">
    <div class="masthead">
      {logo_html}
      <div class="masthead-main">
        <div class="masthead-eyebrow">{eyebrow_html}</div>
        <h1>{html.escape(header_title)}</h1>
        {subtitle_html}
        <div class="meta">{meta_strip_html}</div>
      </div>
    </div>
    {kpis_html}
  </header>
  <main>
    {body_content}
  </main>
</div>
</body>
</html>"""


def generate_json_report(
    occurrences: List[Occurrence],
    selected_fields: List[str],
    header_title: str = "ATC Vision — Relatório de Confiabilidade",
    include_atc_comments: bool = True,
    grouping_field: Optional[str] = None,
    tz_name: Optional[str] = None,
    sort_key: Optional[str] = None,
    area_order_map: Optional[Dict[str, int]] = None,
    area_label_map: Optional[Dict[str, str]] = None,
    fl_desc_map: Optional[Dict[str, str]] = None,
    brand_config: Optional[Dict[str, Any]] = None,
) -> str:
    fields = _resolve_fields(selected_fields)
    brand = _resolve_brand_config(brand_config)
    now_str = plant_now_naive(tz_name).isoformat()
    kpis = compute_report_kpis(list(occurrences))
    ordered = _order_occurrences(
        occurrences,
        grouping_field,
        sort_key=sort_key,
        area_order_map=area_order_map,
        area_label_map=area_label_map,
        fl_desc_map=fl_desc_map,
    )

    items = []
    for occ in ordered:
        rendered = {
            f["key"]: format_cell_value(
                occ, f["key"], include_comments=include_atc_comments, fl_desc_map=fl_desc_map
            )
            for f in fields
        }
        confirmations_list = [
            {
                "data_execucao": c.data_execucao.isoformat() if getattr(c, "data_execucao", None) else None,
                "hora_execucao": c.hora_execucao.isoformat() if getattr(c, "hora_execucao", None) else None,
                "centro_trabalho": getattr(c, "centro_trabalho", None),
                "matricula": getattr(c, "matricula", None),
                "nome_executante": getattr(c, "nome_executante", None),
                "duracao_min": getattr(c, "duracao_min", 0),
            }
            for c in (getattr(occ, "confirmations", None) or [])
        ]
        items.append(
            {
                "id": occ.id,
                "unique_sap_key": occ.unique_sap_key,
                "numero_nota": occ.numero_nota,
                "numero_ordem": occ.numero_ordem,
                "tipo_ocorrencia": occ.tipo_ocorrencia,
                "titulo": occ.titulo,
                "descricao_longa_notificacao": occ.descricao_longa_notificacao,
                "descricao_longa_ordem": occ.descricao_longa_ordem,
                "texto_confirmacao": occ.texto_confirmacao,
                "confirmations": confirmations_list,
                "operacoes": occ.operacoes or [],
                "especialidade": occ.especialidade,
                "especialidade_label": _format_specialty(occ.especialidade),
                "arvore_planta": occ.arvore_planta or arvore_from_fl(occ.posicao_funcional),
                "operational_unit_id": getattr(occ, "operational_unit_id", None),
                "area_operacional": getattr(occ, "area_operacional", None),
                "posicao_funcional": occ.posicao_funcional,
                "posicao_funcional_desc": _pf_description(occ, fl_desc_map=fl_desc_map) or None,
                "descricao_posicao_funcional": occ.descricao_posicao_funcional,
                "descricao_curta_objeto": occ.descricao_curta_objeto,
                "turno": _clean_turno_label(occ.turno) or None,
                "abertura_timestamp": occ.abertura_timestamp.isoformat() if occ.abertura_timestamp else None,
                "ultima_confirmacao_em": occ.ultima_confirmacao_em.isoformat() if getattr(occ, "ultima_confirmacao_em", None) else None,
                "teve_pane": occ.teve_pane,
                "duracao_pane_min": _effective_pane_minutes(occ) if occ.teve_pane else 0.0,
                "duracao_avaria_min": occ.duracao_avaria_min,
                "tem_jump_force": occ.tem_jump_force,
                "jump_status": occ.jump_status,
                "detalhe_jump_tarefas": occ.detalhe_jump_tarefas,
                "defeito": occ.defeito,
                "causa": occ.causa,
                "hh_total_minutos": occ.hh_total_minutos,
                "status_atc": occ.status_atc,
                "prioridade_atc": occ.prioridade_atc,
                "flag_relevante": occ.flag_relevante,
                "flag_analisar": occ.flag_analisar,
                "flag_destaque_reuniao": bool(getattr(occ, "flag_destaque_reuniao", False)),
                "date_divergence_days": _date_divergence_note(occ)[0],
                "date_divergence_note": _date_divergence_note(occ)[1],
                "group": get_grouping_key(
                    occ,
                    grouping_field,
                    area_label_map=area_label_map,
                    fl_desc_map=fl_desc_map,
                ) if grouping_field else "",
                "rendered_fields": rendered,
            }
        )

    payload = {
        "header_title": header_title,
        "brand": {
            "system_name": brand["system_name"],
            "company_name": brand["company_name"],
            "department": brand["department"],
            "author_name": brand["author_name"],
        },
        "generated_at": now_str,
        "count": len(items),
        "grouping_field": grouping_field,
        "kpis": kpis,
        "fields": [{"key": f["key"], "label": f["label"]} for f in fields],
        "items": items,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
