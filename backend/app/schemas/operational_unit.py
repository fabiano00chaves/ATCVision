from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class OperationalUnitRuleCreate(BaseModel):
    fl_pattern: str = Field(..., min_length=1, max_length=128)
    match_type: Literal["prefix", "exact"] = "prefix"
    priority: int = 0
    notes: Optional[str] = Field(None, max_length=255)

    @field_validator("fl_pattern")
    @classmethod
    def clean_pattern(cls, v: str) -> str:
        s = v.strip().upper()
        if not s:
            raise ValueError("O padrão da posição funcional não pode ser vazio.")
        return s

    @field_validator("notes")
    @classmethod
    def clean_notes(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        s = v.strip()
        return s or None


class OperationalUnitRuleBatchCreate(BaseModel):
    rules: List[OperationalUnitRuleCreate] = Field(..., min_length=1)


class OperationalUnitRuleOut(BaseModel):
    id: str
    operational_unit_id: str
    fl_pattern: str
    match_type: str
    priority: int
    notes: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OperationalUnitCreate(BaseModel):
    code: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=128)
    description: Optional[str] = Field(None, max_length=255)
    color: str = Field("#0ea5e9", max_length=16)
    sort_order: int = 0
    is_active: bool = True
    rules: Optional[List[OperationalUnitRuleCreate]] = None

    @field_validator("code")
    @classmethod
    def clean_code(cls, v: str) -> str:
        s = v.strip().upper()
        if not s:
            raise ValueError("O código da unidade operacional não pode ser vazio.")
        return s

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("O nome da unidade operacional não pode ser vazio.")
        return s


class OperationalUnitUpdate(BaseModel):
    code: Optional[str] = Field(None, min_length=1, max_length=32)
    name: Optional[str] = Field(None, min_length=1, max_length=128)
    description: Optional[str] = Field(None, max_length=255)
    color: Optional[str] = Field(None, max_length=16)
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None

    @field_validator("code")
    @classmethod
    def clean_code(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        s = v.strip().upper()
        if not s:
            raise ValueError("O código da unidade operacional não pode ser vazio.")
        return s

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        s = v.strip()
        if not s:
            raise ValueError("O nome da unidade operacional não pode ser vazio.")
        return s


class OperationalUnitOut(BaseModel):
    id: str
    code: str
    name: str
    description: Optional[str] = None
    color: str
    sort_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
    rules: List[OperationalUnitRuleOut] = []
    occurrence_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class OperationalUnitPreviewRequest(BaseModel):
    fl_pattern: str = Field(..., min_length=1, max_length=128)
    match_type: Literal["prefix", "exact"] = "prefix"
    exclude_unit_id: Optional[str] = None

    @field_validator("fl_pattern")
    @classmethod
    def clean_pattern(cls, v: str) -> str:
        s = v.strip().upper()
        if not s:
            raise ValueError("O padrão da posição funcional não pode ser vazio.")
        return s


class OperationalUnitConflict(BaseModel):
    unit_id: str
    unit_code: str
    unit_name: str
    rule_id: str
    fl_pattern: str
    match_type: str
    overlap_count: int
    resolution_note: str


class OperationalUnitPreviewResult(BaseModel):
    fl_pattern: str
    match_type: str
    matched_occurrences: int
    sample_positions: List[str] = []
    conflicts: List[OperationalUnitConflict] = []


class OperationalUnitSyncResult(BaseModel):
    ok: bool = True
    total_scanned: int
    assigned_count: int
    updated_count: int
    unassigned_count: int
    message: str
