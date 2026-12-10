import { request, requestBlobOrJson, uploadWithProgress, type BlobResult } from './client'
import { filtersToQuery } from './filters'
import type {
  ApiTokenCreated,
  ApiTokenItem,
  BadActors,
  Comment,
  DailyMode,
  DailyWindow,
  DocumentCleanupPreview,
  DocumentCleanupRequest,
  DocumentCleanupResult,
  DocumentCalendarOut,
  DocumentReprocessItem,
  DocumentReprocessRequest,
  DocumentReprocessResult,
  DocumentStats,
  Facets,
  FailureModes,
  FunctionalLocationNode,
  FunctionalLocationRebuildResult,
  FunctionalLocationUpdate,
  GenerateRequest,
  GenerateTextResult,
  Health,
  JumpFilter,
  Kpis,
  Neighbors,
  OccurrenceCounts,
  OccurrenceDetail,
  OccurrenceFilters,
  OccurrencePatch,
  OccurrenceSummary,
  OperationalUnit,
  OperationalUnitInput,
  OperationalUnitMatchType,
  OperationalUnitPreviewResult,
  OperationalUnitRuleInput,
  OperationalUnitSyncResult,
  Paginated,
  PdfDocument,
  Preset,
  PresetInput,
  ReportField,
  ReportTemplate,
  ReportTemplateInput,
  Settings,
  UploadConflictDecision,
  UploadConflictMode,
  UploadResult,
  UploadResultItem,
  User,
  Webhook,
  WebhookInput,
} from './types'

// ---------------- Auth ----------------
export const authApi = {
  login: (email: string, password: string) =>
    request<{ user: User }>('/auth/login', { method: 'POST', json: { email, password }, skipAuthRedirect: true }),
  logout: () => request<{ ok: boolean }>('/auth/logout', { method: 'POST', skipAuthRedirect: true }),
  me: () => request<User>('/auth/me', { skipAuthRedirect: true }),
}

// ---------------- Documents ----------------
export const documentsApi = {
  list: (limit = 200, offset = 0) => request<Paginated<PdfDocument>>('/documents', { query: { limit, offset } }),
  get: (id: string) => request<PdfDocument>(`/documents/${id}`),
  fileUrl: (id: string) => `/api/v1/documents/${id}/file`,
  stats: () => request<DocumentStats>('/documents/stats'),
  calendar: (year?: number) =>
    request<DocumentCalendarOut>('/documents/calendar', { query: year ? { year } : undefined }),
  cleanupPreview: (req: DocumentCleanupRequest) =>
    request<DocumentCleanupPreview>('/documents/cleanup/preview', { method: 'POST', json: req }),
  cleanup: (req: DocumentCleanupRequest) =>
    request<DocumentCleanupResult>('/documents/cleanup', { method: 'POST', json: req }),
  reprocessOne: async (id: string): Promise<DocumentReprocessResult> => {
    const res = await request<DocumentReprocessResult | DocumentReprocessItem>(`/documents/${id}/reprocess`, {
      method: 'POST',
    })
    if ('items' in res) return res
    return {
      total_requested: 1,
      reprocessed_count: res.status === 'reprocessed' ? 1 : 0,
      skipped_missing_count: res.status === 'missing_file' ? 1 : 0,
      error_count: res.status === 'error' ? 1 : 0,
      total_created: res.created_count,
      total_updated: res.updated_count,
      items: [res],
    }
  },
  reprocessBatch: (payload: DocumentReprocessRequest) =>
    request<DocumentReprocessResult>('/documents/reprocess', { method: 'POST', json: payload }),
  remove: (id: string, purge_only = false, delete_occurrences = true) =>
    request<{ ok: boolean; message: string; bytes_freed: number }>(`/documents/${id}`, {
      method: 'DELETE',
      query: { purge_only, delete_occurrences },
    }),
  upload: (
    files: File[],
    onProgress?: (f: number) => void,
    conflictMode: UploadConflictMode = 'ask'
  ) => {
    const fd = new FormData()
    for (const f of files) fd.append('files', f, f.name)
    fd.append('conflict_mode', conflictMode)
    return uploadWithProgress<UploadResult>('/documents/upload', fd, onProgress)
  },
  resolveConflict: (pendingId: string, decision: UploadConflictDecision) =>
    request<UploadResultItem>('/documents/resolve-conflict', {
      method: 'POST',
      json: { pending_id: pendingId, decision },
    }),
}

// ---------------- Occurrences ----------------
export const occurrencesApi = {
  list: (filters: OccurrenceFilters, limit = 50, offset = 0, signal?: AbortSignal) =>
    request<Paginated<OccurrenceSummary>>('/occurrences', {
      query: { ...filtersToQuery(filters), limit, offset },
      signal,
    }),
  counts: (filters: OccurrenceFilters, signal?: AbortSignal) =>
    request<OccurrenceCounts>('/occurrences/counts', { query: filtersToQuery(filters), signal }),
  get: (id: string, signal?: AbortSignal) => request<OccurrenceDetail>(`/occurrences/${id}`, { signal }),
  patch: (id: string, patch: OccurrencePatch) =>
    request<OccurrenceDetail>(`/occurrences/${id}`, { method: 'PATCH', json: patch }),
  neighbors: (id: string, filters: OccurrenceFilters) =>
    request<Neighbors>(`/occurrences/${id}/neighbors`, { query: filtersToQuery(filters) }),
  comments: (id: string) => request<Comment[]>(`/occurrences/${id}/comments`),
  addComment: (id: string, comment_text: string, is_action_item: boolean) =>
    request<Comment>(`/occurrences/${id}/comments`, { method: 'POST', json: { comment_text, is_action_item } }),
  updateComment: (commentId: string, patch: { comment_text?: string; is_action_item?: boolean }) =>
    request<Comment>(`/comments/${commentId}`, { method: 'PATCH', json: patch }),
  deleteComment: (commentId: string) => request<{ ok: boolean }>(`/comments/${commentId}`, { method: 'DELETE' }),
  clearMeetingHighlights: (filters: OccurrenceFilters = {}) =>
    request<{ ok: boolean; message: string }>('/occurrences/meeting/clear', {
      method: 'POST',
      query: filtersToQuery(filters),
    }),
}

// ---------------- Daily ----------------
export const dailyApi = {
  window: (mode: DailyMode, n?: number, ref?: string) =>
    request<DailyWindow>('/daily/window', { query: { mode, n: mode === 'days' ? n : undefined, ref } }),
}

// ---------------- Presets ----------------
export const presetsApi = {
  list: () => request<Preset[]>('/presets'),
  create: (p: PresetInput) => request<Preset>('/presets', { method: 'POST', json: p }),
  update: (id: string, p: PresetInput) => request<Preset>(`/presets/${id}`, { method: 'PUT', json: p }),
  remove: (id: string) => request<unknown>(`/presets/${id}`, { method: 'DELETE' }),
}

// ---------------- Dashboards ----------------
export const dashboardsApi = {
  kpis: (f: OccurrenceFilters, signal?: AbortSignal) =>
    request<Kpis>('/dashboards/kpis', { query: filtersToQuery(f), signal }),
  badActors: (f: OccurrenceFilters, days: number, min_count = 2, signal?: AbortSignal) =>
    request<BadActors>('/dashboards/bad-actors', { query: { ...filtersToQuery(f), days, min_count }, signal }),
  failureModes: (f: OccurrenceFilters, signal?: AbortSignal) =>
    request<FailureModes>('/dashboards/failure-modes', { query: filtersToQuery(f), signal }),
  jumps: (f: OccurrenceFilters, jump_status: JumpFilter, signal?: AbortSignal) =>
    request<Paginated<OccurrenceSummary>>('/dashboards/jumps', { query: { ...filtersToQuery(f), jump_status }, signal }),
}

// ---------------- Reports ----------------
export const reportsApi = {
  templates: () => request<ReportTemplate[]>('/report-templates'),
  createTemplate: (t: ReportTemplateInput) =>
    request<ReportTemplate>('/report-templates', { method: 'POST', json: t }),
  updateTemplate: (id: string, t: ReportTemplateInput) =>
    request<ReportTemplate>(`/report-templates/${id}`, { method: 'PUT', json: t }),
  deleteTemplate: (id: string) => request<unknown>(`/report-templates/${id}`, { method: 'DELETE' }),
  fields: () => request<ReportField[]>('/report-fields'),
  generate: (req: GenerateRequest) =>
    requestBlobOrJson<GenerateTextResult>('/reports/generate', { method: 'POST', json: req }),
}
export type { BlobResult }

// ---------------- Settings / meta / tokens / webhooks ----------------
export const settingsApi = {
  get: () => request<Settings>('/settings'),
  put: (s: Settings) => request<Settings>('/settings', { method: 'PUT', json: s }),
}

export const metaApi = {
  facets: (f: OccurrenceFilters = {}) => request<Facets>('/meta/facets', { query: filtersToQuery(f) }),
  health: () => request<Health>('/health'),
}

export const functionalLocationsApi = {
  getTree: (params?: { root_code?: string; arvore_planta?: string; max_depth?: number; search?: string }) =>
    request<FunctionalLocationNode[]>('/functional-locations/tree', { query: params }),
  search: (q: string, limit = 50) =>
    request<FunctionalLocationNode[]>('/functional-locations/search', { query: { q, limit } }),
  getNode: (code: string) =>
    request<FunctionalLocationNode>(`/functional-locations/nodes/${encodeURIComponent(code)}`),
  updateNode: (code: string, payload: FunctionalLocationUpdate) =>
    request<FunctionalLocationNode>(`/functional-locations/nodes/${encodeURIComponent(code)}`, {
      method: 'PATCH',
      json: payload,
    }),
  rebuild: () =>
    request<FunctionalLocationRebuildResult>('/functional-locations/rebuild', { method: 'POST' }),
}

// ---------------- Operational Units ----------------
export const operationalUnitsApi = {
  list: () => request<OperationalUnit[]>('/operational-units'),
  create: (payload: OperationalUnitInput) =>
    request<OperationalUnit>('/operational-units', { method: 'POST', json: payload }),
  update: (unitId: string, payload: Partial<OperationalUnitInput>) =>
    request<OperationalUnit>(`/operational-units/${unitId}`, { method: 'PATCH', json: payload }),
  remove: (unitId: string) =>
    request<{ ok: boolean }>(`/operational-units/${unitId}`, { method: 'DELETE' }),
  addRules: (unitId: string, rules: OperationalUnitRuleInput[]) =>
    request<OperationalUnit>(`/operational-units/${unitId}/rules`, { method: 'POST', json: { rules } }),
  deleteRule: (ruleId: string) =>
    request<{ ok: boolean }>(`/operational-units/rules/${ruleId}`, { method: 'DELETE' }),
  previewMatches: (payload: {
    fl_pattern: string
    match_type: OperationalUnitMatchType
    exclude_unit_id?: string | null
  }) =>
    request<OperationalUnitPreviewResult>('/operational-units/preview-matches', {
      method: 'POST',
      json: payload,
    }),
  sync: () => request<OperationalUnitSyncResult>('/operational-units/sync', { method: 'POST' }),
}

export const tokensApi = {
  list: async () => {
    const r = await request<ApiTokenItem[] | Paginated<ApiTokenItem>>('/api-tokens')
    return Array.isArray(r) ? r : r.items
  },
  create: (name: string) => request<ApiTokenCreated>('/api-tokens', { method: 'POST', json: { name } }),
  revoke: (id: string) => request<unknown>(`/api-tokens/${id}`, { method: 'DELETE' }),
}

export const webhooksApi = {
  list: async () => {
    const r = await request<Webhook[] | Paginated<Webhook>>('/webhooks')
    return Array.isArray(r) ? r : r.items
  },
  create: (w: WebhookInput) => request<Webhook>('/webhooks', { method: 'POST', json: w }),
  update: (id: string, w: WebhookInput) => request<Webhook>(`/webhooks/${id}`, { method: 'PUT', json: w }),
  remove: (id: string) => request<unknown>(`/webhooks/${id}`, { method: 'DELETE' }),
}
