from __future__ import annotations

import csv
import html
import io
import json
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.db.models import Occurrence
from app.services.occurrence_service import plant_now_naive
from app.services.pdf_extractor import TIPO_LABELS, arvore_from_fl

FIELD_DEFINITIONS = [
    {"key": "nota_ordem", "label": "Nota / Ordem", "default": True},
    {"key": "posicao_funcional", "label": "Posição Funcional + Descrição Curta", "default": True},
    {"key": "arvore_completa", "label": "Árvore Completa da Posição Funcional", "default": False},
    {"key": "arvore_planta", "label": "Área / Planta (Árvore)", "default": False},
    {"key": "titulo_resumo", "label": "Título e Resumo da Intervenção", "default": True},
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

_PDF_COL_WEIGHTS: Dict[str, float] = {
    "nota_ordem": 1.15,
    "posicao_funcional": 1.75,
    "arvore_completa": 2.0,
    "arvore_planta": 0.85,
    "titulo_resumo": 2.2,
    "pane": 0.95,
    "jump": 1.55,
    "comentarios_atc": 2.15,
    "executantes_hh": 1.45,
    "defeito_causa": 1.65,
    "status_atc": 1.05,
    "flags_atc": 1.05,
    "turno_abertura": 1.15,
    "datas_cronologia": 1.25,
    "tipo": 1.05,
    "especialidade": 0.95,
    "equipamento": 1.45,
    "status_ordem": 0.95,
    "prioridade_sap": 0.85,
    "duracao_avaria_min": 0.9,
    "reportado_por": 1.25,
    "grupo_planejamento": 0.95,
    "descricoes_longas": 2.5,
}

_ILLEGAL_CHARACTERS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_TURNO_DUP_RE = re.compile(r"^(?:Turno\s+)+", re.I)


def _clean_turno_label(raw: Optional[str]) -> str:
    if not raw:
        return ""
    return _TURNO_DUP_RE.sub("Turno ", raw.strip())


def _winansi_safe(text: str) -> str:
    """Replaces characters outside WinAnsi/cp1252 so ReportLab Type1 Helvetica never renders garbage glyphs."""
    if not text:
        return text
    out: List[str] = []
    for ch in text:
        try:
            ch.encode("cp1252")
            out.append(ch)
        except UnicodeEncodeError:
            # Drop astral emojis / unsupported symbols cleanly; keep spacing intact
            if ord(ch) > 0xFFFF:
                continue
            out.append("?")
    return "".join(out)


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


def get_grouping_key(occ: Occurrence, grouping_field: Optional[str]) -> str:
    """Extracts a human-readable grouping key from an occurrence."""
    if not grouping_field or grouping_field in ("nenhum", "none"):
        return ""
    if grouping_field in ("arvore_planta", "posicao_funcional"):
        return (
            occ.arvore_planta
            or arvore_from_fl(occ.posicao_funcional)
            or occ.posicao_funcional
            or "Sem Área"
        ).strip()
    if grouping_field in ("tipo", "tipo_ocorrencia"):
        raw_tipo = occ.tipo_ocorrencia or ""
        return TIPO_LABELS.get(raw_tipo, raw_tipo.replace("_", " ") or "Sem Tipo")
    if grouping_field == "especialidade":
        return occ.especialidade or "OUTRA"
    if grouping_field == "status_atc":
        raw_status = occ.status_atc or ""
        return STATUS_ATC_LABELS.get(raw_status, raw_status or "Sem Status")
    if grouping_field == "turno":
        return _clean_turno_label(occ.turno) or "Sem Turno"
    return str(getattr(occ, grouping_field, "") or "")


def _order_occurrences(
    occurrences: List[Occurrence],
    grouping_field: Optional[str],
) -> List[Occurrence]:
    """Preserves caller sort order, stably grouping by grouping_key when active."""
    ordered = list(occurrences)
    if grouping_field and grouping_field not in ("nenhum", "none"):
        ordered.sort(key=lambda o: get_grouping_key(o, grouping_field))
    return ordered


def format_cell_value(occ: Occurrence, field_key: str, include_comments: bool = True) -> str:
    if field_key == "nota_ordem":
        nota = occ.numero_nota or "-"
        ordem = occ.numero_ordem or "-"
        return f"Nota: {nota}\nOrdem: {ordem}"

    elif field_key == "posicao_funcional":
        pf = occ.posicao_funcional or "-"
        desc = (occ.descricao_curta_objeto or occ.descricao_posicao_funcional or "").strip()
        return f"{pf}\n{desc}" if desc else pf

    elif field_key == "arvore_completa":
        pf = occ.posicao_funcional or ""
        arv = occ.arvore_planta or arvore_from_fl(pf) or ""
        desc = (occ.descricao_posicao_funcional or occ.descricao_curta_objeto or "").strip()
        if not pf and not arv:
            return "-"
        parts = [p.strip() for p in pf.split("-") if p.strip()] if pf else []
        hierarchy = " > ".join("-".join(parts[: i + 1]) for i in range(len(parts))) if parts else pf
        prefix = f"[{arv}] " if arv else ""
        line1 = f"{prefix}{hierarchy}".strip()
        return f"{line1}\n{desc}" if desc else line1

    elif field_key == "arvore_planta":
        return occ.arvore_planta or arvore_from_fl(occ.posicao_funcional) or "-"

    elif field_key == "titulo_resumo":
        return occ.titulo or "-"

    elif field_key == "pane":
        if occ.teve_pane:
            dur = _effective_pane_minutes(occ)
            return f"SIM ({int(round(dur))} min)"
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
            return f"Ab: {ab}\n1ª Cf: {p_conf.strftime('%d/%m/%Y %H:%M')}\nÚlt. Cf: {u_conf.strftime('%d/%m/%Y %H:%M')}"
        cf = u_conf.strftime("%d/%m/%Y %H:%M") if u_conf else "Sem conf."
        return f"Ab: {ab}\nCf: {cf}"

    elif field_key == "tipo":
        raw_tipo = occ.tipo_ocorrencia or ""
        return TIPO_LABELS.get(raw_tipo, raw_tipo.replace("_", " ") or "-")

    elif field_key == "especialidade":
        return occ.especialidade or "OUTRA"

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


def _compute_pdf_col_widths(fields: List[Dict[str, Any]], total_width: float) -> List[float]:
    weights = [_PDF_COL_WEIGHTS.get(f["key"], 1.1) for f in fields]
    weight_sum = sum(weights) or 1.0
    widths = [total_width * (w / weight_sum) for w in weights]
    min_w = 34.0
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


def generate_pdf_report(
    occurrences: List[Occurrence],
    selected_fields: List[str],
    header_title: str = "ATC Vision — Relatório de Confiabilidade",
    include_atc_comments: bool = True,
    grouping_field: str = "arvore_planta",
    tz_name: Optional[str] = None,
) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=24,
        rightMargin=24,
        topMargin=24,
        bottomMargin=24,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=19,
        textColor=colors.HexColor("#0f172a"),
    )
    meta_style = ParagraphStyle(
        "ReportMeta",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor("#475569"),
    )
    kpi_style = ParagraphStyle(
        "ReportKpi",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#0f172a"),
    )
    cell_style = ParagraphStyle(
        "ReportCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7.5,
        leading=9.5,
        textColor=colors.HexColor("#1e293b"),
        wordWrap="CJK",
    )
    cell_bold_style = ParagraphStyle(
        "ReportCellBold",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=7.5,
        leading=9.5,
        textColor=colors.HexColor("#0f172a"),
    )
    group_style = ParagraphStyle(
        "ReportGroup",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#1e293b"),
    )

    story = []
    now_str = plant_now_naive(tz_name).strftime("%d/%m/%Y %H:%M")
    kpis = compute_report_kpis(list(occurrences))
    mttr_str = f"{kpis['mttr_min']} min" if kpis["mttr_min"] is not None else "-"
    hh_hours = round(kpis["hh_total_min"] / 60.0, 1)

    story.append(Paragraph(html.escape(_winansi_safe(header_title)), title_style))
    story.append(
        Paragraph(
            html.escape(
                _winansi_safe(
                    f"Gerado em: {now_str} | Total de Ocorrências: {kpis['total']} | Domínio: vision.fk.adm.br"
                )
            ),
            meta_style,
        )
    )
    story.append(Spacer(1, 6))

    # Executive KPI strip inside frame width
    available_width = max(doc.width - 14, 400.0)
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
    col_count = len(fields)
    col_widths = _compute_pdf_col_widths(fields, available_width)

    headers = [Paragraph(f"<b>{html.escape(_winansi_safe(f['label']))}</b>", cell_bold_style) for f in fields]
    table_data: List[List[Any]] = [headers]
    extra_styles: List[tuple] = []

    ordered = _order_occurrences(occurrences, grouping_field)
    has_grouping = bool(grouping_field and grouping_field not in ("nenhum", "none"))
    current_group: Optional[str] = None

    for occ in ordered:
        if has_grouping:
            g_key = get_grouping_key(occ, grouping_field)
            if g_key != current_group:
                current_group = g_key
                grp_row_idx = len(table_data)
                grp_label = html.escape(_winansi_safe(f"Grupo: {current_group}"))
                grp_row: List[Any] = [Paragraph(f"<b>{grp_label}</b>", group_style)] + [""] * (col_count - 1)
                table_data.append(grp_row)
                if col_count > 1:
                    extra_styles.append(("SPAN", (0, grp_row_idx), (col_count - 1, grp_row_idx)))
                extra_styles.append(("BACKGROUND", (0, grp_row_idx), (-1, grp_row_idx), colors.HexColor("#e2e8f0")))

        row = []
        for f in fields:
            val = _winansi_safe(format_cell_value(occ, f["key"], include_comments=include_atc_comments))
            esc_val = html.escape(val).replace("\n", "<br/>")
            if f["key"] == "pane" and occ.teve_pane:
                p_text = f"<font color='#dc2626'><b>{esc_val}</b></font>"
            elif f["key"] == "jump" and occ.tem_jump_force:
                p_text = f"<font color='#d97706'><b>{esc_val}</b></font>"
            else:
                p_text = esc_val
            row.append(Paragraph(p_text, cell_style))
        table_data.append(row)

    t = Table(
        table_data,
        colWidths=col_widths,
        repeatRows=1,
        splitByRow=1,
        splitInRow=1,
    )
    base_styles = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    t.setStyle(TableStyle(base_styles + extra_styles))
    story.append(t)

    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()


def generate_excel_report(
    occurrences: List[Occurrence],
    selected_fields: List[str],
    header_title: str = "ATC Vision — Relatório de Confiabilidade",
    include_atc_comments: bool = True,
    grouping_field: Optional[str] = None,
    tz_name: Optional[str] = None,
) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ocorrências"

    fields = _resolve_fields(selected_fields)
    now_str = plant_now_naive(tz_name).strftime("%d/%m/%Y %H:%M")
    kpis = compute_report_kpis(list(occurrences))
    mttr_str = f"{kpis['mttr_min']} min" if kpis["mttr_min"] is not None else "-"

    # Row 1: Title banner
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(fields))
    title_text = sanitize_excel_cell(f"{header_title} (Gerado: {now_str})")
    title_cell = ws.cell(row=1, column=1, value=title_text)
    title_cell.font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    title_cell.fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30

    # Row 2: Executive KPI summary banner
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(fields))
    kpi_text = sanitize_excel_cell(
        f"Total: {kpis['total']} | Panes: {kpis['pane_count']} ({int(round(kpis['pane_total_min']))} min) | "
        f"MTTR: {mttr_str} | Jumps: {kpis['jump_count']} ({kpis['jump_pendentes']} pendentes) | "
        f"Relevantes: {kpis['relevant_count']} | Reunião: {kpis['meeting_count']} | HH Total: {kpis['hh_total_min']} min"
    )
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

    for col_idx, f in enumerate(fields, 1):
        cell = ws.cell(row=header_row, column=col_idx, value=f["label"])
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border
    ws.row_dimensions[header_row].height = 24

    # Data Rows
    pane_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    jump_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")

    ordered = _order_occurrences(occurrences, grouping_field)

    for row_idx, occ in enumerate(ordered, header_row + 1):
        for col_idx, f in enumerate(fields, 1):
            val = format_cell_value(occ, f["key"], include_comments=include_atc_comments)
            safe_val = sanitize_excel_cell(val)
            cell = ws.cell(row=row_idx, column=col_idx, value=safe_val)
            cell.font = Font(name="Calibri", size=9)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = thin_border

            if f["key"] == "pane" and occ.teve_pane:
                cell.fill = pane_fill
                cell.font = Font(name="Calibri", size=9, bold=True, color="B91C1C")
            elif f["key"] == "jump" and occ.tem_jump_force:
                cell.fill = jump_fill
                cell.font = Font(name="Calibri", size=9, bold=True, color="B45309")

    # Auto-adjust column widths skipping merged banner rows 1..2
    for col_idx in range(1, len(fields) + 1):
        max_len = 0
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        for r_idx in range(header_row, header_row + len(ordered) + 1):
            val = ws.cell(row=r_idx, column=col_idx).value
            for line in str(val or "").split("\n"):
                max_len = max(max_len, len(line))
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 14), 55)

    # Enable autofilter on header row
    ws.auto_filter.ref = f"A{header_row}:{openpyxl.utils.get_column_letter(len(fields))}{header_row + len(ordered)}"

    # Second sheet with structured KPIs
    ws_kpi = wb.create_sheet(title="Resumo KPIs")
    kpi_rows = [
        ("Indicador", "Valor"),
        ("Título do Relatório", sanitize_excel_cell(header_title)),
        ("Gerado em", now_str),
        ("Total de Ocorrências", kpis["total"]),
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
) -> str:
    fields = _resolve_fields(selected_fields)

    output = io.StringIO()
    if include_bom:
        output.write("\ufeff")
    writer = csv.writer(output, delimiter=";", quoting=csv.QUOTE_MINIMAL)

    ordered = _order_occurrences(occurrences, grouping_field)

    writer.writerow([f["label"] for f in fields])
    for occ in ordered:
        row = [
            str(sanitize_excel_cell(format_cell_value(occ, f["key"], include_comments=include_atc_comments))).replace("\n", " | ")
            for f in fields
        ]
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
) -> str:
    now_str = plant_now_naive(tz_name).strftime("%d/%m/%Y %H:%M")
    kpis = compute_report_kpis(list(occurrences))
    mttr_str = f"{kpis['mttr_min']} min" if kpis["mttr_min"] is not None else "-"
    b = "**" if is_markdown else "*"

    if is_markdown:
        lines = [
            f"# {header_title}",
            "",
            f"- **Emissão:** {now_str} | **Total:** {kpis['total']} ocorrências",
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
            f"🗓️ *Emissão:* {now_str} | *Total:* {kpis['total']} ocorrências",
            "",
            f"🚨 *Panes Operacionais:* {kpis['pane_count']} ({int(round(kpis['pane_total_min']))} min | MTTR: {mttr_str})",
            f"⚠️ *Jumps / Forces:* {kpis['jump_count']} ({kpis['jump_pendentes']} pendentes)",
            f"⭐ *Foco ATC:* {kpis['relevant_count']} relevantes | {kpis['meeting_count']} em pauta | ⏱️ *HH:* {kpis['hh_total_min']} min",
            "──────────────────────────────",
        ]

    ordered = _order_occurrences(occurrences, grouping_field)
    has_grouping = bool(grouping_field and grouping_field not in ("nenhum", "none"))
    use_selected = bool(selected_fields)
    fields = _resolve_fields(selected_fields) if use_selected else []

    current_group = None
    for idx, occ in enumerate(ordered, 1):
        if has_grouping:
            g_key = get_grouping_key(occ, grouping_field)
            if g_key != current_group:
                current_group = g_key
                if is_markdown:
                    lines.append(f"### Grupo: {current_group}")
                    lines.append("")
                else:
                    lines.append(f"📁 *Grupo: {current_group}*")
                    lines.append("──────────────────────────────")

        pf = occ.posicao_funcional or "Área Geral"
        icons = []
        if occ.teve_pane:
            icons.append(f"PANE ({int(round(_effective_pane_minutes(occ)))}m)" if is_markdown else f"🛑 PANE ({int(round(_effective_pane_minutes(occ)))}m)")
        if occ.tem_jump_force:
            jst = occ.jump_status or "PENDENTE"
            icons.append(f"JUMP [{jst}]" if is_markdown else f"⚠️ JUMP [{jst}]")
        if getattr(occ, "flag_destaque_reuniao", False):
            icons.append("REUNIÃO" if is_markdown else "📌 REUNIÃO")
        if occ.flag_relevante:
            icons.append("RELEVANTE" if is_markdown else "⭐ RELEVANTE")
        if occ.flag_analisar:
            icons.append("ANALISAR" if is_markdown else "🔍 ANALISAR")

        icon_header = f" [{' | '.join(icons)}]" if icons else ""

        if is_markdown:
            lines.append(f"#### {idx}. {pf}{icon_header}")
        else:
            lines.append(f"*{idx}. {pf}*{icon_header}")

        if use_selected:
            for f in fields:
                val = format_cell_value(occ, f["key"], include_comments=include_atc_comments)
                single_line = val.replace("\n", " | ")
                lines.append(f"- {b}{f['label']}:{b} {single_line}" if is_markdown else f"   • *{f['label']}:* {single_line}")
        else:
            lines.append(
                f"- {b}Ordem:{b} {occ.numero_ordem or '-'} | {b}Nota:{b} {occ.numero_nota or '-'}"
                if is_markdown
                else f"   • *Ordem:* {occ.numero_ordem or '-'} | *Nota:* {occ.numero_nota or '-'}"
            )
            lines.append(
                f"- {b}Título:{b} {occ.titulo or '-'}"
                if is_markdown
                else f"   • *Título:* {occ.titulo or '-'}"
            )
            desc_pf = (occ.descricao_posicao_funcional or occ.descricao_curta_objeto or "").strip()
            if desc_pf:
                lines.append(
                    f"- {b}Local:{b} {desc_pf}"
                    if is_markdown
                    else f"   • *Local:* {desc_pf}"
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
) -> str:
    fields = _resolve_fields(selected_fields)
    now_str = plant_now_naive(tz_name).strftime("%d/%m/%Y %H:%M")
    kpis = compute_report_kpis(list(occurrences))
    mttr_str = f"{kpis['mttr_min']} min" if kpis["mttr_min"] is not None else "-"
    ordered = _order_occurrences(occurrences, grouping_field)
    has_grouping = bool(grouping_field and grouping_field not in ("nenhum", "none"))

    th_html = "".join(f"<th>{html.escape(f['label'])}</th>" for f in fields)
    rows_html: List[str] = []
    current_group: Optional[str] = None

    for occ in ordered:
        if has_grouping:
            g_key = get_grouping_key(occ, grouping_field)
            if g_key != current_group:
                current_group = g_key
                rows_html.append(
                    f'<tr class="group-row"><td colspan="{len(fields)}">Grupo: {html.escape(current_group)}</td></tr>'
                )
        cells: List[str] = []
        for f in fields:
            val = format_cell_value(occ, f["key"], include_comments=include_atc_comments)
            esc_val = html.escape(val).replace("\n", "<br>")
            cls = ""
            if f["key"] == "pane" and occ.teve_pane:
                cls = ' class="pane-cell"'
            elif f["key"] == "jump" and occ.tem_jump_force:
                cls = ' class="jump-cell"'
            cells.append(f"<td{cls}>{esc_val}</td>")
        rows_html.append(f"<tr>{''.join(cells)}</tr>")

    body_rows = "\n".join(rows_html) if rows_html else (
        f'<tr><td colspan="{len(fields)}" class="empty">Nenhuma ocorrência encontrada para os filtros selecionados.</td></tr>'
    )

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<title>{html.escape(header_title)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; margin: 24px; background: #fff; }}
  h1 {{ font-size: 20px; margin: 0 0 4px 0; }}
  .meta {{ font-size: 12px; color: #64748b; margin-bottom: 14px; }}
  .kpis {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 16px; }}
  .kpi {{ background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; padding: 8px 12px; font-size: 12px; }}
  .kpi b {{ color: #0f172a; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #1e293b; color: #fff; font-weight: 600; }}
  tr.group-row td {{ background: #e2e8f0; font-weight: 700; color: #1e293b; }}
  td.pane-cell {{ background: #fee2e2; color: #b91c1c; font-weight: 700; }}
  td.jump-cell {{ background: #fef3c7; color: #b45309; font-weight: 700; }}
  td.empty {{ text-align: center; color: #64748b; padding: 20px; }}
  @media print {{ body {{ margin: 8mm; }} }}
</style>
</head>
<body>
  <h1>{html.escape(header_title)}</h1>
  <div class="meta">Gerado em: {now_str} | Total de Ocorrências: {kpis['total']} | Domínio: vision.fk.adm.br</div>
  <div class="kpis">
    <div class="kpi"><b>Total:</b> {kpis['total']}</div>
    <div class="kpi"><b>Panes:</b> {kpis['pane_count']} ({int(round(kpis['pane_total_min']))} min)</div>
    <div class="kpi"><b>MTTR:</b> {mttr_str}</div>
    <div class="kpi"><b>Jumps:</b> {kpis['jump_count']} ({kpis['jump_pendentes']} pendentes)</div>
    <div class="kpi"><b>Relevantes:</b> {kpis['relevant_count']} | <b>Reunião:</b> {kpis['meeting_count']}</div>
    <div class="kpi"><b>HH Total:</b> {kpis['hh_total_min']} min</div>
  </div>
  <table>
    <thead><tr>{th_html}</tr></thead>
    <tbody>
      {body_rows}
    </tbody>
  </table>
</body>
</html>"""


def generate_json_report(
    occurrences: List[Occurrence],
    selected_fields: List[str],
    header_title: str = "ATC Vision — Relatório de Confiabilidade",
    include_atc_comments: bool = True,
    grouping_field: Optional[str] = None,
    tz_name: Optional[str] = None,
) -> str:
    fields = _resolve_fields(selected_fields)
    now_str = plant_now_naive(tz_name).isoformat()
    kpis = compute_report_kpis(list(occurrences))
    ordered = _order_occurrences(occurrences, grouping_field)

    items = []
    for occ in ordered:
        rendered = {
            f["key"]: format_cell_value(occ, f["key"], include_comments=include_atc_comments)
            for f in fields
        }
        items.append(
            {
                "id": occ.id,
                "unique_sap_key": occ.unique_sap_key,
                "numero_nota": occ.numero_nota,
                "numero_ordem": occ.numero_ordem,
                "tipo_ocorrencia": occ.tipo_ocorrencia,
                "titulo": occ.titulo,
                "especialidade": occ.especialidade,
                "arvore_planta": occ.arvore_planta or arvore_from_fl(occ.posicao_funcional),
                "posicao_funcional": occ.posicao_funcional,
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
                "group": get_grouping_key(occ, grouping_field) if grouping_field else "",
                "rendered_fields": rendered,
            }
        )

    payload = {
        "header_title": header_title,
        "generated_at": now_str,
        "count": len(items),
        "grouping_field": grouping_field,
        "kpis": kpis,
        "fields": [{"key": f["key"], "label": f["label"]} for f in fields],
        "items": items,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
