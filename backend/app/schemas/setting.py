from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator, model_validator


_LOGO_DATA_URL_RE = re.compile(r"^data:image/(?:png|jpeg|jpg);base64,[A-Za-z0-9+/=\s]+$", re.I)


class SettingsPayload(BaseModel):
    daily_cutoff_start: str = "06:00"
    daily_cutoff_end: str = "06:00"
    default_home: str = "daily"
    timezone: str = "America/Sao_Paulo"
    watch_folder_enabled: bool = True
    watch_folder_path: str = "/opt/atc-vision/data/inbox"
    ocr_enabled: bool = True
    ocr_min_chars_per_page: int = 40
    bad_actor_default_days: int = 7
    storage_quota_mb: Optional[int] = Field(default=None, ge=1, le=10485760)
    storage_warning_pct: int = Field(default=75, ge=1, le=99)
    storage_critical_pct: int = Field(default=90, ge=2, le=100)
    report_system_name: str = Field(default="ATC Vision", max_length=120)
    report_company_name: str = Field(default="Confiabilidade & Auditoria SAP PM", max_length=160)
    report_department: str = Field(default="", max_length=120)
    report_author_default: str = Field(default="", max_length=120)
    report_logo_data_url: Optional[str] = None
    specialty_rules: Dict[str, List[str]] = {
        "ELETRICA": ["STGEET", "ELET", "AUTOM", "058/AT00"],
        "MECANICA": ["STGEMT", "MEC", "184/AT00", "068/AT00"],
    }

    @field_validator("report_logo_data_url")
    @classmethod
    def validate_report_logo_data_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        s = v.strip()
        if not s:
            return None
        if len(s) > 700_000:
            raise ValueError("A logomarca excede o tamanho máximo permitido (700.000 caracteres base64).")
        if not _LOGO_DATA_URL_RE.match(s):
            raise ValueError("Logomarca inválida: envie uma imagem PNG ou JPEG em data URL base64.")
        return s

    @model_validator(mode="after")
    def validate_storage_thresholds(self) -> "SettingsPayload":
        if self.storage_critical_pct <= self.storage_warning_pct:
            raise ValueError("O limiar crítico de armazenamento deve ser maior que o limiar de alerta.")
        return self


class ApiTokenOut(BaseModel):
    id: str
    name: str
    prefix: str
    created_at: datetime
    last_used_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class ApiTokenCreate(BaseModel):
    name: str


class ApiTokenCreatedOut(BaseModel):
    token: str
    item: ApiTokenOut


class WebhookOut(BaseModel):
    id: str
    name: str
    target_url: str
    events: List[str]
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class WebhookCreate(BaseModel):
    name: str
    target_url: str
    events: List[str] = ["document.ingested"]
    is_active: bool = True


class WebhookUpdate(BaseModel):
    name: Optional[str] = None
    target_url: Optional[str] = None
    events: Optional[List[str]] = None
    is_active: Optional[bool] = None


class DailyWindowOut(BaseModel):
    start: str
    end: str
    label: str


class FacetsOut(BaseModel):
    planning_groups: List[str] = []
    arvores: List[str] = []
    turnos: List[str] = []
    reportado_por: List[Dict[str, str]] = []
    tipos: List[str] = []
    tags: List[str] = []
