import React, { useEffect, useMemo, useState } from 'react'
import { dailyApi, occurrencesApi, presetsApi, reportsApi, settingsApi } from '@/api'
import { filtersToReportJson } from '@/api/filters'
import { useAuth } from '@/context/AuthContext'
import type {
  DailyWindow,
  DateMode,
  ExportFormat,
  GenerateRequest,
  GroupingField,
  OccurrenceFilters,
  Preset,
  SortKey,
} from '@/api/types'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { ReportPreviewDialog } from '@/components/reports/ReportPreviewDialog'
import {
  DEFAULT_LAYOUT_PREFS,
  formatLayoutMetaBadges,
  ReportLayoutControls,
  type ResolvedReportLayoutPrefs,
} from '@/components/reports/ReportLayoutControls'
import {
  DEFAULT_REPORT_BRANDING,
  ReportBrandingFields,
  type ReportBrandingValues,
} from '@/components/reports/ReportBrandingFields'
import { PREFERRED_PRESET_KEY, presetToFilters } from '@/lib/presets'
import { copyToClipboard, downloadBlob } from '@/lib/utils'
import {
  Calendar,
  Copy,
  Database,
  Eye,
  FileSpreadsheet,
  FileText,
  Filter,
  Loader2,
  MessageSquare,
  Minus,
  Plus,
  Zap,
} from 'lucide-react'
import { toast } from 'sonner'

const QUICK_REPORT_DAYS_KEY = 'atc_quick_report_days'
const QUICK_REPORT_SORT_KEY = 'atc_quick_report_sort'
const QUICK_REPORT_GROUP_KEY = 'atc_quick_report_group'
const QUICK_REPORT_PREFS_KEY = 'atc_quick_report_prefs'
const QUICK_REPORT_FIELDS_KEY = 'atc_quick_report_fields'

interface QuickFieldToggle {
  key: string
  label: string
  defaultOn: boolean
}

const QUICK_FIELD_OPTIONS: QuickFieldToggle[] = [
  { key: 'nota_ordem', label: 'Nota / Ordem', defaultOn: true },
  { key: 'area_operacional', label: 'Área Operacional', defaultOn: true },
  { key: 'posicao_funcional', label: 'Posição Funcional + Desc.', defaultOn: true },
  { key: 'titulo_resumo', label: 'Título', defaultOn: true },
  { key: 'descricao_notificacao', label: 'Desc. Notificação', defaultOn: true },
  { key: 'texto_confirmacao', label: 'Confirmações', defaultOn: true },
  { key: 'pane', label: 'PANE (Perda Prod.)', defaultOn: true },
  { key: 'jump', label: 'Jump / By-pass', defaultOn: true },
  { key: 'executantes_hh', label: 'Executantes / HH', defaultOn: true },
  { key: 'defeito_causa', label: 'Defeito / Causa', defaultOn: false },
  { key: 'status_ordem', label: 'Status SAP da Ordem', defaultOn: false },
  { key: 'comentarios_atc', label: 'Comentários ATC', defaultOn: true },
]

const DEFAULT_QUICK_FIELDS = QUICK_FIELD_OPTIONS.filter((f) => f.defaultOn).map((f) => f.key)

function readInitialQuickFields(): string[] {
  try {
    const raw = localStorage.getItem(QUICK_REPORT_FIELDS_KEY)
    if (raw) {
      const parsed = JSON.parse(raw)
      if (Array.isArray(parsed) && parsed.length > 0) {
        return parsed.filter((k): k is string => typeof k === 'string')
      }
    }
  } catch {}
  return DEFAULT_QUICK_FIELDS
}

const QUICK_SORT_OPTIONS: { value: SortKey; label: string }[] = [
  { value: 'arvore_abertura_asc', label: 'Árvore de cadastro → Data (crescente)' },
  { value: 'arvore_asc', label: 'Árvore de cadastro → Data (recente primeiro)' },
  { value: 'data_asc_arvore', label: 'Data (crescente) → Árvore de cadastro' },
  { value: 'data_desc_arvore', label: 'Data (recente) → Árvore de cadastro' },
]

const QUICK_GROUP_OPTIONS: { value: GroupingField; label: string }[] = [
  { value: 'area_operacional', label: 'Por Área Operacional' },
  { value: 'arvore_planta', label: 'Por Árvore / Área' },
  { value: 'posicao_funcional', label: 'Por Local da Árvore (PF)' },
  { value: 'none', label: 'Sem agrupamento (lista contínua)' },
]

interface QuickReportModalProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

function readInitialDays(): number {
  try {
    const raw = Number(localStorage.getItem(QUICK_REPORT_DAYS_KEY))
    if (Number.isFinite(raw) && raw >= 1 && raw <= 30) return Math.round(raw)
  } catch {}
  return 1
}

function readInitialSort(): SortKey {
  try {
    const raw = localStorage.getItem(QUICK_REPORT_SORT_KEY) as SortKey | null
    if (raw && QUICK_SORT_OPTIONS.some((o) => o.value === raw)) return raw
  } catch {}
  return 'arvore_abertura_asc'
}

function readInitialGroup(): GroupingField {
  try {
    const raw = localStorage.getItem(QUICK_REPORT_GROUP_KEY) as GroupingField | null
    if (raw && QUICK_GROUP_OPTIONS.some((o) => o.value === raw)) return raw
  } catch {}
  return 'area_operacional'
}

function readInitialVisualPrefs(): ResolvedReportLayoutPrefs {
  try {
    const raw = localStorage.getItem(QUICK_REPORT_PREFS_KEY)
    if (raw) {
      const parsed = JSON.parse(raw)
      return {
        orientation: parsed.orientation === 'portrait' ? 'portrait' : 'landscape',
        page_break_per_group: Boolean(parsed.page_break_per_group),
        layout_mode:
          parsed.layout_mode === 'cards' || parsed.layout_mode === 'table'
            ? parsed.layout_mode
            : 'auto',
        show_kpis: parsed.show_kpis !== false,
        hide_empty_fields: Boolean(parsed.hide_empty_fields),
      }
    }
  } catch {}
  return DEFAULT_LAYOUT_PREFS
}

function pickInitialPresetId(list: Preset[]): string {
  try {
    const preferred = localStorage.getItem(PREFERRED_PRESET_KEY)
    if (preferred && list.some((p) => p.id === preferred)) return preferred
  } catch {}
  const def = list.find((p) => p.is_default)
  if (def) return def.id
  const firstQuick = list.find((p) => p.show_in_quickbar)
  if (firstQuick) return firstQuick.id
  return 'all'
}

export function QuickReportModal({ open, onOpenChange }: QuickReportModalProps) {
  const { user } = useAuth()
  const [presets, setPresets] = useState<Preset[]>([])
  const [selectedPresetId, setSelectedPresetId] = useState<string>('all')
  const [userPickedPreset, setUserPickedPreset] = useState(false)
  const [reportFieldKeys, setReportFieldKeys] = useState<string[]>([])
  const [branding, setBranding] = useState<ReportBrandingValues>(DEFAULT_REPORT_BRANDING)
  const [logoDataUrl, setLogoDataUrl] = useState<string | null>(null)
  const [customTitle, setCustomTitle] = useState('')
  const [customSubtitle, setCustomSubtitle] = useState('')

  const [days, setDays] = useState<number>(readInitialDays)
  const [dateMode, setDateMode] = useState<DateMode>('atividade')
  const [sortKey, setSortKey] = useState<SortKey>(readInitialSort)
  const [groupingField, setGroupingField] = useState<GroupingField>(readInitialGroup)
  const [visualPrefs, setVisualPrefs] = useState<ResolvedReportLayoutPrefs>(readInitialVisualPrefs)
  const [chosenFieldKeys, setChosenFieldKeys] = useState<string[]>(readInitialQuickFields)
  const [ignoreTriage, setIgnoreTriage] = useState<boolean>(true)

  const [windowInfo, setWindowInfo] = useState<DailyWindow | null>(null)
  const [loadingWindow, setLoadingWindow] = useState<boolean>(false)
  const [matchingCount, setMatchingCount] = useState<number | null>(null)
  const [counting, setCounting] = useState<boolean>(false)

  const [generatingFmt, setGeneratingFmt] = useState<ExportFormat | null>(null)
  const [previewOpen, setPreviewOpen] = useState<boolean>(false)
  const [previewHtml, setPreviewHtml] = useState<string>('')
  const [previewLoading, setPreviewLoading] = useState<boolean>(false)
  const [textModalOpen, setTextModalOpen] = useState<boolean>(false)
  const [whatsappText, setWhatsappText] = useState<string>('')

  const loadMetadata = async (respectUserPick: boolean) => {
    try {
      const [pList, fList, sysCfg] = await Promise.all([
        presetsApi.list(),
        reportsApi.fields().catch(() => []),
        settingsApi.get().catch(() => null),
      ])
      setPresets(pList)
      if (fList.length > 0) setReportFieldKeys(fList.map((f) => f.key))
      if (sysCfg) {
        setLogoDataUrl(sysCfg.report_logo_data_url ?? null)
        setBranding((prev) => ({
          ...prev,
          system_name: sysCfg.report_system_name || prev.system_name,
          company_name: sysCfg.report_company_name ?? prev.company_name,
          department: sysCfg.report_department ?? prev.department,
          author_name: sysCfg.report_author_default || user?.name || prev.author_name,
        }))
      } else if (user?.name) {
        setBranding((prev) => ({ ...prev, author_name: prev.author_name || user.name }))
      }
      if (!respectUserPick) {
        setSelectedPresetId(pickInitialPresetId(pList))
      }
    } catch {
      // Presets remain empty ("Sem filtro") if fetch fails
    }
  }

  useEffect(() => {
    if (!open) return
    loadMetadata(userPickedPreset)
  }, [open])

  useEffect(() => {
    const onPresetsChanged = () => loadMetadata(false)
    window.addEventListener('atc:presets-changed', onPresetsChanged)
    return () => window.removeEventListener('atc:presets-changed', onPresetsChanged)
  }, [])

  const updateDays = (next: number) => {
    const clamped = Math.min(30, Math.max(1, Math.round(next)))
    setDays(clamped)
    try {
      localStorage.setItem(QUICK_REPORT_DAYS_KEY, String(clamped))
    } catch {}
  }

  const updateSortKey = (next: SortKey) => {
    setSortKey(next)
    try {
      localStorage.setItem(QUICK_REPORT_SORT_KEY, next)
    } catch {}
  }

  const updateGroupingField = (next: GroupingField) => {
    setGroupingField(next)
    try {
      localStorage.setItem(QUICK_REPORT_GROUP_KEY, next)
    } catch {}
  }

  const updateVisualPrefs = (next: ResolvedReportLayoutPrefs) => {
    setVisualPrefs(next)
    try {
      localStorage.setItem(QUICK_REPORT_PREFS_KEY, JSON.stringify(next))
    } catch {}
  }

  const toggleQuickField = (key: string) => {
    setChosenFieldKeys((prev) => {
      const exists = prev.includes(key)
      // Keep at least 1 field selected so backend doesn't silently fall back to unrelated defaults
      if (exists && prev.length <= 1) return prev
      const next = exists ? prev.filter((k) => k !== key) : [...prev, key]
      try {
        localStorage.setItem(QUICK_REPORT_FIELDS_KEY, JSON.stringify(next))
      } catch {}
      return next
    })
  }

  // Fetch rolling calendar window for N days
  useEffect(() => {
    if (!open) return
    let active = true
    setLoadingWindow(true)
    dailyApi
      .window('days', days)
      .then((win) => {
        if (active) setWindowInfo(win)
      })
      .catch(() => {
        if (active) setWindowInfo(null)
      })
      .finally(() => {
        if (active) setLoadingWindow(false)
      })
    return () => {
      active = false
    }
  }, [open, days])

  const selectedPreset = useMemo(
    () => presets.find((p) => p.id === selectedPresetId) ?? null,
    [presets, selectedPresetId]
  )

  const computedFilters = useMemo<OccurrenceFilters>(() => {
    const base: OccurrenceFilters = selectedPreset ? presetToFilters(selectedPreset) : {}
    if (ignoreTriage) {
      delete base.preset_id
      delete base.only_relevant
      delete base.only_analyze
    }
    base.sort = sortKey
    if (windowInfo) {
      base.start = windowInfo.start
      base.end = windowInfo.end
      base.date_mode = dateMode
    }
    return base
  }, [selectedPreset, ignoreTriage, sortKey, windowInfo, dateMode])

  // Fetch live matching occurrence count whenever filters/window change
  useEffect(() => {
    if (!open || !windowInfo) return
    const controller = new AbortController()
    setCounting(true)
    occurrencesApi
      .list(computedFilters, 1, 0, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setMatchingCount(res.total)
      })
      .catch(() => {
        if (!controller.signal.aborted) setMatchingCount(null)
      })
      .finally(() => {
        if (!controller.signal.aborted) setCounting(false)
      })
    return () => controller.abort()
  }, [open, windowInfo, computedFilters])

  const selectedFields = useMemo(() => {
    const keySet = new Set(reportFieldKeys)
    const out: string[] = []
    for (const k of chosenFieldKeys) {
      if (keySet.size === 0 || keySet.has(k)) {
        out.push(k)
      } else if (
        (k === 'descricao_notificacao' || k === 'texto_confirmacao') &&
        keySet.has('descricoes_longas') &&
        !out.includes('descricoes_longas')
      ) {
        out.push('descricoes_longas')
      }
    }
    return out
  }, [reportFieldKeys, chosenFieldKeys])

  const headerTitle = useMemo(() => {
    const presetLabel = selectedPreset ? selectedPreset.name : 'Todas as Áreas'
    return `Relatório Rápido — ${presetLabel} (${days} ${days === 1 ? 'dia' : 'dias'})`
  }, [selectedPreset, days])

  const subtitle = useMemo(() => {
    const sortLabel = QUICK_SORT_OPTIONS.find((o) => o.value === sortKey)?.label || sortKey
    const winLabel = windowInfo?.label || 'Janela padrão'
    return `${winLabel} | ${sortLabel}`
  }, [windowInfo?.label, sortKey])

  const buildRequest = (format: ExportFormat, preview = false): GenerateRequest => ({
    header_title: customTitle.trim() || headerTitle,
    subtitle: customSubtitle.trim() || subtitle,
    selected_fields: selectedFields,
    grouping_field: groupingField,
    include_atc_comments: true,
    format,
    scope: 'all',
    filters: filtersToReportJson(computedFilters),
    orientation: visualPrefs.orientation,
    page_break_per_group: groupingField !== 'none' && visualPrefs.page_break_per_group,
    layout_mode: visualPrefs.layout_mode,
    show_kpis: visualPrefs.show_kpis,
    hide_empty_fields: visualPrefs.hide_empty_fields,
    system_name: branding.system_name.trim() || undefined,
    company_name: branding.company_name.trim() || undefined,
    department: branding.department.trim() || undefined,
    author_name: branding.author_name.trim() || undefined,
    include_logo: branding.include_logo,
    ...(preview ? { preview: true } : {}),
  })

  const handleGenerate = async (fmt: ExportFormat) => {
    setGeneratingFmt(fmt)
    try {
      const res = await reportsApi.generate(buildRequest(fmt, false))
      if (res.kind === 'json') {
        const copied = await copyToClipboard(res.data.text)
        if (copied) {
          toast.success('Resumo WhatsApp copiado para a área de transferência!', {
            action: {
              label: 'Visualizar texto',
              onClick: () => {
                setWhatsappText(res.data.text)
                setTextModalOpen(true)
              },
            },
          })
        } else {
          setWhatsappText(res.data.text)
          setTextModalOpen(true)
          toast.info('Resumo gerado! Copie usando o botão abaixo.')
        }
      } else {
        downloadBlob(res.data.blob, res.data.filename || `relatorio_rapido_${days}d.${fmt}`)
        toast.success(`Relatório ${fmt.toUpperCase()} gerado com sucesso!`)
      }
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao gerar relatório rápido')
    } finally {
      setGeneratingFmt(null)
    }
  }

  const handlePreview = async () => {
    setPreviewOpen(true)
    setPreviewLoading(true)
    setPreviewHtml('')
    try {
      const res = await reportsApi.generate(buildRequest('html', true))
      if (res.kind === 'blob') {
        setPreviewHtml(await res.data.blob.text())
      } else {
        setPreviewHtml(`<pre>${res.data.text}</pre>`)
      }
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao gerar pré-visualização')
      setPreviewOpen(false)
    } finally {
      setPreviewLoading(false)
    }
  }

  const p = selectedPreset?.filter_payload

  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="sm:max-w-lg max-w-[95vw] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold flex items-center gap-2">
              <Zap className="size-4 text-amber-500" />
              Relatório Rápido (Modo Reunião)
            </DialogTitle>
            <DialogDescription className="text-xs">
              Gere o relatório do período imediatamente sem precisar analisar ou marcar ocorrências antes.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-1 text-xs">
            {/* 1. Area / Preset Selection */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <label className="font-semibold flex items-center gap-1.5 text-foreground">
                  <Filter className="size-3.5 text-primary" />
                  Filtro Rápido / Área
                </label>
                {selectedPreset?.is_default && (
                  <Badge variant="outline" className="text-[10px]">
                    Padrão
                  </Badge>
                )}
              </div>
              <select
                value={selectedPresetId}
                onChange={(e) => {
                  setUserPickedPreset(true)
                  setSelectedPresetId(e.target.value)
                }}
                aria-label="Filtro Rápido / Área"
                className="w-full h-8 rounded-md border bg-background px-2 text-xs font-medium"
              >
                <option value="all">Sem filtro (Todas as áreas)</option>
                {presets.map((preset) => (
                  <option key={preset.id} value={preset.id}>
                    {preset.name}
                  </option>
                ))}
              </select>

              {p && (
                <div className="flex flex-wrap gap-1 pt-0.5">
                  {p.functional_locations_prefixes?.map((fl) => (
                    <Badge key={fl} variant="secondary" className="text-[10px] font-mono">
                      PF: {fl}
                    </Badge>
                  ))}
                  {p.arvores?.map((a) => (
                    <Badge key={a} variant="secondary" className="text-[10px] font-mono">
                      Árvore: {a}
                    </Badge>
                  ))}
                  {p.areas_operacionais?.map((area) => (
                    <Badge key={area} variant="secondary" className="text-[10px] font-mono text-primary">
                      Área: {area}
                    </Badge>
                  ))}
                  {p.specialties?.map((s) => (
                    <Badge key={s} variant="secondary" className="text-[10px]">
                      {s}
                    </Badge>
                  ))}
                  {p.planning_groups?.map((g) => (
                    <Badge key={g} variant="secondary" className="text-[10px] font-mono">
                      Grp: {g}
                    </Badge>
                  ))}
                  {p.turnos?.map((t) => (
                    <Badge key={t} variant="secondary" className="text-[10px]">
                      {t}
                    </Badge>
                  ))}
                  {p.only_pane && (
                    <Badge variant="destructive" className="text-[10px]">
                      Somente Pane
                    </Badge>
                  )}
                  {p.only_jump && (
                    <Badge variant="jump" className="text-[10px]">
                      Somente Jump
                    </Badge>
                  )}
                  {(p.only_relevant || p.only_analyze) && (
                    <Badge
                      variant="outline"
                      className={
                        ignoreTriage
                          ? 'text-[10px] line-through text-muted-foreground'
                          : 'text-[10px] border-primary/40 text-primary'
                      }
                    >
                      {p.only_relevant ? 'Relevantes' : 'Analisar'}
                      {ignoreTriage ? ' (ignorado)' : ''}
                    </Badge>
                  )}
                </div>
              )}
            </div>

            {/* 2. Rolling Days Stepper */}
            <div className="space-y-2 p-3 rounded-lg border bg-muted/25">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold flex items-center gap-1.5 text-foreground">
                  <Calendar className="size-3.5 text-primary" />
                  Janela de Dias Corridos
                </span>
                <div className="flex items-center gap-1">
                  {[1, 3, 7].map((q) => (
                    <Button
                      key={q}
                      type="button"
                      size="xs"
                      variant={days === q ? 'default' : 'outline'}
                      onClick={() => updateDays(q)}
                      className="h-6 px-2 text-[10px] font-mono"
                    >
                      {q}d
                    </Button>
                  ))}
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <Button
                    type="button"
                    size="icon"
                    variant="outline"
                    onClick={() => updateDays(days - 1)}
                    disabled={days <= 1}
                    aria-label="Diminuir dias"
                    className="size-7"
                  >
                    <Minus className="size-3.5" />
                  </Button>
                  <span className="min-w-[68px] text-center font-mono font-bold text-sm text-foreground">
                    {days} {days === 1 ? 'dia' : 'dias'}
                  </span>
                  <Button
                    type="button"
                    size="icon"
                    variant="outline"
                    onClick={() => updateDays(days + 1)}
                    disabled={days >= 30}
                    aria-label="Aumentar dias"
                    className="size-7"
                  >
                    <Plus className="size-3.5" />
                  </Button>
                </div>

                <select
                  value={dateMode}
                  onChange={(e) => setDateMode(e.target.value as DateMode)}
                  aria-label="Critério de data"
                  className="h-7 rounded-md border bg-background px-2 text-[11px] font-medium"
                >
                  <option value="atividade">Data: Abertura + Confirmação</option>
                  <option value="confirmacao">Data: Somente Confirmação</option>
                  <option value="abertura">Data: Somente Abertura</option>
                </select>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1.5 border-t border-border/50 text-[11px]">
                <span className="text-muted-foreground font-mono">
                  {loadingWindow
                    ? 'Calculando janela...'
                    : windowInfo?.label || 'Janela padrão do turno'}
                </span>
                <Badge variant="outline" className="font-mono text-[11px] gap-1">
                  {counting ? <Loader2 className="size-3 animate-spin" /> : null}
                  {matchingCount !== null ? `${matchingCount} ocorrência(s)` : 'Contando...'}
                </Badge>
              </div>
            </div>

            {/* 3. Tree/Date Ordering & Grouping */}
            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
              <div className="space-y-1 sm:col-span-7">
                <label className="text-[11px] font-semibold text-foreground block">
                  Ordenação
                </label>
                <select
                  value={sortKey}
                  onChange={(e) => updateSortKey(e.target.value as SortKey)}
                  aria-label="Ordenação"
                  className="w-full h-8 rounded-md border bg-background px-2 text-xs font-medium"
                >
                  {QUICK_SORT_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-1 sm:col-span-5">
                <label className="text-[11px] font-semibold text-foreground block">
                  Agrupamento
                </label>
                <select
                  value={groupingField}
                  onChange={(e) => updateGroupingField(e.target.value as GroupingField)}
                  aria-label="Agrupamento"
                  className="w-full h-8 rounded-md border bg-background px-2 text-xs font-medium"
                >
                  {QUICK_GROUP_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {/* 4. Visual / Print Layout Customizations */}
            <ReportLayoutControls
              value={visualPrefs}
              onChange={updateVisualPrefs}
              hasGrouping={groupingField !== 'none'}
              compact
            />

            {/* 5. Compact Field Toggles (Strict selected_fields control) */}
            <div className="space-y-1.5 p-2.5 rounded-lg border bg-muted/15">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold text-foreground">
                  Campos Exibidos ({chosenFieldKeys.length})
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setChosenFieldKeys(DEFAULT_QUICK_FIELDS)
                    try {
                      localStorage.setItem(QUICK_REPORT_FIELDS_KEY, JSON.stringify(DEFAULT_QUICK_FIELDS))
                    } catch {}
                  }}
                  className="text-[10px] text-primary hover:underline cursor-pointer"
                >
                  Restaurar padrão
                </button>
              </div>
              <div className="flex flex-wrap gap-1">
                {QUICK_FIELD_OPTIONS.map((opt) => {
                  const active = chosenFieldKeys.includes(opt.key)
                  return (
                    <button
                      key={opt.key}
                      type="button"
                      aria-pressed={active}
                      onClick={() => toggleQuickField(opt.key)}
                      className={
                        active
                          ? 'px-2 py-0.5 rounded text-[10px] font-semibold border bg-primary/15 border-primary/50 text-primary cursor-pointer'
                          : 'px-2 py-0.5 rounded text-[10px] border bg-background border-border text-muted-foreground hover:text-foreground cursor-pointer'
                      }
                    >
                      {opt.label}
                    </button>
                  )
                })}
              </div>
            </div>

            {/* 6. Report Identity & Header Overrides */}
            <ReportBrandingFields
              value={branding}
              onChange={setBranding}
              logoDataUrl={logoDataUrl}
              headerTitle={customTitle}
              onHeaderTitleChange={setCustomTitle}
              headerTitlePlaceholder={headerTitle}
              subtitle={customSubtitle}
              onSubtitleChange={setCustomSubtitle}
              subtitlePlaceholder={subtitle}
              compact
            />

            {/* 7. Agile Triage Bypass Toggle */}
            <label className="flex items-start gap-2 p-2.5 rounded-md border bg-card cursor-pointer hover:bg-muted/30">
              <input
                type="checkbox"
                checked={ignoreTriage}
                onChange={(e) => setIgnoreTriage(e.target.checked)}
                className="size-3.5 mt-0.5"
              />
              <div className="space-y-0.5">
                <span className="font-semibold text-foreground block">
                  Modo ágil: ignorar filtros de triagem (Analisar/Relevante)
                </span>
                <span className="text-[11px] text-muted-foreground block">
                  Inclui todas as ocorrências da área no período sem exigir marcação prévia.
                </span>
              </div>
            </label>

            {/* 4. 1-Click Actions */}
            <div className="space-y-2 pt-1">
              <Button
                type="button"
                variant="outline"
                onClick={handlePreview}
                disabled={Boolean(generatingFmt) || previewLoading || !windowInfo}
                className="w-full h-8 text-xs font-semibold border-primary/50 text-primary hover:bg-primary/10"
              >
                {previewLoading ? (
                  <Loader2 className="size-3.5 animate-spin mr-1.5" />
                ) : (
                  <Eye className="size-3.5 mr-1.5" />
                )}
                Pré-visualizar (HTML)
              </Button>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <Button
                  type="button"
                  size="sm"
                  onClick={() => handleGenerate('pdf')}
                  disabled={Boolean(generatingFmt) || !windowInfo}
                  className="bg-red-700 hover:bg-red-800 text-white text-xs font-semibold"
                >
                  {generatingFmt === 'pdf' ? (
                    <Loader2 className="size-3.5 animate-spin mr-1" />
                  ) : (
                    <FileText className="size-3.5 mr-1" />
                  )}
                  PDF
                </Button>

                <Button
                  type="button"
                  size="sm"
                  onClick={() => handleGenerate('xlsx')}
                  disabled={Boolean(generatingFmt) || !windowInfo}
                  className="bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-semibold"
                >
                  {generatingFmt === 'xlsx' ? (
                    <Loader2 className="size-3.5 animate-spin mr-1" />
                  ) : (
                    <FileSpreadsheet className="size-3.5 mr-1" />
                  )}
                  Excel
                </Button>

                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => handleGenerate('csv')}
                  disabled={Boolean(generatingFmt) || !windowInfo}
                  className="text-xs font-semibold"
                >
                  {generatingFmt === 'csv' ? (
                    <Loader2 className="size-3.5 animate-spin mr-1" />
                  ) : (
                    <Database className="size-3.5 mr-1" />
                  )}
                  CSV
                </Button>

                <Button
                  type="button"
                  size="sm"
                  onClick={() => handleGenerate('whatsapp')}
                  disabled={Boolean(generatingFmt) || !windowInfo}
                  className="bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold"
                >
                  {generatingFmt === 'whatsapp' ? (
                    <Loader2 className="size-3.5 animate-spin mr-1" />
                  ) : (
                    <MessageSquare className="size-3.5 mr-1" />
                  )}
                  WhatsApp
                </Button>
              </div>
            </div>
          </div>

          <DialogFooter>
            <Button type="button" variant="ghost" size="sm" onClick={() => onOpenChange(false)}>
              Fechar
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ReportPreviewDialog
        open={previewOpen}
        onOpenChange={setPreviewOpen}
        title={headerTitle}
        htmlContent={previewHtml}
        metaBadges={formatLayoutMetaBadges(visualPrefs, groupingField !== 'none')}
        loading={previewLoading}
        exporting={Boolean(generatingFmt)}
        filenameBase={`relatorio_rapido_${days}d`}
        onDownloadPdf={() => handleGenerate('pdf')}
        onDownloadXlsx={() => handleGenerate('xlsx')}
        onDownloadHtml={() => handleGenerate('html')}
      />

      <Dialog open={textModalOpen} onOpenChange={setTextModalOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold">Resumo WhatsApp / Teams</DialogTitle>
            <DialogDescription className="text-xs">
              Copie o resumo formatado abaixo para enviar na reunião.
            </DialogDescription>
          </DialogHeader>
          <div className="p-3 bg-muted/60 rounded-md border font-mono text-[11px] whitespace-pre-wrap max-h-80 overflow-y-auto leading-relaxed">
            {whatsappText}
          </div>
          <DialogFooter>
            <Button variant="ghost" size="sm" onClick={() => setTextModalOpen(false)}>
              Fechar
            </Button>
            <Button
              size="sm"
              onClick={async () => {
                if (await copyToClipboard(whatsappText)) {
                  toast.success('Copiado!')
                  setTextModalOpen(false)
                }
              }}
            >
              <Copy className="size-3.5 mr-1.5" /> Copiar
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
