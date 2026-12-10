from __future__ import annotations

from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.db.models import FunctionalLocation, Occurrence, ReportTemplate, User
from app.db.session import get_db
from app.schemas.report import (
    GenerateReportRequest,
    ReportFieldOut,
    ReportTemplateCreate,
    ReportTemplateOut,
    ReportTemplateUpdate,
    TextReportResponse,
)
from app.services.occurrence_service import (
    apply_occurrence_filters,
    apply_occurrence_sorting,
    get_system_settings,
)
from app.services.operational_unit_service import load_unit_maps
from app.services.report_generator import (
    FIELD_DEFINITIONS,
    generate_csv_report,
    generate_excel_report,
    generate_html_report,
    generate_json_report,
    generate_pdf_report,
    generate_whatsapp_teams_report,
)

router = APIRouter()


@router.get("/report-fields", response_model=List[ReportFieldOut])
async def get_report_fields(current_user: User = Depends(get_current_user)):
    return [ReportFieldOut(**f) for f in FIELD_DEFINITIONS]


@router.get("/report-templates", response_model=List[ReportTemplateOut])
async def list_report_templates(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    res = await db.execute(select(ReportTemplate).order_by(ReportTemplate.name.asc()))
    templates = res.scalars().all()
    return [ReportTemplateOut.model_validate(t) for t in templates]


@router.post("/report-templates", response_model=ReportTemplateOut, status_code=status.HTTP_201_CREATED)
async def create_report_template(
    payload: ReportTemplateCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    template = ReportTemplate(
        name=payload.name.strip(),
        description=payload.description.strip(),
        selected_fields=payload.selected_fields,
        grouping_field=payload.grouping_field,
        include_atc_comments=payload.include_atc_comments,
        header_title=payload.header_title.strip(),
        export_format_default=payload.export_format_default,
        orientation=payload.orientation,
        page_break_per_group=payload.page_break_per_group,
        layout_mode=payload.layout_mode,
        show_kpis=payload.show_kpis,
        hide_empty_fields=payload.hide_empty_fields,
    )
    db.add(template)
    await db.commit()
    await db.refresh(template)
    return ReportTemplateOut.model_validate(template)


@router.put("/report-templates/{template_id}", response_model=ReportTemplateOut)
async def update_report_template(
    template_id: str,
    payload: ReportTemplateUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    res = await db.execute(select(ReportTemplate).where(ReportTemplate.id == template_id))
    template = res.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template de relatório não encontrado")

    if payload.name is not None:
        template.name = payload.name.strip()
    if payload.description is not None:
        template.description = payload.description.strip()
    if payload.selected_fields is not None:
        template.selected_fields = payload.selected_fields
    if payload.grouping_field is not None:
        template.grouping_field = payload.grouping_field
    if payload.include_atc_comments is not None:
        template.include_atc_comments = payload.include_atc_comments
    if payload.header_title is not None:
        template.header_title = payload.header_title.strip()
    if payload.export_format_default is not None:
        template.export_format_default = payload.export_format_default
    if payload.orientation is not None:
        template.orientation = payload.orientation
    if payload.page_break_per_group is not None:
        template.page_break_per_group = payload.page_break_per_group
    if payload.layout_mode is not None:
        template.layout_mode = payload.layout_mode
    if payload.show_kpis is not None:
        template.show_kpis = payload.show_kpis
    if payload.hide_empty_fields is not None:
        template.hide_empty_fields = payload.hide_empty_fields

    await db.commit()
    await db.refresh(template)
    return ReportTemplateOut.model_validate(template)


@router.delete("/report-templates/{template_id}")
async def delete_report_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    res = await db.execute(select(ReportTemplate).where(ReportTemplate.id == template_id))
    template = res.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template de relatório não encontrado")

    await db.delete(template)
    await db.commit()
    return {"ok": True, "message": "Template de relatório excluído"}


@router.post("/reports/generate")
async def generate_report(
    req: GenerateReportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Fetch template if provided
    selected_fields = req.selected_fields
    grouping = req.grouping_field or "arvore_planta"
    include_comments = req.include_atc_comments if req.include_atc_comments is not None else True
    header_title = req.header_title or "ATC Vision — Relatório de Confiabilidade"
    export_format = req.format.lower()
    orientation = req.orientation
    page_break_per_group = req.page_break_per_group
    layout_mode = req.layout_mode
    show_kpis = req.show_kpis
    hide_empty_fields = req.hide_empty_fields

    if req.template_id:
        t_res = await db.execute(select(ReportTemplate).where(ReportTemplate.id == req.template_id))
        tmpl = t_res.scalar_one_or_none()
        if tmpl:
            selected_fields = selected_fields or tmpl.selected_fields
            if not req.grouping_field and tmpl.grouping_field:
                grouping = tmpl.grouping_field
            if req.include_atc_comments is None and tmpl.include_atc_comments is not None:
                include_comments = tmpl.include_atc_comments
            header_title = req.header_title or tmpl.header_title
            if orientation is None:
                orientation = tmpl.orientation
            if page_break_per_group is None:
                page_break_per_group = tmpl.page_break_per_group
            if layout_mode is None:
                layout_mode = tmpl.layout_mode
            if show_kpis is None:
                show_kpis = tmpl.show_kpis
            if hide_empty_fields is None:
                hide_empty_fields = tmpl.hide_empty_fields

    resolved_orientation = orientation or "landscape"
    resolved_page_break = bool(page_break_per_group) if page_break_per_group is not None else False
    resolved_layout_mode = layout_mode or "auto"
    resolved_show_kpis = True if show_kpis is None else bool(show_kpis)
    resolved_hide_empty = bool(hide_empty_fields) if hide_empty_fields is not None else False

    if not selected_fields:
        selected_fields = [f["key"] for f in FIELD_DEFINITIONS if f["default"]]

    # Fetch occurrences
    base_query = select(Occurrence).options(
        selectinload(Occurrence.confirmations),
        selectinload(Occurrence.comments),
        selectinload(Occurrence.mappings),
    )

    if req.occurrence_ids:
        query = base_query.where(Occurrence.id.in_(req.occurrence_ids))
        sort_key = str((req.filters or {}).get("sort") or "abertura_desc")
    else:
        filters = dict(req.filters or {})
        sort_key = str(filters.pop("sort", None) or "abertura_desc")
        # Scope filtering
        if req.scope == "relevant_or_analyze":
            filters["only_relevant"] = False
            filters["only_analyze"] = False
            # Will be filtered via query or-statement
            base_query = base_query.where((Occurrence.flag_relevante.is_(True)) | (Occurrence.flag_analisar.is_(True)))
        elif req.scope == "relevant":
            filters["only_relevant"] = True
        elif req.scope == "analyze":
            filters["only_analyze"] = True
        elif req.scope == "meeting":
            filters["only_meeting"] = True

        query = await apply_occurrence_filters(base_query, filters, db)

    query = apply_occurrence_sorting(query, sort_key)
    res = await db.execute(query)
    occurrences = res.scalars().all()

    sys_settings = await get_system_settings(db)
    tz_name = sys_settings.get("timezone")
    area_order_map, area_label_map, _ = await load_unit_maps(db)

    brand_config = {
        "system_name": (req.system_name if req.system_name is not None else sys_settings.get("report_system_name"))
        or "ATC Vision",
        "company_name": (req.company_name if req.company_name is not None else sys_settings.get("report_company_name"))
        or "Confiabilidade & Auditoria SAP PM",
        "department": (req.department if req.department is not None else sys_settings.get("report_department")) or "",
        "author_name": (
            req.author_name if req.author_name is not None else sys_settings.get("report_author_default")
        )
        or (current_user.name or ""),
        "logo_data_url": sys_settings.get("report_logo_data_url") if req.include_logo else None,
    }

    fl_codes = {
        (o.posicao_funcional or "").strip().upper()
        for o in occurrences
        if getattr(o, "posicao_funcional", None)
    }
    fl_desc_map: Dict[str, str] = {}
    if fl_codes:
        fl_res = await db.execute(
            select(
                FunctionalLocation.full_code,
                FunctionalLocation.custom_label,
                FunctionalLocation.description,
            ).where(FunctionalLocation.full_code.in_(fl_codes))
        )
        for full_code, custom_lbl, desc in fl_res.all():
            best = (custom_lbl or desc or "").strip()
            if best:
                fl_desc_map[full_code.strip().upper()] = best

    filename_prefix = "relatorio_atc_vision"
    disposition = "inline" if req.preview else "attachment"

    if export_format == "pdf":
        pdf_bytes = generate_pdf_report(
            occurrences=occurrences,
            selected_fields=selected_fields,
            header_title=header_title,
            include_atc_comments=include_comments,
            grouping_field=grouping,
            tz_name=tz_name,
            sort_key=sort_key,
            area_order_map=area_order_map,
            area_label_map=area_label_map,
            orientation=resolved_orientation,
            page_break_per_group=resolved_page_break,
            layout_mode=resolved_layout_mode,
            show_kpis=resolved_show_kpis,
            hide_empty_fields=resolved_hide_empty,
            subtitle=req.subtitle,
            fl_desc_map=fl_desc_map,
            brand_config=brand_config,
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'{disposition}; filename="{filename_prefix}.pdf"'},
        )

    elif export_format == "xlsx":
        xlsx_bytes = generate_excel_report(
            occurrences=occurrences,
            selected_fields=selected_fields,
            header_title=header_title,
            include_atc_comments=include_comments,
            grouping_field=grouping,
            tz_name=tz_name,
            sort_key=sort_key,
            area_order_map=area_order_map,
            area_label_map=area_label_map,
            orientation=resolved_orientation,
            show_kpis=resolved_show_kpis,
            subtitle=req.subtitle,
            fl_desc_map=fl_desc_map,
            brand_config=brand_config,
        )
        return Response(
            content=xlsx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename_prefix}.xlsx"'},
        )

    elif export_format == "csv":
        csv_text = generate_csv_report(
            occurrences=occurrences,
            selected_fields=selected_fields,
            include_atc_comments=include_comments,
            grouping_field=grouping,
            include_bom=True,
            sort_key=sort_key,
            area_order_map=area_order_map,
            area_label_map=area_label_map,
            fl_desc_map=fl_desc_map,
        )
        return Response(
            content=csv_text.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename_prefix}.csv"'},
        )

    elif export_format == "html":
        html_text = generate_html_report(
            occurrences=occurrences,
            selected_fields=selected_fields,
            header_title=header_title,
            include_atc_comments=include_comments,
            grouping_field=grouping,
            tz_name=tz_name,
            sort_key=sort_key,
            area_order_map=area_order_map,
            area_label_map=area_label_map,
            orientation=resolved_orientation,
            page_break_per_group=resolved_page_break,
            layout_mode=resolved_layout_mode,
            show_kpis=resolved_show_kpis,
            hide_empty_fields=resolved_hide_empty,
            subtitle=req.subtitle,
            fl_desc_map=fl_desc_map,
            brand_config=brand_config,
        )
        return Response(
            content=html_text.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": f'{disposition}; filename="{filename_prefix}.html"'},
        )

    elif export_format == "json":
        json_text = generate_json_report(
            occurrences=occurrences,
            selected_fields=selected_fields,
            header_title=header_title,
            include_atc_comments=include_comments,
            grouping_field=grouping,
            tz_name=tz_name,
            sort_key=sort_key,
            area_order_map=area_order_map,
            area_label_map=area_label_map,
            fl_desc_map=fl_desc_map,
            brand_config=brand_config,
        )
        return Response(
            content=json_text.encode("utf-8"),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename_prefix}.json"'},
        )

    elif export_format in ("whatsapp", "markdown"):
        explicit_fields = selected_fields if (req.selected_fields or req.template_id) else None
        text = generate_whatsapp_teams_report(
            occurrences=occurrences,
            header_title=header_title,
            include_atc_comments=include_comments,
            grouping_field=grouping,
            selected_fields=explicit_fields,
            is_markdown=(export_format == "markdown"),
            tz_name=tz_name,
            sort_key=sort_key,
            area_order_map=area_order_map,
            area_label_map=area_label_map,
            fl_desc_map=fl_desc_map,
            brand_config=brand_config,
        )
        return TextReportResponse(text=text, count=len(occurrences))

    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Formato de exportação '{export_format}' não suportado. "
                "Utilize pdf, xlsx, csv, html, json, whatsapp ou markdown."
            ),
        )
