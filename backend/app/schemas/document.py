from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel


class PageSize(BaseModel):
    w: float
    h: float


class PdfDocumentOut(BaseModel):
    id: str
    filename: str
    file_hash_sha256: str
    report_period_start: Optional[datetime] = None
    report_period_end: Optional[datetime] = None
    emitted_at: Optional[datetime] = None
    page_count: int
    ocr_applied: bool
    ingestion_source: str
    created_at: datetime
    occurrence_count: int = 0
    file_size_bytes: int = 0
    has_binary: bool = True
    parse_warnings: List[str] = []
    page_sizes: List[PageSize] = []

    model_config = {"from_attributes": True}


class ConflictExistingDocOut(BaseModel):
    document_id: str
    filename: str
    uploaded_at: Optional[datetime] = None
    report_period_start: Optional[datetime] = None
    report_period_end: Optional[datetime] = None
    occurrences_count: int = 0
    file_size_bytes: int = 0


class ConflictFieldChangeOut(BaseModel):
    field: str
    label: str
    old_value: Optional[str] = None
    new_value: Optional[str] = None


class ConflictChangedItemOut(BaseModel):
    unique_sap_key: str
    numero_nota: Optional[str] = None
    numero_ordem: Optional[str] = None
    titulo: Optional[str] = None
    changed_fields: List[ConflictFieldChangeOut] = []


class ConflictDiffOut(BaseModel):
    added_count: int = 0
    changed_count: int = 0
    unchanged_count: int = 0
    only_in_old_count: int = 0
    added_samples: List[str] = []
    only_in_old_samples: List[str] = []
    changed_items: List[ConflictChangedItemOut] = []


class ConflictNewSummaryOut(BaseModel):
    filename: str
    file_size_bytes: int = 0
    report_period_start: Optional[datetime] = None
    report_period_end: Optional[datetime] = None
    occurrences_extracted: int = 0
    ocr_applied: bool = False
    sample_keys: List[str] = []


class DocumentConflictOut(BaseModel):
    pending_id: str
    reasons: List[str] = []
    existing_documents: List[ConflictExistingDocOut] = []
    new_summary: ConflictNewSummaryOut
    diff_summary: ConflictDiffOut


class UploadResultItem(BaseModel):
    filename: str
    status: str  # created | duplicate | conflict | discarded | error
    document: Optional[PdfDocumentOut] = None
    occurrences_created: int = 0
    occurrences_updated: int = 0
    occurrences_extracted: int = 0
    alert_level: str = "none"  # none | info | warning | error
    alert_codes: List[str] = []
    alerts: List[str] = []
    parse_warnings: List[str] = []
    ocr_applied: bool = False
    duplicate_of: Optional[ConflictExistingDocOut] = None
    conflict: Optional[DocumentConflictOut] = None
    error: Optional[str] = None


class ResolveConflictRequest(BaseModel):
    pending_id: str
    decision: Literal["keep_old", "keep_new", "merge"]


class UploadResult(BaseModel):
    results: List[UploadResultItem]


class DocumentStatsOut(BaseModel):
    total_documents: int
    total_storage_bytes: int
    total_purged_documents: int
    total_occurrences: int
    oldest_report_date: Optional[datetime] = None
    newest_report_date: Optional[datetime] = None
    original_storage_bytes: int = 0
    ocr_storage_bytes: int = 0
    total_with_binary_documents: int = 0
    database_size_bytes: Optional[int] = None
    disk_total_bytes: Optional[int] = None
    disk_used_bytes: Optional[int] = None
    disk_free_bytes: Optional[int] = None
    disk_readable: bool = False
    storage_quota_mb: Optional[int] = None
    storage_warning_pct: int = 75
    storage_critical_pct: int = 90
    effective_capacity_bytes: Optional[int] = None
    effective_used_bytes: int = 0
    effective_free_bytes: Optional[int] = None
    used_percent: Optional[float] = None
    capacity_source: str = "unknown"  # configured_quota | host_disk | unknown
    health_status: str = "unknown"    # ok | warning | critical | unknown
    diagnostic_message: Optional[str] = None


class DocumentCleanupRequest(BaseModel):
    document_ids: Optional[List[str]] = None
    older_than_days: Optional[int] = None
    before_date: Optional[str] = None
    action: str = "purge_binaries"  # "purge_binaries" | "delete_complete"
    delete_occurrences: bool = True
    confirmation_challenge: Optional[str] = None


class DocumentPreviewItem(BaseModel):
    id: str
    filename: str
    file_size_bytes: int
    occurrence_count: int
    has_binary: bool
    report_period_start: Optional[datetime] = None
    emitted_at: Optional[datetime] = None


class DocumentCleanupPreviewOut(BaseModel):
    documents_count: int
    total_bytes_to_free: int
    occurrences_affected: int
    documents: List[DocumentPreviewItem]


class DocumentCleanupResultOut(BaseModel):
    documents_affected: int
    bytes_freed: int
    occurrences_deleted: int
    occurrences_preserved: int
    message: str


class DocumentReprocessRequest(BaseModel):
    document_ids: Optional[List[str]] = None
    all_documents: bool = False


class DocumentReprocessItemOut(BaseModel):
    document_id: str
    filename: str
    status: str  # reprocessed | missing_file | error
    occurrences_extracted: int = 0
    created_count: int = 0
    updated_count: int = 0
    message: Optional[str] = None


class DocumentReprocessOut(BaseModel):
    total_requested: int
    reprocessed_count: int
    skipped_missing_count: int
    error_count: int
    total_created: int
    total_updated: int
    items: List[DocumentReprocessItemOut]


class DocumentCalendarDocItem(BaseModel):
    id: str
    filename: str
    has_binary: bool
    file_size_bytes: int = 0
    occurrence_count: int = 0
    page_count: int = 1
    report_period_start: Optional[datetime] = None
    emitted_at: Optional[datetime] = None


class DocumentCalendarDayOut(BaseModel):
    date: str
    occurrence_count: int = 0
    pdf_count: int = 0
    pdf_with_binary_count: int = 0
    pdf_purged_count: int = 0
    divergent_date_count: int = 0
    note: Optional[str] = None
    status: str  # complete | records_without_pdf | pdf_without_records | empty
    documents: List[DocumentCalendarDocItem] = []


class DocumentCalendarOut(BaseModel):
    year: int
    today: str
    available_years: List[int] = []
    days: List[DocumentCalendarDayOut] = []
    summary: Dict[str, int] = {}
