import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router'
import { documentsApi } from '@/api'
import type {
  DocumentCalendarDay,
  DocumentCalendarDayStatus,
  DocumentCalendarOut,
} from '@/api/types'
import { useAuth } from '@/context/AuthContext'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  AlertTriangle,
  Calendar as CalendarIcon,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Eye,
  FileCheck,
  FileText,
  FileUp,
  FileWarning,
  HardDrive,
  Info,
  Loader2,
  RefreshCw,
} from 'lucide-react'
import { toast } from 'sonner'
import { cn, formatBytes } from '@/lib/utils'

export type CalendarHighlightMode = 'all' | 'with_records' | 'missing_pdf' | 'empty_both'

type EffectiveDayStatus = DocumentCalendarDayStatus | 'future'

export interface DocumentAnnualCalendarProps {
  onOpenUpload?: () => void
  onDataMutated?: () => void
  refreshKey?: number
}

const MONTH_NAMES_PT = [
  'Janeiro',
  'Fevereiro',
  'Março',
  'Abril',
  'Maio',
  'Junho',
  'Julho',
  'Agosto',
  'Setembro',
  'Outubro',
  'Novembro',
  'Dezembro',
] as const

const WEEKDAY_LETTERS = ['D', 'S', 'T', 'Q', 'Q', 'S', 'S'] as const

const HIGHLIGHT_MODE_OPTIONS: {
  id: CalendarHighlightMode
  label: string
  description: string
}[] = [
  {
    id: 'all',
    label: 'Todos os Estados',
    description: 'Visão completa de PDFs, registros e lacunas',
  },
  {
    id: 'with_records',
    label: 'Com Registros',
    description: 'Destaca apenas dias que possuem ocorrências cadastradas',
  },
  {
    id: 'missing_pdf',
    label: 'Sem PDF Armazenado',
    description: 'Destaca dias sem binário PDF em disco (âmbar = com registros; tracejado = sem ambos)',
  },
  {
    id: 'empty_both',
    label: 'Lacunas Críticas',
    description: 'Destaca somente dias até hoje sem PDF e sem registros simultaneamente',
  },
]

const STATUS_META: Record<
  EffectiveDayStatus,
  { label: string; badgeVariant: 'success' | 'warning' | 'info' | 'destructive' | 'secondary' }
> = {
  complete: { label: 'Registros + PDF em disco', badgeVariant: 'success' },
  records_without_pdf: { label: 'Registros sem PDF em disco', badgeVariant: 'warning' },
  pdf_without_records: { label: 'Apenas PDF (0 registros)', badgeVariant: 'info' },
  empty: { label: 'Sem PDF e sem Registros', badgeVariant: 'destructive' },
  future: { label: 'Data futura', badgeVariant: 'secondary' },
}

function pad2(n: number): string {
  return String(n).padStart(2, '0')
}

function formatDatePtBr(isoDate: string): string {
  const [y, m, d] = isoDate.split('-')
  return y && m && d ? `${d}/${m}/${y}` : isoDate
}

function getDayCellClasses(
  status: EffectiveDayStatus,
  day: DocumentCalendarDay | undefined,
  mode: CalendarHighlightMode,
  isToday: boolean
): string {
  if (status === 'future') {
    return 'bg-muted/15 text-muted-foreground/35 border border-transparent cursor-default'
  }

  const hasRecords = (day?.occurrence_count ?? 0) > 0
  const hasBinaryPdf = (day?.pdf_with_binary_count ?? 0) > 0

  let highlighted = true
  if (mode === 'with_records') highlighted = hasRecords
  else if (mode === 'missing_pdf') highlighted = !hasBinaryPdf
  else if (mode === 'empty_both') highlighted = status === 'empty'

  const baseByStatus: Record<DocumentCalendarDayStatus, string> = {
    complete:
      'bg-emerald-500/20 border border-emerald-500/50 text-emerald-700 dark:text-emerald-300 font-bold hover:bg-emerald-500/30',
    records_without_pdf:
      'bg-amber-500/20 border border-amber-500/60 text-amber-700 dark:text-amber-300 font-bold hover:bg-amber-500/30',
    pdf_without_records:
      'bg-sky-500/20 border border-sky-500/50 text-sky-700 dark:text-sky-300 font-semibold hover:bg-sky-500/30',
    empty:
      'bg-rose-500/10 border border-dashed border-rose-500/45 text-rose-700 dark:text-rose-300 hover:bg-rose-500/20',
  }

  const emphasis =
    mode !== 'all' && highlighted
      ? status === 'empty'
        ? 'ring-1 ring-rose-500/75 bg-rose-500/25 font-bold'
        : status === 'records_without_pdf'
          ? 'ring-1 ring-amber-500/80 bg-amber-500/30'
          : 'ring-1 ring-primary/60'
      : ''

  return cn(
    baseByStatus[status],
    emphasis,
    !highlighted && 'opacity-20 saturate-50',
    isToday && 'outline-2 outline-offset-1 outline-primary'
  )
}

export function DocumentAnnualCalendar({
  onOpenUpload,
  onDataMutated,
  refreshKey = 0,
}: DocumentAnnualCalendarProps) {
  const { user } = useAuth()
  const navigate = useNavigate()
  const isAdmin = Boolean(user?.is_admin)

  const [selectedYear, setSelectedYear] = useState<number | undefined>(undefined)
  const [calendar, setCalendar] = useState<DocumentCalendarOut | null>(null)
  const [loading, setLoading] = useState(true)
  const [highlightMode, setHighlightMode] = useState<CalendarHighlightMode>('all')
  const [selectedDayState, setSelectedDayState] = useState<{
    date: string
    day: DocumentCalendarDay | null
    status: EffectiveDayStatus
  } | null>(null)
  const [reprocessingDocId, setReprocessingDocId] = useState<string | null>(null)

  const loadCalendar = useCallback(async (yearToLoad?: number) => {
    setLoading(true)
    try {
      const data = await documentsApi.calendar(yearToLoad)
      setCalendar(data)
      if (yearToLoad === undefined) {
        setSelectedYear(data.year)
      }
    } catch (err: any) {
      toast.error('Erro ao carregar calendário anual de documentos', {
        description: err?.message || 'Verifique a conexão com o servidor.',
      })
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadCalendar(selectedYear)
  }, [selectedYear, refreshKey, loadCalendar])

  const dayMap = useMemo(() => {
    const map = new Map<string, DocumentCalendarDay>()
    for (const d of calendar?.days ?? []) {
      map.set(d.date, d)
    }
    return map
  }, [calendar])

  // Keep open day modal in sync after reprocess / refresh
  useEffect(() => {
    if (!selectedDayState || !calendar) return
    const updatedDay = dayMap.get(selectedDayState.date) ?? null
    const updatedStatus: EffectiveDayStatus = updatedDay
      ? updatedDay.status
      : selectedDayState.date > calendar.today
        ? 'future'
        : 'empty'
    setSelectedDayState({
      date: selectedDayState.date,
      day: updatedDay,
      status: updatedStatus,
    })
  }, [dayMap, calendar])

  const displayYear = selectedYear ?? calendar?.year ?? new Date().getFullYear()
  const yearOptions = useMemo(() => {
    const set = new Set<number>([displayYear, ...(calendar?.available_years ?? [])])
    return Array.from(set).sort((a, b) => b - a)
  }, [calendar?.available_years, displayYear])

  const handleReprocessInsideModal = async (docId: string, filename: string) => {
    if (!isAdmin) return
    setReprocessingDocId(docId)
    try {
      const res = await documentsApi.reprocessOne(docId)
      const first = res.items?.[0]
      if (res.error_count > 0 || first?.status === 'error') {
        toast.error(`Falha ao reprocessar "${filename}"`, {
          description: first?.message || 'Erro durante o reprocessamento.',
        })
      } else {
        toast.success(`"${filename}" reprocessado!`, {
          description: `${res.total_updated} atualizada(s) • ${res.total_created} criada(s)`,
        })
      }
      await loadCalendar(displayYear)
      onDataMutated?.()
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao reprocessar PDF')
    } finally {
      setReprocessingDocId(null)
    }
  }

  const toggleHighlightFromSummary = (target: CalendarHighlightMode) => {
    setHighlightMode((prev) => (prev === target ? 'all' : target))
  }

  return (
    <div className="space-y-4">
      {/* Top Toolbar: Year Switcher + Highlight Modes */}
      <div className="bg-card border rounded-lg p-3 space-y-3 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <CalendarIcon className="size-4 text-primary shrink-0" />
            <div>
              <h2 className="text-xs font-bold text-foreground">
                Calendário Anual de Acervo &amp; Cobertura Diária
              </h2>
              <p className="text-[11px] text-muted-foreground">
                Auditoria visual de dias com registros SAP, PDFs armazenados em disco e lacunas de ingestão
              </p>
            </div>
          </div>

          {/* Year Navigation */}
          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              size="xs"
              variant="outline"
              onClick={() => setSelectedYear(displayYear - 1)}
              disabled={loading || displayYear <= 2000}
              className="h-7 px-2"
              title="Ano anterior"
            >
              <ChevronLeft className="size-3.5" />
            </Button>
            <select
              aria-label="Selecionar ano"
              value={displayYear}
              onChange={(e) => setSelectedYear(Number(e.target.value))}
              className="h-7 rounded-md border bg-background px-2.5 text-xs font-mono font-bold text-foreground"
            >
              {yearOptions.map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </select>
            <Button
              type="button"
              size="xs"
              variant="outline"
              onClick={() => setSelectedYear(displayYear + 1)}
              disabled={loading || displayYear >= 2100}
              className="h-7 px-2"
              title="Próximo ano"
            >
              <ChevronRight className="size-3.5" />
            </Button>
            <Button
              type="button"
              size="xs"
              variant="ghost"
              onClick={() => loadCalendar(displayYear)}
              disabled={loading}
              className="h-7 px-2"
              title="Atualizar calendário"
            >
              <RefreshCw className={cn('size-3.5', loading && 'animate-spin')} />
            </Button>
          </div>
        </div>

        {/* Summary Counters (clickable quick toggles) */}
        {calendar && (
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-2 text-xs">
            <button
              type="button"
              onClick={() => toggleHighlightFromSummary('with_records')}
              className={cn(
                'p-2.5 rounded-md border text-left transition-all cursor-pointer flex items-center gap-2.5',
                highlightMode === 'with_records'
                  ? 'border-emerald-500 bg-emerald-500/15 ring-1 ring-emerald-500/40'
                  : 'bg-emerald-500/5 border-emerald-500/25 hover:bg-emerald-500/10'
              )}
            >
              <CheckCircle2 className="size-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
              <div className="min-w-0">
                <span className="text-[10px] text-muted-foreground block truncate">
                  Com Registros e PDF
                </span>
                <strong className="text-sm font-mono text-foreground">
                  {calendar.summary.days_complete} dia(s)
                </strong>
              </div>
            </button>

            <button
              type="button"
              onClick={() => toggleHighlightFromSummary('missing_pdf')}
              className={cn(
                'p-2.5 rounded-md border text-left transition-all cursor-pointer flex items-center gap-2.5',
                highlightMode === 'missing_pdf'
                  ? 'border-amber-500 bg-amber-500/15 ring-1 ring-amber-500/40'
                  : 'bg-amber-500/5 border-amber-500/25 hover:bg-amber-500/10'
              )}
            >
              <FileWarning className="size-4 text-amber-600 dark:text-amber-400 shrink-0" />
              <div className="min-w-0">
                <span className="text-[10px] text-muted-foreground block truncate">
                  Registros sem PDF
                </span>
                <strong className="text-sm font-mono text-foreground">
                  {calendar.summary.days_records_without_pdf} dia(s)
                </strong>
              </div>
            </button>

            <div className="p-2.5 rounded-md border bg-sky-500/5 border-sky-500/25 flex items-center gap-2.5">
              <FileText className="size-4 text-sky-600 dark:text-sky-400 shrink-0" />
              <div className="min-w-0">
                <span className="text-[10px] text-muted-foreground block truncate">
                  Apenas PDF (0 reg.)
                </span>
                <strong className="text-sm font-mono text-foreground">
                  {calendar.summary.days_pdf_without_records} dia(s)
                </strong>
              </div>
            </div>

            <button
              type="button"
              onClick={() => toggleHighlightFromSummary('empty_both')}
              className={cn(
                'p-2.5 rounded-md border text-left transition-all cursor-pointer flex items-center gap-2.5',
                highlightMode === 'empty_both'
                  ? 'border-rose-500 bg-rose-500/15 ring-1 ring-rose-500/40'
                  : 'bg-rose-500/5 border-rose-500/25 hover:bg-rose-500/10'
              )}
            >
              <AlertTriangle className="size-4 text-rose-600 dark:text-rose-400 shrink-0" />
              <div className="min-w-0">
                <span className="text-[10px] text-muted-foreground block truncate">
                  Sem PDF e sem Registros até hoje
                </span>
                <strong className="text-sm font-mono text-foreground">
                  {calendar.summary.days_empty_to_today} dia(s)
                </strong>
              </div>
            </button>
          </div>
        )}

        {/* Highlight Mode Selector + Legend */}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-border/50 text-[11px]">
          <div className="flex flex-wrap items-center gap-1 bg-muted/50 p-1 rounded-md">
            <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground px-1.5">
              Destaque:
            </span>
            {HIGHLIGHT_MODE_OPTIONS.map((opt) => (
              <Button
                key={opt.id}
                type="button"
                size="xs"
                variant={highlightMode === opt.id ? 'default' : 'ghost'}
                onClick={() => setHighlightMode(opt.id)}
                title={opt.description}
                className="h-6 px-2 text-[11px]"
              >
                {opt.label}
              </Button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3 text-[10px] text-muted-foreground">
            <span className="inline-flex items-center gap-1">
              <span className="size-2.5 rounded-xs bg-emerald-500/35 border border-emerald-500/70" />
              Registros + PDF
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="size-2.5 rounded-xs bg-amber-500/35 border border-amber-500/70" />
              Registros s/ PDF
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="size-2.5 rounded-xs bg-sky-500/35 border border-sky-500/70" />
              Apenas PDF
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="size-2.5 rounded-xs bg-rose-500/20 border border-dashed border-rose-500/70" />
              Sem PDF e s/ Registros
            </span>
          </div>
        </div>
      </div>

      {/* 12-Month Calendar Grid */}
      {loading && !calendar ? (
        <div className="flex items-center justify-center p-16 text-muted-foreground border rounded-lg bg-card">
          <Loader2 className="size-5 animate-spin mr-2 text-primary" />
          <span className="text-xs">Montando calendário anual {displayYear}...</span>
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3">
          {MONTH_NAMES_PT.map((monthLabel, monthIdx) => {
            const firstWeekday = new Date(displayYear, monthIdx, 1).getDay()
            const daysInMonth = new Date(displayYear, monthIdx + 1, 0).getDate()
            const todayStr = calendar?.today ?? new Date().toISOString().slice(0, 10)

            let monthOccurrences = 0
            let monthCompleteDays = 0
            for (let d = 1; d <= daysInMonth; d++) {
              const iso = `${displayYear}-${pad2(monthIdx + 1)}-${pad2(d)}`
              const info = dayMap.get(iso)
              if (info) {
                monthOccurrences += info.occurrence_count
                if (info.status === 'complete') monthCompleteDays++
              }
            }

            return (
              <div
                key={monthLabel}
                className="border rounded-lg bg-card p-3 space-y-2 shadow-2xs"
              >
                <div className="flex items-center justify-between gap-2 border-b border-border/40 pb-1.5">
                  <span className="text-xs font-bold text-foreground">{monthLabel}</span>
                  <div className="flex items-center gap-1 text-[10px] font-mono text-muted-foreground">
                    {monthOccurrences > 0 && (
                      <Badge variant="outline" className="text-[9px] px-1 py-0 h-4">
                        {monthOccurrences} oc.
                      </Badge>
                    )}
                    {monthCompleteDays > 0 && (
                      <span className="text-emerald-600 dark:text-emerald-400 font-semibold">
                        {monthCompleteDays}d
                      </span>
                    )}
                  </div>
                </div>

                {/* Weekday header */}
                <div className="grid grid-cols-7 gap-1 text-center text-[9px] font-bold text-muted-foreground/75">
                  {WEEKDAY_LETTERS.map((w, idx) => (
                    <span key={idx}>{w}</span>
                  ))}
                </div>

                {/* Days matrix */}
                <div className="grid grid-cols-7 gap-1">
                  {Array.from({ length: firstWeekday }).map((_, emptyIdx) => (
                    <div key={`pad-${emptyIdx}`} className="h-6" />
                  ))}

                  {Array.from({ length: daysInMonth }).map((_, idx) => {
                    const dayNum = idx + 1
                    const dateStr = `${displayYear}-${pad2(monthIdx + 1)}-${pad2(dayNum)}`
                    const dayInfo = dayMap.get(dateStr)
                    const isFuture = dateStr > todayStr
                    const effectiveStatus: EffectiveDayStatus = dayInfo
                      ? dayInfo.status
                      : isFuture
                        ? 'future'
                        : 'empty'

                    const tooltipParts = [formatDatePtBr(dateStr), STATUS_META[effectiveStatus].label]
                    if (dayInfo) {
                      tooltipParts.push(
                        `${dayInfo.occurrence_count} ocorrência(s)`,
                        `${dayInfo.pdf_count} PDF(s) (${dayInfo.pdf_with_binary_count} em disco)`
                      )
                      if (dayInfo.divergent_date_count && dayInfo.divergent_date_count > 0) {
                        tooltipParts.push(
                          `${dayInfo.divergent_date_count} reg. c/ data divergente (≥30d)`
                        )
                      }
                      if (dayInfo.note) {
                        tooltipParts.push(dayInfo.note)
                      }
                    }

                    return (
                      <button
                        key={dateStr}
                        type="button"
                        disabled={isFuture && !dayInfo}
                        onClick={() =>
                          setSelectedDayState({
                            date: dateStr,
                            day: dayInfo ?? null,
                            status: effectiveStatus,
                          })
                        }
                        title={tooltipParts.join(' — ')}
                        className={cn(
                          'h-6 rounded text-[10px] font-mono flex items-center justify-center transition-all cursor-pointer select-none',
                          getDayCellClasses(effectiveStatus, dayInfo, highlightMode, dateStr === todayStr)
                        )}
                      >
                        {dayNum}
                      </button>
                    )
                  })}
                </div>
              </div>
            )
          })}
        </div>
      )}

      {/* Day Detail Modal */}
      <Dialog
        open={Boolean(selectedDayState)}
        onOpenChange={(open) => {
          if (!open) setSelectedDayState(null)
        }}
      >
        <DialogContent className="sm:max-w-lg max-w-[95vw] max-h-[85vh] overflow-y-auto">
          {selectedDayState && (
            <>
              <DialogHeader>
                <DialogTitle className="flex items-center justify-between gap-2 text-sm font-bold pr-4">
                  <span className="flex items-center gap-2">
                    <CalendarIcon className="size-4 text-primary" />
                    Dia {formatDatePtBr(selectedDayState.date)}
                  </span>
                  <Badge variant={STATUS_META[selectedDayState.status].badgeVariant} className="text-[10px]">
                    {STATUS_META[selectedDayState.status].label}
                  </Badge>
                </DialogTitle>
                <DialogDescription className="text-xs">
                  Detalhamento de ocorrências registradas e arquivos PDF associados nesta data.
                </DialogDescription>
              </DialogHeader>

              <div className="space-y-3 py-1 text-xs">
                {/* Summary KPI row */}
                <div className="grid grid-cols-3 gap-2 text-center">
                  <div className="p-2 rounded border bg-muted/25">
                    <span className="text-[10px] text-muted-foreground block">Ocorrências</span>
                    <strong className="text-sm font-mono text-foreground">
                      {selectedDayState.day?.occurrence_count ?? 0}
                    </strong>
                  </div>
                  <div className="p-2 rounded border bg-muted/25">
                    <span className="text-[10px] text-muted-foreground block">PDFs em Disco</span>
                    <strong className="text-sm font-mono text-emerald-600 dark:text-emerald-400">
                      {selectedDayState.day?.pdf_with_binary_count ?? 0}
                    </strong>
                  </div>
                  <div className="p-2 rounded border bg-muted/25">
                    <span className="text-[10px] text-muted-foreground block">PDFs Otimizados</span>
                    <strong className="text-sm font-mono text-amber-600 dark:text-amber-400">
                      {selectedDayState.day?.pdf_purged_count ?? 0}
                    </strong>
                  </div>
                </div>

                {/* Informational Date Divergence / Cross-Period Notice (Non-critical) */}
                {(selectedDayState.day?.note ||
                  (selectedDayState.day?.divergent_date_count ?? 0) > 0) && (
                  <div className="flex items-start gap-2 p-2.5 rounded-lg border border-slate-400/40 dark:border-sky-500/30 bg-slate-500/10 text-[11px] text-slate-700 dark:text-sky-200">
                    <Info className="size-4 text-sky-600 dark:text-sky-400 shrink-0 mt-0.5" />
                    <div className="space-y-0.5">
                      <span className="font-semibold block">
                        Observação de Data / Turno (Informativo)
                        {(selectedDayState.day?.divergent_date_count ?? 0) > 0 && (
                          <span className="font-mono font-normal text-muted-foreground ml-1.5">
                            ({selectedDayState.day!.divergent_date_count} registro(s) com abertura × execução ≥ 30d)
                          </span>
                        )}
                      </span>
                      {selectedDayState.day?.note && (
                        <p className="text-[11px] text-muted-foreground leading-snug">
                          {selectedDayState.day.note}
                        </p>
                      )}
                    </div>
                  </div>
                )}

                {/* Documents list for this day */}
                <div className="space-y-1.5">
                  <span className="font-semibold text-foreground block">
                    Documentos PDF desta Data ({selectedDayState.day?.documents.length ?? 0})
                  </span>

                  {!selectedDayState.day || selectedDayState.day.documents.length === 0 ? (
                    <div className="p-4 rounded-lg border border-dashed text-center text-muted-foreground space-y-1">
                      <FileText className="size-6 mx-auto opacity-35" />
                      <p className="font-medium text-xs">Nenhum PDF associado a esta data.</p>
                      <p className="text-[11px]">
                        {(selectedDayState.day?.occurrence_count ?? 0) > 0
                          ? 'Existem registros abertos nesta data que foram extraídos de relatórios de outros dias/turnos.'
                          : 'Nenhum registro nem documento PDF foi ingerido até o momento.'}
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-1.5 max-h-60 overflow-y-auto pr-0.5">
                      {selectedDayState.day.documents.map((doc) => {
                        const isReproc = reprocessingDocId === doc.id
                        return (
                          <div
                            key={doc.id}
                            className="p-2.5 rounded-lg border bg-card flex flex-wrap items-center justify-between gap-2"
                          >
                            <div className="min-w-0 flex-1 space-y-1">
                              <div className="flex items-center gap-1.5">
                                {doc.has_binary ? (
                                  <FileCheck className="size-3.5 text-emerald-500 shrink-0" />
                                ) : (
                                  <HardDrive className="size-3.5 text-muted-foreground shrink-0" />
                                )}
                                <span className="font-mono font-semibold text-foreground truncate">
                                  {doc.filename}
                                </span>
                              </div>
                              <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-muted-foreground font-mono">
                                <Badge
                                  variant={doc.has_binary ? 'success' : 'secondary'}
                                  className="text-[9px] px-1.5 py-0 h-4"
                                >
                                  {doc.has_binary ? formatBytes(doc.file_size_bytes) : 'Otimizado (sem PDF)'}
                                </Badge>
                                <span>{doc.page_count} pág.</span>
                                <span>•</span>
                                <span>{doc.occurrence_count} ocorr.</span>
                              </div>
                            </div>

                            <div className="flex items-center gap-1 shrink-0">
                              <Button
                                type="button"
                                size="xs"
                                variant="outline"
                                onClick={() => {
                                  setSelectedDayState(null)
                                  navigate(`/ocorrencias?document_ids=${doc.id}`)
                                }}
                                className="h-7 px-2 gap-1 text-[11px]"
                                title="Ver ocorrências vinculadas a este PDF"
                              >
                                <Eye className="size-3" />
                                Ocorrências
                              </Button>

                              {isAdmin && doc.has_binary && (
                                <Button
                                  type="button"
                                  size="xs"
                                  variant="ghost"
                                  disabled={isReproc}
                                  onClick={() => handleReprocessInsideModal(doc.id, doc.filename)}
                                  className="h-7 px-2 text-sky-600 dark:text-sky-400 hover:bg-sky-500/10"
                                  title="Reprocessar PDF sem perder análises ATC"
                                >
                                  {isReproc ? (
                                    <Loader2 className="size-3 animate-spin" />
                                  ) : (
                                    <RefreshCw className="size-3" />
                                  )}
                                </Button>
                              )}
                            </div>
                          </div>
                        )
                      })}
                    </div>
                  )}
                </div>
              </div>

              <DialogFooter className="flex-wrap gap-2 pt-2 border-t">
                {onOpenUpload &&
                  selectedDayState.status !== 'future' &&
                  ((selectedDayState.day?.pdf_with_binary_count ?? 0) === 0 ||
                    (selectedDayState.day?.pdf_count ?? 0) === 0) && (
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        setSelectedDayState(null)
                        onOpenUpload()
                      }}
                      className="gap-1.5 border-primary/40 text-primary hover:bg-primary/10"
                    >
                      <FileUp className="size-3.5" />
                      Ingerir PDF SAP
                    </Button>
                  )}

                <Button
                  type="button"
                  size="sm"
                  onClick={() => {
                    const d = selectedDayState.date
                    setSelectedDayState(null)
                    navigate(`/ocorrencias?start=${d}T00:00:00&end=${d}T23:59:59`)
                  }}
                  className="gap-1.5"
                >
                  <ExternalLink className="size-3.5" />
                  Abrir Ocorrências do Dia
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}
