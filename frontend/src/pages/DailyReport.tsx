import React, { useEffect, useMemo, useState } from 'react'
import { dailyApi, dashboardsApi, documentsApi, occurrencesApi, presetsApi, reportsApi } from '@/api'
import { filtersToReportJson } from '@/api/filters'
import type {
  DailyMode,
  DailyWindow,
  DateMode,
  ExportFormat,
  Kpis,
  OccurrenceFilters,
  PdfDocument,
  Preset,
  SortKey,
} from '@/api/types'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Occurrences } from './Occurrences'
import { FilterSidebar } from '@/components/filters/FilterSidebar'
import { useWorkspaceLayout } from '@/context/WorkspaceLayoutContext'
import {
  applyPresetToFilters,
  clearPresetFromFilters,
  countActiveFilters,
  PREFERRED_PRESET_KEY,
} from '@/lib/presets'
import {
  AlertTriangle,
  Calendar,
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  Copy,
  Database,
  Download,
  Eye,
  FileCode2,
  FileSpreadsheet,
  FileText,
  Filter,
  Flame,
  Globe,
  Layers,
  Loader2,
  Maximize2,
  MessageSquare,
  Minimize2,
  OctagonAlert,
  Presentation,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Star,
  X,
  Zap,
} from 'lucide-react'
import { toast } from 'sonner'
import { cn, copyToClipboard, downloadBlob } from '@/lib/utils'
import { QuickbarPresetSelect } from '@/components/filters/QuickbarPresetSelect'
import { PresetManagerModal } from '@/components/presets/PresetManagerModal'
import { ReportPreviewDialog } from '@/components/reports/ReportPreviewDialog'

const DAILY_DATE_MODE_KEY = 'atc_daily_date_mode_v1'

export function DailyReport() {
  const {
    filterPanelMode,
    toggleFilterPanel,
    headerCollapsed,
    toggleHeader,
    focusMode,
    toggleFocusMode,
  } = useWorkspaceLayout()

  // Routine mode states
  const [mode, setMode] = useState<DailyMode>(() => {
    return (localStorage.getItem('atc_daily_routine_mode') as DailyMode) || 'last24'
  })
  const [dateMode, setDateMode] = useState<DateMode>(() => {
    const saved = localStorage.getItem(DAILY_DATE_MODE_KEY) as DateMode | null
    return saved && ['atividade', 'abertura', 'confirmacao'].includes(saved) ? saved : 'atividade'
  })
  const [accumDays, setAccumDays] = useState<number>(3)
  const [refDate, setRefDate] = useState<string>('')
  const [windowInfo, setWindowInfo] = useState<DailyWindow | null>(null)
  const [windowReady, setWindowReady] = useState<boolean>(false)
  const [dailySort, setDailySort] = useState<SortKey>('abertura_desc')
  const [kpiRefreshTick, setKpiRefreshTick] = useState(0)

  // Document selection for "Por PDF" mode
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([])
  const [recentDocs, setRecentDocs] = useState<PdfDocument[]>([])
  const [docPickerOpen, setDocPickerOpen] = useState(false)

  // Active user filters
  const [filters, setFilters] = useState<OccurrenceFilters>({})
  const [presets, setPresets] = useState<Preset[]>([])
  const [presetCounts, setPresetCounts] = useState<Record<string, number>>({})
  const [totalCountInWindow, setTotalCountInWindow] = useState<number>(0)
  const [kpis, setKpis] = useState<Kpis | null>(null)
  const [managerOpen, setManagerOpen] = useState(false)
  const [selectedPresetToEdit, setSelectedPresetToEdit] = useState<Preset | null | undefined>(undefined)

  // 1. Load Presets
  const loadPresets = async () => {
    try {
      const list = await presetsApi.list()
      const quick = list.filter((p) => p.show_in_quickbar)
      setPresets(quick)

      // Auto-apply saved preferred preset if no filter active
      const savedId = localStorage.getItem(PREFERRED_PRESET_KEY)
      if (savedId && !filters.preset_id) {
        const found = quick.find((p) => p.id === savedId)
        if (found) {
          setFilters((prev) => applyPresetToFilters(prev, found))
        }
      }
    } catch {
      // Ignored
    }
  }

  useEffect(() => {
    loadPresets()

    const onPresetsChanged = () => loadPresets()
    window.addEventListener('atc:presets-changed', onPresetsChanged)
    return () => window.removeEventListener('atc:presets-changed', onPresetsChanged)
  }, [])

  // 2. Fetch recent PDF documents for "Por PDF" selector
  useEffect(() => {
    documentsApi
      .list(30, 0)
      .then((res) => {
        setRecentDocs(res.items || [])
      })
      .catch(() => {})
  }, [])

  // Subscribe to occurrence updates to refresh live KPI/Reunião counts
  useEffect(() => {
    const onOccUpdated = () => setKpiRefreshTick((t) => t + 1)
    window.addEventListener('atc:occurrence-updated', onOccUpdated)
    return () => window.removeEventListener('atc:occurrence-updated', onOccUpdated)
  }, [])

  // 3. Resolve daily window only when window parameters change (never reset windowInfo on KPI-only refreshes)
  useEffect(() => {
    let active = true

    async function fetchWindow() {
      if (selectedDocIds.length > 0) {
        setWindowInfo(null)
        setWindowReady(true)
        return
      }
      try {
        const win = await dailyApi.window(mode, accumDays, refDate || undefined)
        if (!active) return
        setWindowInfo((prev) =>
          prev && prev.start === win.start && prev.end === win.end && prev.label === win.label
            ? prev
            : win
        )
      } catch {
        // Fallback
      } finally {
        if (active) setWindowReady(true)
      }
    }

    fetchWindow()
    return () => {
      active = false
    }
  }, [mode, accumDays, refDate, selectedDocIds])

  // 4. Fetch real-time counts and KPIs for the active window or selected PDFs
  useEffect(() => {
    if (!windowReady) return
    let active = true

    const baseCriteria: OccurrenceFilters = {}
    if (selectedDocIds.length > 0) {
      baseCriteria.document_ids = selectedDocIds
    } else if (windowInfo) {
      baseCriteria.start = windowInfo.start
      baseCriteria.end = windowInfo.end
      baseCriteria.date_mode = dateMode
    }

    dashboardsApi
      .kpis(baseCriteria)
      .then((data) => {
        if (active) setKpis(data)
      })
      .catch(() => {})

    occurrencesApi
      .counts(baseCriteria)
      .then((data) => {
        if (!active) return
        setTotalCountInWindow(data.total)
        const countMap: Record<string, number> = {}
        for (const item of data.presets || []) {
          countMap[item.preset_id] = item.count
        }
        setPresetCounts(countMap)
      })
      .catch(() => {})

    return () => {
      active = false
    }
  }, [windowReady, windowInfo, dateMode, selectedDocIds, presets, kpiRefreshTick])

  // Preset Handlers
  const handlePresetSelect = (preset: Preset) => {
    try {
      localStorage.setItem(PREFERRED_PRESET_KEY, preset.id)
    } catch {}
    setFilters(applyPresetToFilters(filters, preset))
    toast.success(`Foco rápido: ${preset.name}`, {
      description: 'Filtro preferencial fixado e aplicado.',
    })
  }

  const handleClearActivePreset = () => {
    try {
      localStorage.removeItem(PREFERRED_PRESET_KEY)
    } catch {}
    setFilters(clearPresetFromFilters(filters))
    toast.info('Foco rápido desativado')
  }

  // Toggle routine mode
  const handleModeChange = (newMode: DailyMode) => {
    setMode(newMode)
    setSelectedDocIds([])
    try {
      localStorage.setItem('atc_daily_routine_mode', newMode)
    } catch {}
  }

  const handleDateModeChange = (newDateMode: DateMode) => {
    setDateMode(newDateMode)
    try {
      localStorage.setItem(DAILY_DATE_MODE_KEY, newDateMode)
    } catch {}
  }

  const toggleDocSelection = (docId: string) => {
    setSelectedDocIds((prev) => {
      if (prev.includes(docId)) {
        return prev.filter((id) => id !== docId)
      }
      return [...prev, docId]
    })
  }

  const toggleMetricFilter = (key: 'only_pane' | 'only_jump' | 'only_relevant' | 'only_meeting') => {
    setFilters((prev) => ({
      ...prev,
      [key]: prev[key] ? undefined : true,
    }))
  }

  // Merge Routine Window into Query Filters (memoized to prevent unnecessary child refetches/page resets)
  const computedFilters: OccurrenceFilters = useMemo(() => {
    const merged: OccurrenceFilters = {
      ...filters,
      sort: dailySort,
    }
    if (selectedDocIds.length > 0) {
      merged.document_ids = selectedDocIds
      delete merged.start
      delete merged.end
      delete merged.date_mode
    } else if (windowInfo) {
      merged.start = windowInfo.start
      merged.end = windowInfo.end
      merged.date_mode = dateMode
    }
    return merged
  }, [filters, dailySort, selectedDocIds, windowInfo, dateMode])

  const [exporting, setExporting] = useState<boolean>(false)
  const [textModalOpen, setTextModalOpen] = useState<boolean>(false)
  const [exportedText, setExportedText] = useState<string>('')
  const [reportFieldKeys, setReportFieldKeys] = useState<string[]>([])
  const [previewOpen, setPreviewOpen] = useState<boolean>(false)
  const [previewHtml, setPreviewHtml] = useState<string>('')
  const [previewTitle, setPreviewTitle] = useState<string>('Pré-visualização — Relatório Diário ATC')
  const [previewScope, setPreviewScope] = useState<'all' | 'meeting'>('all')
  const [previewLoading, setPreviewLoading] = useState<boolean>(false)

  useEffect(() => {
    reportsApi
      .fields()
      .then((list) => setReportFieldKeys(list.map((f) => f.key)))
      .catch(() => {})
  }, [])

  const dailyExportFields = useMemo(() => {
    const keySet = new Set(reportFieldKeys)
    const hasGranularDesc =
      keySet.size === 0 ||
      keySet.has('descricao_notificacao') ||
      keySet.has('texto_confirmacao')

    const narrativeFields = hasGranularDesc
      ? [
          ...(keySet.size === 0 || keySet.has('descricao_notificacao') ? ['descricao_notificacao'] : []),
          ...(keySet.size === 0 || keySet.has('texto_confirmacao') ? ['texto_confirmacao'] : []),
        ]
      : ['descricoes_longas']

    return [
      'nota_ordem',
      ...(keySet.size === 0 || keySet.has('area_operacional') ? ['area_operacional'] : []),
      'posicao_funcional',
      'titulo_resumo',
      ...narrativeFields,
      'tipo',
      'turno_abertura',
      'datas_cronologia',
      'pane',
      'jump',
      'defeito_causa',
      'status_atc',
      'executantes_hh',
      'comentarios_atc',
    ]
  }, [reportFieldKeys])

  const buildDailyContextLabel = () => {
    if (selectedDocIds.length > 0) {
      const names = recentDocs
        .filter((d) => selectedDocIds.includes(d.id))
        .map((d) => d.filename)
      return names.length === 1
        ? names[0]
        : names.length > 1
          ? `${names.length} PDFs (${names[0]}, ...)`
          : `${selectedDocIds.length} PDF(s)`
    }
    return windowInfo?.label || 'ATC Vision'
  }

  const buildDailyHeaderTitle = (scopeOverride: 'all' | 'meeting') => {
    const prefix = scopeOverride === 'meeting' ? 'Pauta Reunião Diária ATC' : 'Relatório Diário ATC'
    return `${prefix} — ${buildDailyContextLabel()}`
  }

  const handlePreviewDaily = async (scopeOverride: 'all' | 'meeting' = 'all') => {
    const headerTitle = buildDailyHeaderTitle(scopeOverride)
    setPreviewTitle(headerTitle)
    setPreviewScope(scopeOverride)
    setPreviewOpen(true)
    setPreviewLoading(true)
    setPreviewHtml('')
    try {
      const res = await reportsApi.generate({
        header_title: headerTitle,
        subtitle: windowInfo?.label || buildDailyContextLabel(),
        selected_fields: dailyExportFields,
        format: 'html',
        scope: scopeOverride,
        filters: filtersToReportJson(computedFilters),
        include_atc_comments: true,
        orientation: 'landscape',
        layout_mode: 'auto',
        show_kpis: true,
        page_break_per_group: false,
        hide_empty_fields: false,
        preview: true,
      })
      if (res.kind === 'blob') {
        setPreviewHtml(await res.data.blob.text())
      } else {
        setPreviewHtml(`<pre>${res.data.text}</pre>`)
      }
    } catch (err: any) {
      toast.error(err.message || 'Erro ao pré-visualizar relatório')
      setPreviewOpen(false)
    } finally {
      setPreviewLoading(false)
    }
  }

  const handleExportDaily = async (
    fmt: ExportFormat,
    scopeOverride: 'all' | 'meeting' = 'all'
  ) => {
    setExporting(true)
    try {
      const headerTitle = buildDailyHeaderTitle(scopeOverride)

      const res = await reportsApi.generate({
        header_title: headerTitle,
        subtitle: windowInfo?.label || buildDailyContextLabel(),
        selected_fields: dailyExportFields,
        format: fmt,
        scope: scopeOverride,
        filters: filtersToReportJson(computedFilters),
        include_atc_comments: true,
        orientation: 'landscape',
        layout_mode: 'auto',
        show_kpis: true,
        page_break_per_group: false,
        hide_empty_fields: false,
      })

      if (res.kind === 'json') {
        const copied = await copyToClipboard(res.data.text)
        if (copied) {
          toast.success(
            scopeOverride === 'meeting'
              ? 'Pauta da Reunião copiada para a área de transferência!'
              : fmt === 'markdown'
                ? 'Markdown copiado para a área de transferência!'
                : 'Resumo de turno copiado para a área de transferência!',
            {
              action: {
                label: 'Visualizar texto',
                onClick: () => {
                  setExportedText(res.data.text)
                  setTextModalOpen(true)
                },
              },
            }
          )
        } else {
          setExportedText(res.data.text)
          setTextModalOpen(true)
          toast.info('Texto gerado! Copie usando o botão abaixo.')
        }
      } else {
        const fallbackName = `${scopeOverride === 'meeting' ? 'pauta_reuniao' : 'relatorio_diario'}_atc.${fmt}`
        downloadBlob(res.data.blob, res.data.filename || fallbackName)
        toast.success(`Relatório ${fmt.toUpperCase()} exportado com sucesso!`)
      }
    } catch (err: any) {
      toast.error(err.message || 'Erro ao exportar relatório')
    } finally {
      setExporting(false)
    }
  }

  const handleClearMeetingAgenda = async () => {
    try {
      const scopeFilters: OccurrenceFilters = {}
      if (selectedDocIds.length > 0) {
        scopeFilters.document_ids = selectedDocIds
      } else if (windowInfo?.start || windowInfo?.end) {
        scopeFilters.start = windowInfo.start
        scopeFilters.end = windowInfo.end
        scopeFilters.date_mode = dateMode
      }
      const res = await occurrencesApi.clearMeetingHighlights(scopeFilters)
      toast.success(res.message)
      if (filters.only_meeting) {
        setFilters((prev) => ({ ...prev, only_meeting: undefined }))
      }
      setKpiRefreshTick((t) => t + 1)
    } catch {
      toast.error('Erro ao limpar pauta de reunião')
    }
  }

  const activeFiltersCount = countActiveFilters(filters)
  const isDocFiltered = selectedDocIds.length > 0
  const activePreset = presets.find((p) => p.id === filters.preset_id)

  const renderExportMenuContent = () => (
    <DropdownMenuContent align="end" className="w-72 text-xs">
      <DropdownMenuLabel className="text-[10px] uppercase tracking-wider text-muted-foreground">
        Rotina Completa (Filtros Atuais)
      </DropdownMenuLabel>
      <DropdownMenuItem onClick={() => handlePreviewDaily('all')} className="gap-2 cursor-pointer">
        <Eye className="size-4 text-primary" />
        <div className="flex flex-col">
          <span className="font-semibold text-primary">Pré-visualizar Relatório</span>
          <span className="text-[10px] text-muted-foreground">Inspecionar HTML, Nota, Ordem e Confirmações</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem onClick={() => handleExportDaily('pdf', 'all')} className="gap-2 cursor-pointer">
        <FileText className="size-4 text-red-500" />
        <div className="flex flex-col">
          <span className="font-semibold">Relatório em PDF</span>
          <span className="text-[10px] text-muted-foreground">Layout executivo A4 completo</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem onClick={() => handleExportDaily('xlsx', 'all')} className="gap-2 cursor-pointer">
        <FileSpreadsheet className="size-4 text-emerald-600" />
        <div className="flex flex-col">
          <span className="font-semibold">Planilha Excel (.xlsx)</span>
          <span className="text-[10px] text-muted-foreground">Com autofiltro, KPIs e dados SAP</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem onClick={() => handleExportDaily('html', 'all')} className="gap-2 cursor-pointer">
        <Globe className="size-4 text-indigo-500" />
        <div className="flex flex-col">
          <span className="font-semibold">Arquivo HTML Interativo</span>
          <span className="text-[10px] text-muted-foreground">Página responsiva pronta para impressão</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem onClick={() => handleExportDaily('csv', 'all')} className="gap-2 cursor-pointer">
        <Database className="size-4 text-blue-500" />
        <div className="flex flex-col">
          <span className="font-semibold">Arquivo CSV</span>
          <span className="text-[10px] text-muted-foreground">UTF-8 estruturado</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem onClick={() => handleExportDaily('json', 'all')} className="gap-2 cursor-pointer">
        <FileCode2 className="size-4 text-slate-500" />
        <div className="flex flex-col">
          <span className="font-semibold">Arquivo JSON</span>
          <span className="text-[10px] text-muted-foreground">Exportação estruturada para integração</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem onClick={() => handleExportDaily('whatsapp', 'all')} className="gap-2 cursor-pointer">
        <MessageSquare className="size-4 text-emerald-500" />
        <div className="flex flex-col">
          <span className="font-semibold">Copiar p/ WhatsApp / Teams</span>
          <span className="text-[10px] text-muted-foreground">Texto formatado com emojis</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem onClick={() => handleExportDaily('markdown', 'all')} className="gap-2 cursor-pointer">
        <FileText className="size-4 text-sky-500" />
        <div className="flex flex-col">
          <span className="font-semibold">Copiar em Markdown</span>
          <span className="text-[10px] text-muted-foreground">Documentação e atas</span>
        </div>
      </DropdownMenuItem>

      <DropdownMenuSeparator />
      <DropdownMenuLabel className="text-[10px] uppercase tracking-wider text-violet-500">
        Pauta da Reunião Diária ({kpis?.meeting_count || 0})
      </DropdownMenuLabel>
      <DropdownMenuItem
        disabled={!kpis?.meeting_count}
        onClick={() => handlePreviewDaily('meeting')}
        className="gap-2 cursor-pointer"
      >
        <Eye className="size-4 text-violet-500" />
        <div className="flex flex-col">
          <span className="font-semibold">Pré-visualizar Pauta (HTML)</span>
          <span className="text-[10px] text-muted-foreground">Revisar itens destacados antes de baixar</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem
        disabled={!kpis?.meeting_count}
        onClick={() => handleExportDaily('pdf', 'meeting')}
        className="gap-2 cursor-pointer"
      >
        <Presentation className="size-4 text-violet-500" />
        <div className="flex flex-col">
          <span className="font-semibold">PDF Somente Pauta da Reunião</span>
          <span className="text-[10px] text-muted-foreground">Apenas registros destacados</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem
        disabled={!kpis?.meeting_count}
        onClick={() => handleExportDaily('xlsx', 'meeting')}
        className="gap-2 cursor-pointer"
      >
        <FileSpreadsheet className="size-4 text-violet-500" />
        <div className="flex flex-col">
          <span className="font-semibold">Excel Pauta da Reunião</span>
          <span className="text-[10px] text-muted-foreground">Planilha dos itens destacados</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem
        disabled={!kpis?.meeting_count}
        onClick={() => handleExportDaily('html', 'meeting')}
        className="gap-2 cursor-pointer"
      >
        <Globe className="size-4 text-violet-500" />
        <div className="flex flex-col">
          <span className="font-semibold">HTML Pauta da Reunião</span>
          <span className="text-[10px] text-muted-foreground">Versão web / impressão da pauta</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem
        disabled={!kpis?.meeting_count}
        onClick={() => handleExportDaily('csv', 'meeting')}
        className="gap-2 cursor-pointer"
      >
        <Database className="size-4 text-violet-500" />
        <div className="flex flex-col">
          <span className="font-semibold">CSV Pauta da Reunião</span>
          <span className="text-[10px] text-muted-foreground">Dados estruturados da pauta</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem
        disabled={!kpis?.meeting_count}
        onClick={() => handleExportDaily('whatsapp', 'meeting')}
        className="gap-2 cursor-pointer"
      >
        <MessageSquare className="size-4 text-violet-500" />
        <div className="flex flex-col">
          <span className="font-semibold">WhatsApp Pauta da Reunião</span>
          <span className="text-[10px] text-muted-foreground">Resumo dos itens selecionados</span>
        </div>
      </DropdownMenuItem>
      <DropdownMenuItem
        disabled={!kpis?.meeting_count}
        onClick={() => handleExportDaily('markdown', 'meeting')}
        className="gap-2 cursor-pointer"
      >
        <FileText className="size-4 text-violet-500" />
        <div className="flex flex-col">
          <span className="font-semibold">Markdown Pauta da Reunião</span>
          <span className="text-[10px] text-muted-foreground">Ata em Markdown dos itens destacados</span>
        </div>
      </DropdownMenuItem>
      {(kpis?.meeting_count || 0) > 0 && (
        <DropdownMenuItem
          onClick={handleClearMeetingAgenda}
          className="gap-2 cursor-pointer text-amber-600 dark:text-amber-400"
        >
          <RotateCcw className="size-4" />
          <span className="font-semibold">Limpar Pauta da Reunião</span>
        </DropdownMenuItem>
      )}
    </DropdownMenuContent>
  )

  return (
    <div className="flex h-full w-full overflow-hidden bg-background">
      {/* Left Collapsible Filter Sidebar (Area/Specialty/FunctionalLocation) */}
      <FilterSidebar
        filters={filters}
        onChange={setFilters}
        showPeriod={false}
      />

      <div className="flex-1 flex flex-col h-full overflow-hidden min-w-0">
        {/* ================= TOP COCKPIT (COLLAPSED vs STREAMLINED EXPANDED) ================= */}
        <div className="border-b bg-card shrink-0 select-none transition-all">
          {headerCollapsed ? (
            /* ---------------- MINIMAL COLLAPSED BAR (32px) ---------------- */
            <div className="h-8 px-3 flex items-center justify-between text-xs gap-2">
              <div className="flex items-center gap-2 overflow-x-auto scrollbar-none py-0.5">
                {/* Filter Sidebar Toggle Button */}
                <Button
                  variant="outline"
                  size="xs"
                  onClick={toggleFilterPanel}
                  className={cn(
                    'h-6 px-2 text-[11px] font-semibold gap-1 shrink-0',
                    filterPanelMode === 'pinned' && 'bg-primary/10 border-primary/40 text-primary'
                  )}
                  title="Abrir ou fixar filtros da área na esquerda (Ctrl+Shift+F)"
                >
                  <SlidersHorizontal className="size-3 text-primary" />
                  <span>Filtros</span>
                  {activeFiltersCount > 0 && (
                    <span className="size-4 rounded-full bg-primary text-primary-foreground text-[9px] font-bold flex items-center justify-center">
                      {activeFiltersCount}
                    </span>
                  )}
                </Button>

                {/* Active Routine Badge */}
                <span className="font-semibold text-foreground shrink-0 flex items-center gap-1.5 font-mono text-[11px]">
                  <Calendar className="size-3 text-primary" />
                  <span>
                    {isDocFiltered ? `Filtrando ${selectedDocIds.length} PDF(s)` : windowInfo?.label?.split('—')[0]?.trim() || '24h'}
                  </span>
                </span>

                {/* Active preset pill */}
                {activePreset && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-primary text-primary-foreground text-[10px] font-bold shrink-0 shadow-2xs">
                    <span>{activePreset.name}</span>
                    <button
                      type="button"
                      onClick={handleClearActivePreset}
                      className="hover:bg-primary-foreground/20 rounded p-0.5 cursor-pointer"
                      title="Desativar foco"
                    >
                      <X className="size-2.5" />
                    </button>
                  </span>
                )}

                {/* KPI badges summary */}
                {kpis && (
                  <div className="hidden md:flex items-center gap-1.5 text-[11px] text-muted-foreground shrink-0 ml-1">
                    {(kpis.meeting_count || 0) > 0 && (
                      <button
                        type="button"
                        onClick={() => toggleMetricFilter('only_meeting')}
                        className={cn(
                          'inline-flex items-center gap-1 px-1.5 py-0.5 rounded font-semibold cursor-pointer border transition-colors',
                          filters.only_meeting
                            ? 'bg-violet-500/20 text-violet-600 dark:text-violet-300 border-violet-500/40'
                            : 'border-transparent text-violet-600 dark:text-violet-400 hover:bg-violet-500/10'
                        )}
                      >
                        • {kpis.meeting_count} Reunião
                      </button>
                    )}
                    {kpis.pane_count > 0 && (
                      <span className="text-red-500 font-semibold" title="Ocorrências com PANE (Perda de Produção)">
                        • {kpis.pane_count} Panes (Perda Prod.)
                      </span>
                    )}
                    {kpis.jump_count > 0 && (
                      <span className="text-amber-600 dark:text-amber-400 font-semibold">
                        • {kpis.jump_count} Jumps
                      </span>
                    )}
                  </div>
                )}
              </div>

              {/* Right controls */}
              <div className="flex items-center gap-1 shrink-0">
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button
                      variant="ghost"
                      size="xs"
                      disabled={exporting}
                      className="h-6 text-[10px] gap-1 px-2 text-primary font-semibold hover:bg-muted"
                      title="Exportar Relatório Diário de Turno (PDF, Excel, WhatsApp)"
                    >
                      {exporting ? (
                        <Loader2 className="size-3 animate-spin text-primary" />
                      ) : (
                        <Download className="size-3 text-primary" />
                      )}
                      <span className="hidden sm:inline">Exportar</span>
                      <ChevronDown className="size-2.5 text-muted-foreground" />
                    </Button>
                  </DropdownMenuTrigger>
                  {renderExportMenuContent()}
                </DropdownMenu>

                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button
                      variant="ghost"
                      size="xs"
                      onClick={toggleFocusMode}
                      className={cn(
                        'h-6 text-[10px] gap-1 px-2',
                        focusMode ? 'text-primary font-bold bg-primary/10' : 'text-muted-foreground'
                      )}
                    >
                      {focusMode ? <Minimize2 className="size-3" /> : <Maximize2 className="size-3" />}
                      <span className="hidden lg:inline">{focusMode ? 'Sair do Foco' : 'Modo Foco'}</span>
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom" className="text-xs">
                    {focusMode ? 'Restaurar menus normais (Esc ou Ctrl+.)' : 'Ocultar tudo para leitura máxima (Ctrl+.)'}
                  </TooltipContent>
                </Tooltip>

                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button
                      variant="ghost"
                      size="xs"
                      onClick={toggleHeader}
                      className="h-6 text-[10px] gap-1 px-2 text-primary font-bold hover:bg-muted"
                    >
                      <ChevronDown className="size-3.5" />
                      <span className="hidden sm:inline">Expandir Topo</span>
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom" className="text-xs">
                    Expandir cockpit da rotina diária (Ctrl+Shift+H)
                  </TooltipContent>
                </Tooltip>
              </div>
            </div>
          ) : (
            /* ---------------- EXPANDED COCKPIT (Ultra-Clean Non-Wrapping Rows) ---------------- */
            <div className="p-2 space-y-2">
              {/* Row 1: Routine Selector & Date Reference & Sidebar Controls */}
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                {/* Window Mode Segmented Pills */}
                <div className="flex items-center gap-1 overflow-x-auto pb-0.5 sm:pb-0 scrollbar-none w-full sm:w-auto">
                  <span className="text-xs font-bold text-foreground mr-1 flex items-center gap-1.5 shrink-0">
                    <Calendar className="size-3.5 text-primary" />
                    <span className="hidden sm:inline">Rotina Diária:</span>
                    <span className="sm:hidden">Rotina:</span>
                  </span>

                  <Button
                    size="xs"
                    variant={mode === 'last24' && selectedDocIds.length === 0 ? 'default' : 'outline'}
                    onClick={() => handleModeChange('last24')}
                    className={cn(
                      'shrink-0 text-xs font-semibold h-7 px-2',
                      mode === 'last24' && selectedDocIds.length === 0 && 'shadow-xs'
                    )}
                  >
                    Último Turno (24h)
                  </Button>

                  <Button
                    size="xs"
                    variant={mode === 'weekend' && selectedDocIds.length === 0 ? 'default' : 'outline'}
                    onClick={() => handleModeChange('weekend')}
                    className={cn(
                      'shrink-0 text-xs font-semibold h-7 px-2',
                      mode === 'weekend' && selectedDocIds.length === 0 && 'shadow-xs'
                    )}
                  >
                    Pós-FDS (Sex→Seg)
                  </Button>

                  <Button
                    size="xs"
                    variant={mode === 'days' && selectedDocIds.length === 0 ? 'default' : 'outline'}
                    onClick={() => handleModeChange('days')}
                    className={cn(
                      'shrink-0 text-xs font-semibold h-7 px-2',
                      mode === 'days' && selectedDocIds.length === 0 && 'shadow-xs'
                    )}
                  >
                    Pós-Feriado ({accumDays}d)
                  </Button>

                  {mode === 'days' && selectedDocIds.length === 0 && (
                    <Input
                      type="number"
                      min={1}
                      max={30}
                      value={accumDays}
                      onChange={(e) => {
                        const v = Math.min(30, Math.max(1, Number(e.target.value) || 1))
                        setAccumDays(v)
                      }}
                      title="Quantidade de dias acumulados (1 a 30)"
                      className="h-7 w-14 text-xs font-mono text-center px-1 bg-background shrink-0"
                    />
                  )}

                  <Button
                    size="xs"
                    variant={mode === 'all' && selectedDocIds.length === 0 ? 'default' : 'outline'}
                    onClick={() => handleModeChange('all')}
                    className={cn(
                      'shrink-0 text-xs font-semibold gap-1 h-7 px-2',
                      mode === 'all' && selectedDocIds.length === 0 && 'shadow-xs'
                    )}
                    title="Visualiza todo o acervo histórico sem corte de data"
                  >
                    <Database className="size-3" />
                    <span>Histórico</span>
                  </Button>

                  {/* Document Picker Toggle */}
                  <div className="relative shrink-0">
                    <Button
                      size="xs"
                      variant={selectedDocIds.length > 0 ? 'default' : 'outline'}
                      onClick={() => setDocPickerOpen(!docPickerOpen)}
                      className="gap-1 text-xs font-semibold h-7 px-2"
                    >
                      <FileText className="size-3" />
                      <span>Por PDF {selectedDocIds.length > 0 && `(${selectedDocIds.length})`}</span>
                      <ChevronDown className="size-3 opacity-60" />
                    </Button>

                    {docPickerOpen && (
                      <div className="absolute left-0 sm:left-auto sm:right-0 top-8 z-40 w-72 rounded-xl border bg-popover p-2 shadow-xl text-xs space-y-1 max-h-64 overflow-y-auto">
                        <div className="flex items-center justify-between pb-1.5 border-b border-border/60">
                          <span className="font-bold text-[11px] text-foreground">Relatórios Recentes:</span>
                          {selectedDocIds.length > 0 && (
                            <button
                              onClick={() => setSelectedDocIds([])}
                              className="text-[10px] text-primary hover:underline font-semibold cursor-pointer"
                            >
                              Limpar Seleção
                            </button>
                          )}
                        </div>
                        {recentDocs.map((doc) => {
                          const selected = selectedDocIds.includes(doc.id)
                          return (
                            <div
                              key={doc.id}
                              onClick={() => toggleDocSelection(doc.id)}
                              className={cn(
                                'p-1.5 rounded-lg cursor-pointer flex items-center justify-between text-xs hover:bg-accent transition-colors',
                                selected && 'bg-primary/10 font-bold text-primary'
                              )}
                            >
                              <span className="truncate max-w-[200px]">{doc.filename}</span>
                              {selected && <Check className="size-3.5 text-primary shrink-0" />}
                            </div>
                          )
                        })}
                        {recentDocs.length === 0 && (
                          <p className="text-muted-foreground text-center py-2 text-xs">
                            Nenhum relatório recente encontrado
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                </div>

                {/* Reference Date Picker & Date Mode Reconciliation & Active Window Badge */}
                <div className="flex items-center gap-1.5 ml-auto flex-wrap max-w-full min-w-0">
                  {mode !== 'all' && selectedDocIds.length === 0 && (
                    <div className="flex flex-wrap items-center gap-1.5 max-w-full min-w-0">
                      <select
                        value={dateMode}
                        onChange={(e) => handleDateModeChange(e.target.value as DateMode)}
                        title="Critério de Data da Rotina: concilia abertura e confirmações"
                        className="h-7 max-w-full rounded-md border bg-background px-1.5 text-[11px] font-semibold text-foreground focus:ring-1 focus:ring-primary cursor-pointer"
                      >
                        <option value="atividade">Data: Abertura + Confirmação</option>
                        <option value="abertura">Data: Somente Abertura</option>
                        <option value="confirmacao">Data: Somente Confirmação</option>
                      </select>

                      <span className="text-[11px] text-muted-foreground font-medium hidden md:inline">
                        Ref:
                      </span>
                      <Input
                        type="date"
                        value={refDate}
                        onChange={(e) => setRefDate(e.target.value)}
                        className="h-7 w-28 text-xs bg-background px-1.5"
                      />
                    </div>
                  )}

                  {(windowInfo || isDocFiltered) && (
                    <Badge
                      variant="outline"
                      title={isDocFiltered ? `Filtrando ${selectedDocIds.length} PDF(s)` : windowInfo?.label}
                      className="text-[10px] font-mono font-medium max-w-[210px] xl:max-w-none truncate hidden sm:inline-flex"
                    >
                      {isDocFiltered ? `Filtrando ${selectedDocIds.length} PDF(s)` : windowInfo?.label}
                    </Badge>
                  )}

                  {/* Filter Sidebar Toggle Button with Badge */}
                  <Button
                    variant="outline"
                    size="xs"
                    onClick={toggleFilterPanel}
                    className={cn(
                      'h-7 px-2.5 text-xs font-semibold gap-1.5 shrink-0',
                      filterPanelMode === 'pinned' && 'bg-primary/10 border-primary/40 text-primary'
                    )}
                    title="Abrir / Fixar painel de filtros da área na esquerda (Ctrl+Shift+F)"
                  >
                    <SlidersHorizontal className="size-3.5 text-primary" />
                    <span>Filtros da Área</span>
                    {activeFiltersCount > 0 && (
                      <span className="size-4.5 rounded-full bg-primary text-primary-foreground text-[10px] font-bold flex items-center justify-center">
                        {activeFiltersCount}
                      </span>
                    )}
                  </Button>

                  {/* Export Daily Report Button */}
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button
                        variant="outline"
                        size="xs"
                        disabled={exporting}
                        className="h-7 px-2.5 text-xs font-semibold gap-1.5 shrink-0 bg-background hover:bg-muted/60"
                        title="Exportar Relatório Diário ou Pauta da Reunião (PDF, Excel, WhatsApp)"
                      >
                        {exporting ? (
                          <Loader2 className="size-3.5 animate-spin text-primary" />
                        ) : (
                          <Download className="size-3.5 text-primary" />
                        )}
                        <span className="hidden sm:inline">Exportar Diário</span>
                        <ChevronDown className="size-3 text-muted-foreground ml-0.5" />
                      </Button>
                    </DropdownMenuTrigger>
                    {renderExportMenuContent()}
                  </DropdownMenu>

                  {/* Collapse Top Bar Button */}
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <Button
                        variant="ghost"
                        size="xs"
                        onClick={toggleHeader}
                        className="h-7 text-xs text-muted-foreground hover:text-foreground gap-1 px-1.5 cursor-pointer"
                        title="Recolher topo para maximizar área de visualização (Ctrl+Shift+H)"
                      >
                        <ChevronUp className="size-3.5" />
                        <span className="hidden sm:inline">Recolher</span>
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent side="bottom" className="text-xs">
                      Recolher barra do topo para ganhar espaço (Ctrl+Shift+H)
                    </TooltipContent>
                  </Tooltip>
                </div>
              </div>

              {/* Row 2: Search Input + Foco Rápido ListBox + KPI Snapshot (Fits on a Single Row!) */}
              <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-border/40">
                <div className="flex flex-wrap sm:flex-nowrap items-center gap-2 flex-1 min-w-0 sm:min-w-[240px] max-w-lg">
                  {/* Keyword Search */}
                  <div className="relative flex-1">
                    <Search className="absolute left-2.5 top-2 size-3.5 text-muted-foreground" />
                    <Input
                      value={filters.q || ''}
                      onChange={(e) => setFilters({ ...filters, q: e.target.value || undefined })}
                      placeholder="Buscar ocorrências nesta rotina..."
                      className="pl-8 pr-7 h-7 text-xs bg-background"
                    />
                    {filters.q && (
                      <button
                        onClick={() => setFilters({ ...filters, q: undefined })}
                        className="absolute right-2 top-1.5 text-muted-foreground hover:text-foreground cursor-pointer"
                      >
                        <X className="size-3" />
                      </button>
                    )}
                  </div>

                  {/* Foco Rápido Listbox Dropdown (Saves an entire horizontal line!) */}
                  <QuickbarPresetSelect
                    presets={presets}
                    activePresetId={filters.preset_id}
                    counts={presetCounts}
                    onSelect={handlePresetSelect}
                    onClear={handleClearActivePreset}
                    onManage={() => {
                      setSelectedPresetToEdit(undefined)
                      setManagerOpen(true)
                    }}
                    onCreate={() => {
                      setSelectedPresetToEdit(null)
                      setManagerOpen(true)
                    }}
                    onEdit={(preset) => {
                      setSelectedPresetToEdit(preset)
                      setManagerOpen(true)
                    }}
                  />
                </div>

                {/* KPI Quick Filter Badges */}
                {kpis && (
                  <div className="flex items-center gap-1 shrink-0 ml-auto flex-wrap">
                    <button
                      onClick={() => toggleMetricFilter('only_meeting')}
                      className={cn(
                        'px-2 py-0.5 rounded text-[11px] font-semibold border flex items-center gap-1 transition-colors cursor-pointer',
                        filters.only_meeting
                          ? 'bg-violet-500/20 text-violet-700 dark:text-violet-300 border-violet-500/60 font-bold shadow-2xs'
                          : 'bg-muted/40 text-muted-foreground border-border/50 hover:text-foreground hover:border-violet-500/40'
                      )}
                      title="Mostrar somente os registros destacados para a Reunião Diária"
                    >
                      <Presentation className="size-3 text-violet-500" />
                      <span>Pauta Reunião: {kpis.meeting_count ?? 0}</span>
                    </button>

                    <button
                      onClick={() => toggleMetricFilter('only_pane')}
                      className={cn(
                        'px-2 py-0.5 rounded text-[11px] font-semibold border flex items-center gap-1 transition-colors cursor-pointer',
                        filters.only_pane
                          ? 'bg-red-500/15 text-red-600 dark:text-red-400 border-red-500/50 font-bold'
                          : 'bg-muted/40 text-muted-foreground border-border/50 hover:text-foreground'
                      )}
                      title="Filtrar ocorrências com PANE (Perda de Produção)"
                    >
                      <OctagonAlert className="size-3 text-red-500" />
                      <span>Panes (Perda Prod.): {kpis.pane_count}</span>
                    </button>

                    <button
                      onClick={() => toggleMetricFilter('only_jump')}
                      className={cn(
                        'px-2 py-0.5 rounded text-[11px] font-semibold border flex items-center gap-1 transition-colors cursor-pointer',
                        filters.only_jump
                          ? 'bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/50 font-bold'
                          : 'bg-muted/40 text-muted-foreground border-border/50 hover:text-foreground'
                      )}
                      title="Filtrar ocorrências com Jumps ou Forces ativos"
                    >
                      <AlertTriangle className="size-3 text-amber-500" />
                      <span>Jumps: {kpis.jump_count}</span>
                    </button>

                    <button
                      onClick={() => toggleMetricFilter('only_relevant')}
                      className={cn(
                        'px-2 py-0.5 rounded text-[11px] font-semibold border flex items-center gap-1 transition-colors cursor-pointer',
                        filters.only_relevant
                          ? 'bg-amber-400/20 text-foreground border-amber-400/50 font-bold'
                          : 'bg-muted/40 text-muted-foreground border-border/50 hover:text-foreground'
                      )}
                      title="Filtrar ocorrências marcadas como Relevantes"
                    >
                      <Star className="size-3 fill-amber-400 text-amber-400" />
                      <span>Relevantes</span>
                    </button>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Informative fallback banner when last24 has zero counts */}
        {mode === 'last24' && totalCountInWindow === 0 && selectedDocIds.length === 0 && (
          <div className="flex items-center justify-between gap-2 px-3 py-1.5 bg-amber-500/10 border-b border-amber-500/20 text-xs text-amber-800 dark:text-amber-300 shrink-0">
            <div className="flex items-center gap-2">
              <Clock className="size-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
              <span>Nenhuma ocorrência nas últimas 24h deste turno. Você pode consultar todo o acervo histórico.</span>
            </div>
            <Button
              size="xs"
              variant="outline"
              onClick={() => handleModeChange('all')}
              className="h-5 text-[11px] border-amber-500/30 hover:bg-amber-500/20 shrink-0 font-bold"
            >
              Ver Todo o Período
            </Button>
          </div>
        )}

        {/* ----------------- OCCURRENCES MAIN FEED & VIEWER ----------------- */}
        <div className="flex-1 overflow-hidden">
          {windowReady ? (
            <Occurrences
              initialFilters={computedFilters}
              hideFilterBar={true}
              onSortChange={setDailySort}
              onFilterLocationExternal={(pf) =>
                setFilters((prev) => ({ ...prev, fl_prefixes: pf ? [pf] : undefined }))
              }
            />
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-muted-foreground gap-2">
              <Loader2 className="size-4 animate-spin text-primary" />
              <span>Calculando janela do turno...</span>
            </div>
          )}
        </div>
      </div>

      <PresetManagerModal
        open={managerOpen}
        onOpenChange={setManagerOpen}
        initialPreset={selectedPresetToEdit}
        activePresetId={filters.preset_id}
        onSelectPreset={handlePresetSelect}
        onSuccess={loadPresets}
      />

      <Dialog open={textModalOpen} onOpenChange={setTextModalOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold">Resumo Exportado</DialogTitle>
            <DialogDescription className="text-xs">
              Copie o conteúdo formatado abaixo para enviar à equipe.
            </DialogDescription>
          </DialogHeader>
          <div className="p-3 bg-muted/60 rounded-md border font-mono text-[11px] whitespace-pre-wrap max-h-80 overflow-y-auto leading-relaxed">
            {exportedText}
          </div>
          <DialogFooter>
            <Button variant="ghost" size="sm" onClick={() => setTextModalOpen(false)}>
              Fechar
            </Button>
            <Button
              size="sm"
              onClick={async () => {
                if (await copyToClipboard(exportedText)) {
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
      <ReportPreviewDialog
        open={previewOpen}
        onOpenChange={setPreviewOpen}
        title={previewTitle}
        htmlContent={previewHtml}
        metaBadges={['Paisagem A4']}
        loading={previewLoading}
        exporting={exporting}
        filenameBase={previewScope === 'meeting' ? 'pauta_reuniao_atc' : 'relatorio_diario_atc'}
        onDownloadPdf={() => handleExportDaily('pdf', previewScope)}
        onDownloadXlsx={() => handleExportDaily('xlsx', previewScope)}
        onDownloadHtml={() => handleExportDaily('html', previewScope)}
      />
    </div>
  )
}
