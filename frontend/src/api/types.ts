// Types mirroring docs/API_CONTRACT.md (v1)

export type TipoOcorrencia = 'CORRETIVA' | 'NOTIFICACAO_GERAL' | 'PREVENTIVA_CONDICAO' | 'PREVENTIVA_TEMPO'
export type StatusATC =
  | 'NOVO'
  | 'EM_ANALISE'
  | 'AGUARDANDO_PARADA'
  | 'ENCAMINHADO_INSPECAO'
  | 'JUMP_ATIVO'
  | 'CONCLUIDO'
export type PrioridadeATC = 'BAIXA' | 'MEDIA' | 'ALTA' | 'CRITICA'
export type Especialidade = 'ELETRICA' | 'MECANICA' | 'OUTRA'
export type JumpStatus = 'PENDENTE' | 'RETIRADO' | null
export type IngestionSource = 'MANUAL_UPLOAD' | 'WATCH_FOLDER' | 'WEBHOOK_API'
export type Arvore = 'BOF1' | 'SLM1' | 'CCS0' | 'CCS1' | 'CCS2' | 'CCS3' | 'PCC1' | 'COM0'

export interface Paginated<T> {
  items: T[]
  total: number
}

// ---------- Auth ----------
export interface User {
  id: string
  email: string
  name: string
  is_admin: boolean
}

// ---------- Documents ----------
export interface PageSize {
  w: number
  h: number
}

export interface PdfDocument {
  id: string
  filename: string
  file_hash_sha256: string
  report_period_start: string | null
  report_period_end: string | null
  emitted_at: string | null
  page_count: number
  ocr_applied: boolean
  ingestion_source: IngestionSource
  created_at: string
  occurrence_count: number
  file_size_bytes: number
  has_binary: boolean
  parse_warnings: string[]
  page_sizes: PageSize[]
}

export type StorageCapacitySource = 'configured_quota' | 'host_disk' | 'unknown'
export type StorageHealthStatus = 'ok' | 'warning' | 'critical' | 'unknown'

export interface DocumentStats {
  total_documents: number
  total_storage_bytes: number
  total_purged_documents: number
  total_occurrences: number
  oldest_report_date: string | null
  newest_report_date: string | null
  original_storage_bytes?: number
  ocr_storage_bytes?: number
  total_with_binary_documents?: number
  database_size_bytes?: number | null
  disk_total_bytes?: number | null
  disk_used_bytes?: number | null
  disk_free_bytes?: number | null
  disk_readable?: boolean
  storage_quota_mb?: number | null
  storage_warning_pct?: number
  storage_critical_pct?: number
  effective_capacity_bytes?: number | null
  effective_used_bytes?: number
  effective_free_bytes?: number | null
  used_percent?: number | null
  capacity_source?: StorageCapacitySource | string
  health_status?: StorageHealthStatus | string
  diagnostic_message?: string | null
}

export type DocumentCalendarDayStatus =
  | 'complete'
  | 'records_without_pdf'
  | 'pdf_without_records'
  | 'empty'

export interface DocumentCalendarDocItem {
  id: string
  filename: string
  has_binary: boolean
  file_size_bytes: number
  occurrence_count: number
  page_count: number
  report_period_start: string | null
  emitted_at: string | null
}

export interface DocumentCalendarDay {
  date: string
  occurrence_count: number
  pdf_count: number
  pdf_with_binary_count: number
  pdf_purged_count: number
  divergent_date_count?: number
  note?: string | null
  status: DocumentCalendarDayStatus
  documents: DocumentCalendarDocItem[]
}

export interface DocumentCalendarSummary {
  days_complete: number
  days_records_without_pdf: number
  days_pdf_without_records: number
  days_empty_to_today: number
  total_days_in_year: number
}

export interface DocumentCalendarOut {
  year: number
  today: string
  available_years: number[]
  days: DocumentCalendarDay[]
  summary: DocumentCalendarSummary
}

export interface DocumentCleanupRequest {
  document_ids?: string[]
  older_than_days?: number
  before_date?: string
  action: 'purge_binaries' | 'delete_complete'
  delete_occurrences?: boolean
  confirmation_challenge?: string
}

export interface DocumentPreviewItem {
  id: string
  filename: string
  file_size_bytes: number
  occurrence_count: number
  has_binary: boolean
  report_period_start: string | null
  emitted_at: string | null
}

export interface DocumentCleanupPreview {
  documents_count: number
  total_bytes_to_free: number
  occurrences_affected: number
  documents: DocumentPreviewItem[]
}

export interface DocumentCleanupResult {
  documents_affected: number
  bytes_freed: number
  occurrences_deleted: number
  occurrences_preserved: number
  message: string
}

export interface DocumentReprocessRequest {
  document_ids?: string[]
  all_documents?: boolean
}

export type DocumentReprocessStatus = 'reprocessed' | 'missing_file' | 'error'

export interface DocumentReprocessItem {
  document_id: string
  filename: string
  status: DocumentReprocessStatus
  occurrences_extracted: number
  created_count: number
  updated_count: number
  message?: string | null
}

export interface DocumentReprocessResult {
  total_requested: number
  reprocessed_count: number
  skipped_missing_count: number
  error_count: number
  total_created: number
  total_updated: number
  items: DocumentReprocessItem[]
}

export type UploadConflictDecision = 'keep_old' | 'keep_new' | 'merge'
export type UploadConflictMode = 'ask' | 'merge'
export type UploadAlertLevel = 'none' | 'info' | 'warning' | 'error'
export type UploadResultStatus =
  | 'created'
  | 'success'
  | 'warning'
  | 'duplicate'
  | 'conflict'
  | 'discarded'
  | 'error'

export interface ConflictExistingDoc {
  document_id: string
  filename: string
  uploaded_at?: string | null
  report_period_start?: string | null
  report_period_end?: string | null
  occurrences_count: number
  file_size_bytes: number
}

export interface ConflictFieldChange {
  field: string
  label: string
  old_value?: string | null
  new_value?: string | null
}

export interface ConflictChangedItem {
  unique_sap_key: string
  numero_nota?: string | null
  numero_ordem?: string | null
  titulo?: string | null
  changed_fields: ConflictFieldChange[]
}

export interface ConflictDiff {
  added_count: number
  changed_count: number
  unchanged_count: number
  only_in_old_count: number
  added_samples: string[]
  only_in_old_samples: string[]
  changed_items: ConflictChangedItem[]
}

export interface ConflictNewSummary {
  filename: string
  file_size_bytes: number
  report_period_start?: string | null
  report_period_end?: string | null
  occurrences_extracted: number
  ocr_applied: boolean
  sample_keys: string[]
}

export interface DocumentConflict {
  pending_id: string
  reasons: string[]
  existing_documents: ConflictExistingDoc[]
  new_summary: ConflictNewSummary
  diff_summary: ConflictDiff
}

export interface UploadResultItem {
  filename: string
  status: UploadResultStatus
  document?: PdfDocument | null
  occurrences_created: number
  occurrences_updated: number
  occurrences_extracted?: number
  alert_level?: UploadAlertLevel
  alert_codes?: string[]
  alerts?: string[]
  parse_warnings?: string[]
  ocr_applied?: boolean
  duplicate_of?: ConflictExistingDoc | null
  conflict?: DocumentConflict | null
  error?: string | null
}

export interface UploadResult {
  results: UploadResultItem[]
}

// ---------- Occurrences ----------
export interface OccurrenceSummary {
  id: string
  unique_sap_key: string
  tipo_ocorrencia: TipoOcorrencia
  numero_nota: string | null
  numero_ordem: string | null
  titulo: string
  status_ordem: string | null
  prioridade_sap: string | null
  data_abertura: string | null
  hora_abertura: string | null
  abertura_timestamp: string | null
  turno: string | null
  grupo_planejamento: string | null
  reportado_por_id: string | null
  reportado_por_nome: string | null
  especialidade: Especialidade
  posicao_funcional: string | null
  arvore_planta: string | null
  descricao_posicao_funcional: string | null
  descricao_curta_objeto: string | null
  teve_pane: boolean
  duracao_pane_min: number
  duracao_avaria_min: number | null
  tem_jump_force: boolean
  jump_status: JumpStatus
  hh_total_minutos: number
  quantidade_executantes: number
  primeira_confirmacao_em?: string | null
  ultima_confirmacao_em?: string | null
  flag_analisar: boolean
  flag_relevante: boolean
  flag_destaque_reuniao?: boolean
  status_atc: StatusATC
  prioridade_atc: PrioridadeATC | null
  tags_customizadas: string[]
  comment_count: number
  same_location_count?: number
  area_operacional?: string | null
  operational_unit_id?: string | null
  snippet: string | null
  document_ids: string[]
  primary_document_id: string | null
  /** present on /dashboards/jumps items */
  detalhe_jump_tarefas?: string | null
}

export interface Confirmation {
  id: string
  data_execucao: string | null
  hora_execucao: string | null
  centro_trabalho: string | null
  matricula: string | null
  nome_executante: string | null
  duracao_min: number | null
}

export interface Comment {
  id: string
  author_name: string
  comment_text: string
  is_action_item: boolean
  created_at: string
  updated_at: string
}

export interface BBox {
  page: number // 1-based
  x0: number
  y0: number
  x1: number
  y1: number
}

export type FieldKey =
  | 'record'
  | 'numero_nota'
  | 'numero_ordem'
  | 'titulo'
  | 'tipo'
  | 'status_ordem'
  | 'data_abertura'
  | 'turno'
  | 'reportado_por'
  | 'grupo_planejamento'
  | 'posicao_funcional'
  | 'descricao_posicao_funcional'
  | 'equipamento'
  | 'descricao_longa_notificacao'
  | 'descricao_longa_ordem'
  | 'objetos'
  | 'defeito'
  | 'causa'
  | 'operacoes'
  | 'avaria'
  | 'pane'
  | 'jump_tarefas'
  | 'confirmacoes'
  | 'texto_confirmacao'

export interface Mapping {
  id: string
  pdf_document_id: string
  document_filename: string
  report_period_start: string | null
  report_period_end: string | null
  start_page: number
  end_page: number
  page_sizes: PageSize[]
  field_bboxes: Partial<Record<FieldKey, BBox[]>>
}

export interface Operacao {
  numero: string
  descricao: string
}

export interface ObjetoItem {
  ordem: string | null
  posicao_funcional: string | null
  descricao: string | null
  equipamento: string | null
  description: string | null
}

export interface OccurrenceDetail extends OccurrenceSummary {
  descricao_longa_notificacao: string | null
  descricao_longa_ordem: string | null
  texto_confirmacao: string | null
  defeito: string | null
  causa: string | null
  observacoes_objeto: string | null
  equipamento_codigo: string | null
  equipamento_descricao: string | null
  inicio_avaria: string | null
  fim_avaria: string | null
  detalhe_jump_tarefas: string | null
  jump_retirado_em: string | null
  operacoes: Operacao[]
  objetos: ObjetoItem[]
  confirmations: Confirmation[]
  comments: Comment[]
  mappings: Mapping[]
  created_at: string
  updated_at: string
}

export interface OccurrencePatch {
  flag_analisar?: boolean
  flag_relevante?: boolean
  flag_destaque_reuniao?: boolean
  status_atc?: StatusATC
  prioridade_atc?: PrioridadeATC | null
  tags_customizadas?: string[]
  jump_status?: JumpStatus
}

export interface OccurrenceCounts {
  total: number
  presets: { preset_id: string; count: number }[]
}

export interface Neighbors {
  prev_id: string | null
  next_id: string | null
}

export type SortKey =
  | 'abertura_desc'
  | 'abertura_asc'
  | 'atividade_desc'
  | 'confirmacao_desc'
  | 'confirmacao_asc'
  | 'arvore_asc'
  | 'arvore_desc'
  | 'arvore_abertura_asc'
  | 'data_desc_arvore'
  | 'data_asc_arvore'
  | 'pane_desc'
  | 'relevance'

export type DateMode = 'atividade' | 'abertura' | 'confirmacao'

/** Shared filter query params */
export interface OccurrenceFilters {
  start?: string
  end?: string
  date_mode?: DateMode
  document_ids?: string[]
  q?: string
  nota?: string
  ordem?: string
  fl_prefixes?: string[]
  arvores?: string[]
  areas_operacionais?: string[]
  fl_desc?: string
  specialties?: Especialidade[]
  turnos?: string[]
  planning_groups?: string[]
  tipos?: TipoOcorrencia[]
  status_atc?: StatusATC[]
  prioridade_atc?: PrioridadeATC[]
  only_pane?: boolean
  only_jump?: boolean
  only_relevant?: boolean
  only_analyze?: boolean
  only_meeting?: boolean
  preset_id?: string
  sort?: SortKey
}

// ---------- Daily window ----------
export type DailyMode = 'last24' | 'weekend' | 'days' | 'all'
export interface DailyWindow {
  start: string
  end: string
  label: string
}

// ---------- Presets ----------
export interface PresetFilterPayload {
  functional_locations_prefixes?: string[]
  planning_groups?: string[]
  specialties?: Especialidade[]
  reportado_por_ids?: string[]
  keywords?: string[]
  tipos?: TipoOcorrencia[]
  arvores?: string[]
  areas_operacionais?: string[]
  turnos?: string[]
  status_atc?: StatusATC[]
  fl_desc?: string
  only_pane?: boolean
  only_jump?: boolean
  only_relevant?: boolean
  only_analyze?: boolean
}

export interface Preset {
  id: string
  name: string
  icon: string
  color: string
  is_default: boolean
  show_in_quickbar: boolean
  sort_order: number
  filter_payload: PresetFilterPayload
}

export type PresetInput = Omit<Preset, 'id'>

// ---------- Dashboards ----------
export interface KpiDay {
  date: string
  CORRETIVA: number
  NOTIFICACAO_GERAL: number
  PREVENTIVA_CONDICAO: number
  PREVENTIVA_TEMPO: number
  pane_min: number
}

export interface Kpis {
  total: number
  by_tipo: { tipo: TipoOcorrencia; count: number }[]
  by_especialidade: { especialidade: Especialidade; count: number }[]
  by_arvore: { arvore: string; count: number; pane_min: number }[]
  by_area_operacional?: {
    area: string
    name?: string | null
    color?: string | null
    count: number
    pane_min: number
  }[]
  by_turno: { turno: string; count: number }[]
  pane_count: number
  pane_total_min: number
  jump_count: number
  jump_pendentes: number
  meeting_count?: number
  relevant_count?: number
  hh_total_min: number
  mttr_min: number | null
  mttr_by_arvore: { arvore: string; mttr_min: number | null; count: number }[]
  mttr_by_area_operacional?: {
    area: string
    name?: string | null
    color?: string | null
    mttr_min: number | null
    count: number
  }[]
  mttr_by_especialidade: { especialidade: Especialidade; mttr_min: number | null; count: number }[]
  by_day: KpiDay[]
}

export interface BadActorItem {
  posicao_funcional: string
  descricao: string | null
  arvore: string | null
  count: number
  pane_min: number
  last_at: string | null
  occurrences: { id: string; titulo: string; abertura_timestamp: string | null; teve_pane: boolean }[]
}

export interface BadActors {
  days: number
  items: BadActorItem[]
}

export interface FailureModes {
  matrix: { defeito: string; causa: string; count: number }[]
  top_defeitos: { label: string; count: number }[]
  top_causas: { label: string; count: number }[]
  quality: {
    total: number
    causa_nao_encontrada: number
    analise_nao_realizada: number
    sem_causa: number
    sem_defeito: number
    pct_baixa_qualidade: number
  }
}

export type JumpFilter = 'PENDENTE' | 'RETIRADO' | 'ALL'

// ---------- Reports ----------
export type ExportFormat = 'pdf' | 'xlsx' | 'csv' | 'html' | 'json' | 'whatsapp' | 'markdown'
export type GroupingField =
  | 'area_operacional'
  | 'arvore_planta'
  | 'posicao_funcional'
  | 'tipo_ocorrencia'
  | 'status_atc'
  | 'turno'
  | 'especialidade'
  | 'none'
export type ReportFieldKey =
  | 'nota_ordem'
  | 'numero_nota'
  | 'numero_ordem'
  | 'area_operacional'
  | 'posicao_funcional'
  | 'arvore_completa'
  | 'arvore_planta'
  | 'titulo_resumo'
  | 'descricao_notificacao'
  | 'texto_confirmacao'
  | 'pane'
  | 'jump'
  | 'comentarios_atc'
  | 'executantes_hh'
  | 'defeito_causa'
  | 'status_atc'
  | 'flags_atc'
  | 'turno_abertura'
  | 'datas_cronologia'
  | 'tipo'
  | 'especialidade'
  | 'equipamento'
  | 'status_ordem'
  | 'prioridade_sap'
  | 'duracao_avaria_min'
  | 'reportado_por'
  | 'grupo_planejamento'
  | 'descricoes_longas'
export type ReportScope = 'relevant_or_analyze' | 'relevant' | 'analyze' | 'meeting' | 'all'
export type ReportOrientation = 'portrait' | 'landscape'
export type ReportLayoutMode = 'auto' | 'cards' | 'table'

export interface ReportLayoutOptions {
  orientation?: ReportOrientation
  page_break_per_group?: boolean
  layout_mode?: ReportLayoutMode
  show_kpis?: boolean
  hide_empty_fields?: boolean
}

export interface ReportTemplate extends ReportLayoutOptions {
  id: string
  name: string
  description: string
  selected_fields: string[]
  grouping_field: GroupingField
  include_atc_comments: boolean
  header_title: string
  export_format_default: ExportFormat
}

export type ReportTemplateInput = Omit<ReportTemplate, 'id'>
export type ReportTemplateCreate = ReportTemplateInput
export type ReportTemplateUpdate = Partial<ReportTemplateInput>

export interface ReportField {
  key: string
  label: string
  default: boolean
}

/** filters serialized as JSON (arrays for csv params) */
export type ReportFilters = Omit<OccurrenceFilters, 'sort'> & { sort?: SortKey }

export interface GenerateRequest extends ReportLayoutOptions {
  template_id?: string
  selected_fields?: string[]
  grouping_field?: string
  include_atc_comments?: boolean
  header_title?: string
  subtitle?: string
  format: ExportFormat
  scope: ReportScope
  filters: ReportFilters
  occurrence_ids?: string[]
  preview?: boolean
  system_name?: string
  company_name?: string
  department?: string
  author_name?: string
  include_logo?: boolean
}

export interface GenerateTextResult {
  text: string
  count: number
}

// ---------- Settings / meta / tokens / webhooks ----------
export interface Settings {
  daily_cutoff_start: string
  daily_cutoff_end: string
  default_home: 'daily' | 'occurrences' | 'dashboards'
  timezone: string
  watch_folder_enabled: boolean
  watch_folder_path: string
  ocr_enabled: boolean
  ocr_min_chars_per_page: number
  bad_actor_default_days: number
  specialty_rules: { ELETRICA: string[]; MECANICA: string[] }
  storage_quota_mb?: number | null
  storage_warning_pct?: number
  storage_critical_pct?: number
  report_system_name?: string
  report_company_name?: string
  report_department?: string
  report_author_default?: string
  report_logo_data_url?: string | null
}

export interface Facets {
  planning_groups: string[]
  arvores: string[]
  turnos: string[]
  reportado_por: { id: string; nome: string }[]
  tipos: string[]
  tags: string[]
}

/** The contract does not detail the token list item shape; fields beyond id/name are optional. */
export interface ApiTokenItem {
  id: string
  name: string
  created_at?: string | null
  last_used_at?: string | null
  prefix?: string | null
  token_prefix?: string | null
  revoked?: boolean
}

export interface ApiTokenCreated {
  token: string
  item: ApiTokenItem
}

export interface Webhook {
  id: string
  name: string
  target_url: string
  events: string[]
  is_active: boolean
  created_at?: string | null
}

export type WebhookInput = Omit<Webhook, 'id' | 'created_at'>

export interface Health {
  status: string
  db: boolean
  version: string
  commit?: string
  build_date?: string
}

// ---------- Functional Locations Tree ----------
export interface FunctionalLocationNode {
  full_code: string
  parent_code: string | null
  segment_code: string
  level: number
  description: string | null
  custom_label: string | null
  arvore_planta: string | null
  area_operacional?: string | null
  operational_unit_color?: string | null
  occurrence_count: number
  total_occurrences: number
  children_count: number
  first_seen_at?: string | null
  last_seen_at?: string | null
  is_active: boolean
  children?: FunctionalLocationNode[]
}

export interface FunctionalLocationUpdate {
  custom_label?: string | null
  description?: string | null
  is_active?: boolean
}

export interface FunctionalLocationRebuildResult {
  scanned_occurrences: number
  total_nodes: number
  max_depth: number
  message: string
  ok: boolean
}

// ---------- Operational Units (Áreas Operacionais) ----------
export type OperationalUnitMatchType = 'prefix' | 'exact'

export interface OperationalUnitRule {
  id: string
  operational_unit_id?: string
  fl_pattern: string
  match_type: OperationalUnitMatchType
  priority: number
  notes?: string | null
  created_at?: string | null
}

export interface OperationalUnitRuleInput {
  fl_pattern: string
  match_type?: OperationalUnitMatchType
  priority?: number
  notes?: string | null
}

export interface OperationalUnit {
  id: string
  code: string
  name: string
  description?: string | null
  color: string
  sort_order: number
  is_active: boolean
  occurrence_count?: number
  rules: OperationalUnitRule[]
  created_at?: string | null
  updated_at?: string | null
}

export interface OperationalUnitInput {
  code: string
  name: string
  description?: string | null
  color?: string
  sort_order?: number
  is_active?: boolean
}

export interface OperationalUnitConflict {
  unit_id: string
  unit_code: string
  unit_name: string
  rule_id: string
  fl_pattern: string
  match_type: string
  overlap_count?: number
  resolution_note?: string
}

export interface OperationalUnitPreviewResult {
  fl_pattern?: string
  match_type?: string
  matched_occurrences: number
  sample_positions: string[]
  conflicts: OperationalUnitConflict[]
}

export interface OperationalUnitSyncResult {
  ok: boolean
  total_scanned: number
  assigned_count: number
  updated_count: number
  unassigned_count: number
  message: string
}
