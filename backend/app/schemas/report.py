from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel

ReportOrientation = Literal["portrait", "landscape"]
ReportLayoutMode = Literal["auto", "cards", "table"]


class ReportTemplateOut(BaseModel):
    id: str
    name: str
    description: str
    selected_fields: List[str]
    grouping_field: str
    include_atc_comments: bool
    header_title: str
    export_format_default: str
    orientation: str = "landscape"
    page_break_per_group: bool = False
    layout_mode: str = "auto"
    show_kpis: bool = True
    hide_empty_fields: bool = False

    model_config = {"from_attributes": True}


class ReportTemplateCreate(BaseModel):
    name: str
    description: str = ""
    selected_fields: List[str] = []
    grouping_field: str = "arvore_planta"
    include_atc_comments: bool = True
    header_title: str = "ATC Vision — Relatório de Confiabilidade"
    export_format_default: str = "pdf"
    orientation: ReportOrientation = "landscape"
    page_break_per_group: bool = False
    layout_mode: ReportLayoutMode = "auto"
    show_kpis: bool = True
    hide_empty_fields: bool = False


class ReportTemplateUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    selected_fields: Optional[List[str]] = None
    grouping_field: Optional[str] = None
    include_atc_comments: Optional[bool] = None
    header_title: Optional[str] = None
    export_format_default: Optional[str] = None
    orientation: Optional[ReportOrientation] = None
    page_break_per_group: Optional[bool] = None
    layout_mode: Optional[ReportLayoutMode] = None
    show_kpis: Optional[bool] = None
    hide_empty_fields: Optional[bool] = None


class ReportFieldOut(BaseModel):
    key: str
    label: str
    default: bool = False


class GenerateReportRequest(BaseModel):
    template_id: Optional[str] = None
    selected_fields: Optional[List[str]] = None
    grouping_field: Optional[str] = None
    include_atc_comments: Optional[bool] = None
    header_title: Optional[str] = None
    subtitle: Optional[str] = None
    system_name: Optional[str] = None
    company_name: Optional[str] = None
    department: Optional[str] = None
    author_name: Optional[str] = None
    include_logo: bool = True
    orientation: Optional[ReportOrientation] = None
    page_break_per_group: Optional[bool] = None
    layout_mode: Optional[ReportLayoutMode] = None
    show_kpis: Optional[bool] = None
    hide_empty_fields: Optional[bool] = None
    format: str = "pdf"  # pdf | xlsx | csv | html | json | whatsapp | markdown
    scope: str = "all"  # relevant_or_analyze | relevant | analyze | meeting | all
    filters: Dict[str, Any] = {}
    occurrence_ids: Optional[List[str]] = None
    preview: bool = False


class TextReportResponse(BaseModel):
    text: str
    count: int
