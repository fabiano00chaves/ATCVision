import React, { useEffect, useMemo, useState } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'
import { documentsApi, settingsApi } from '@/api'
import type { DocumentReprocessResult, DocumentStats, PdfDocument, Settings as SystemSettings } from '@/api/types'
import { useAuth } from '@/context/AuthContext'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { UploadModal } from '@/components/layout/UploadModal'
import { DocumentCleanupModal } from '@/components/documents/DocumentCleanupModal'
import { DocumentAnnualCalendar } from '@/components/documents/DocumentAnnualCalendar'
import {
  AlertTriangle,
  ArrowUpDown,
  Calendar,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Database,
  ExternalLink,
  Eye,
  FileCheck,
  FileText,
  FileUp,
  FolderArchive,
  HardDrive,
  Info,
  Layers,
  LayoutGrid,
  List,
  Loader2,
  MoreVertical,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { toast } from 'sonner'
import { cn, formatBytes } from '@/lib/utils'
import { fmtNaiveDate, fmtNaiveDateTime, parseNaive } from '@/lib/datetime'

export interface DocumentsProps {
  initialTab?: 'list' | 'calendar'
}

export function Documents({ initialTab = 'list' }: DocumentsProps) {
  const { user } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const queryClient = useQueryClient()

  const activeTab: 'list' | 'calendar' =
    location.pathname.endsWith('/calendario') || initialTab === 'calendar' ? 'calendar' : 'list'

  const [documents, setDocuments] = useState<PdfDocument[]>([])
  const [stats, setStats] = useState<DocumentStats | null>(null)
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)

  // Modals
  const [uploadOpen, setUploadOpen] = useState(false)
  const [cleanupOpen, setCleanupOpen] = useState(false)
  const [cleanupAction, setCleanupAction] = useState<'purge_binaries' | 'delete_complete'>('purge_binaries')
  const [reprocessOpen, setReprocessOpen] = useState(false)
  const [reprocessScope, setReprocessScope] = useState<'all' | 'selected'>('all')
  const [reprocessingDocId, setReprocessingDocId] = useState<string | null>(null)
  const [reprocessingBatch, setReprocessingBatch] = useState(false)
  const [reprocessResult, setReprocessResult] = useState<DocumentReprocessResult | null>(null)
  const [calendarRefreshKey, setCalendarRefreshKey] = useState(0)

  // Storage Quota / Threshold Modal
  const [quotaOpen, setQuotaOpen] = useState(false)
  const [quotaSettings, setQuotaSettings] = useState<SystemSettings | null>(null)
  const [quotaMbInput, setQuotaMbInput] = useState('')
  const [warningPctInput, setWarningPctInput] = useState('75')
  const [criticalPctInput, setCriticalPctInput] = useState('90')
  const [loadingQuota, setLoadingQuota] = useState(false)
  const [savingQuota, setSavingQuota] = useState(false)

  // Filters & Management State
  const [search, setSearch] = useState('')
  const [viewMode, setViewMode] = useState<'grouped' | 'table'>('grouped')
  const [binaryFilter, setBinaryFilter] = useState<'all' | 'with_binary' | 'purged'>('all')
  const [periodFilter, setPeriodFilter] = useState<'all' | '7d' | '30d' | 'this_month'>('all')
  const [sortKey, setSortKey] = useState<'recent' | 'oldest' | 'name' | 'size' | 'occurrences'>('recent')

  // Group collapse state
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({})

  // Multi-selection state
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([])

  const [page, setPage] = useState(1)
  const pageSize = 500

  const loadData = async (currentPage = page) => {
    setLoading(true)
    try {
      const [res, st] = await Promise.all([
        documentsApi.list(pageSize, (currentPage - 1) * pageSize),
        documentsApi.stats().catch((err) => {
          console.warn('Estatísticas não disponíveis no momento:', err)
          return null
        }),
      ])
      setDocuments(res.items)
      setTotal(res.total)
      if (st) setStats(st)
      setCalendarRefreshKey((k) => k + 1)
    } catch (err: any) {
      console.error('Falha ao listar documentos:', err)
      toast.error('Erro ao listar relatórios do sistema', {
        description: err?.message || 'Verifique se os serviços do backend estão ativos.',
      })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData(1)
  }, [])

  const openQuotaModal = async () => {
    setQuotaOpen(true)
    setLoadingQuota(true)
    try {
      const cfg = await settingsApi.get()
      setQuotaSettings(cfg)
      setQuotaMbInput(cfg.storage_quota_mb && cfg.storage_quota_mb > 0 ? String(cfg.storage_quota_mb) : '')
      setWarningPctInput(String(cfg.storage_warning_pct ?? stats?.storage_warning_pct ?? 75))
      setCriticalPctInput(String(cfg.storage_critical_pct ?? stats?.storage_critical_pct ?? 90))
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao carregar parâmetros de capacidade')
      setQuotaOpen(false)
    } finally {
      setLoadingQuota(false)
    }
  }

  const handleSaveQuota = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!quotaSettings) return
    const trimmedQuota = quotaMbInput.trim()
    const parsedQuota = trimmedQuota ? Number(trimmedQuota) : null
    if (parsedQuota !== null && (!Number.isFinite(parsedQuota) || parsedQuota <= 0)) {
      toast.error('Informe uma cota em MB maior que zero ou deixe em branco para usar o disco do servidor.')
      return
    }
    const warnPct = Number(warningPctInput)
    const critPct = Number(criticalPctInput)
    if (!Number.isFinite(warnPct) || !Number.isFinite(critPct) || warnPct < 1 || critPct > 99 || warnPct >= critPct) {
      toast.error('Os limites devem estar entre 1% e 99%, com Alerta menor que Crítico.')
      return
    }
    setSavingQuota(true)
    try {
      await settingsApi.put({
        ...quotaSettings,
        storage_quota_mb: parsedQuota !== null ? Math.round(parsedQuota) : null,
        storage_warning_pct: Math.round(warnPct),
        storage_critical_pct: Math.round(critPct),
      })
      toast.success('Parâmetros diagnósticos de armazenamento salvos!')
      setQuotaOpen(false)
      await loadData(page)
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao salvar parâmetros de armazenamento')
    } finally {
      setSavingQuota(false)
    }
  }

  // Filter & Sort Logic
  const filteredDocuments = useMemo(() => {
    const now = new Date()
    return documents.filter((doc) => {
      // 1. Search filter
      if (search.trim()) {
        const q = search.toLowerCase()
        const matchesName = doc.filename.toLowerCase().includes(q)
        if (!matchesName) return false
      }

      // 2. Binary filter
      if (binaryFilter === 'with_binary' && !doc.has_binary) return false
      if (binaryFilter === 'purged' && doc.has_binary) return false

      // 3. Period filter
      if (periodFilter !== 'all') {
        const p = doc.report_period_start ? parseNaive(doc.report_period_start) : null
        const docDate = p
          ? new Date(p.y, p.mo - 1, p.d, p.h, p.mi, p.s)
          : new Date(doc.created_at)
        const diffDays = (now.getTime() - docDate.getTime()) / (1000 * 3600 * 24)

        if (periodFilter === '7d' && diffDays > 7) return false
        if (periodFilter === '30d' && diffDays > 30) return false
        if (periodFilter === 'this_month') {
          if (docDate.getMonth() !== now.getMonth() || docDate.getFullYear() !== now.getFullYear()) {
            return false
          }
        }
      }

      return true
    }).sort((a, b) => {
      if (sortKey === 'name') return a.filename.localeCompare(b.filename)
      if (sortKey === 'size') return (b.file_size_bytes || 0) - (a.file_size_bytes || 0)
      if (sortKey === 'occurrences') return (b.occurrence_count || 0) - (a.occurrence_count || 0)
      if (sortKey === 'oldest') {
        const da = a.report_period_start || a.created_at
        const db = b.report_period_start || b.created_at
        return da.localeCompare(db)
      }
      // 'recent' default
      const da = a.report_period_start || a.created_at
      const db = b.report_period_start || b.created_at
      return db.localeCompare(da)
    })
  }, [documents, search, binaryFilter, periodFilter, sortKey])

  // Group by Month / Year for Grouped View
  const groupedDocuments = useMemo(() => {
    const groups: {
      key: string
      label: string
      items: PdfDocument[]
      totalSize: number
      totalOccurrences: number
    }[] = []

    const groupMap: Record<string, typeof groups[0]> = {}

    for (const doc of filteredDocuments) {
      const p = doc.report_period_start ? parseNaive(doc.report_period_start) : null
      const dt = p ? new Date(p.y, p.mo - 1, p.d, p.h, p.mi, p.s) : new Date(doc.created_at)
      const key = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}`

      if (!groupMap[key]) {
        const monthName = dt.toLocaleString('pt-BR', { month: 'long', year: 'numeric' })
        const capitalized = monthName.charAt(0).toUpperCase() + monthName.slice(1)
        groupMap[key] = {
          key,
          label: capitalized,
          items: [],
          totalSize: 0,
          totalOccurrences: 0,
        }
        groups.push(groupMap[key])
      }

      groupMap[key].items.push(doc)
      groupMap[key].totalSize += doc.file_size_bytes || 0
      groupMap[key].totalOccurrences += doc.occurrence_count || 0
    }

    return groups
  }, [filteredDocuments])

  // Selection handlers
  const toggleDocSelection = (id: string) => {
    setSelectedDocIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    )
  }

  const toggleAllVisible = () => {
    const visibleIds = filteredDocuments.map((d) => d.id)
    const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selectedDocIds.includes(id))
    if (allSelected) {
      setSelectedDocIds((prev) => prev.filter((id) => !visibleIds.includes(id)))
    } else {
      setSelectedDocIds((prev) => Array.from(new Set([...prev, ...visibleIds])))
    }
  }

  const toggleGroupSelection = (groupItems: PdfDocument[]) => {
    const groupIds = groupItems.map((d) => d.id)
    const allInGroupSelected = groupIds.every((id) => selectedDocIds.includes(id))
    if (allInGroupSelected) {
      setSelectedDocIds((prev) => prev.filter((id) => !groupIds.includes(id)))
    } else {
      setSelectedDocIds((prev) => Array.from(new Set([...prev, ...groupIds])))
    }
  }

  const toggleGroupCollapse = (groupKey: string) => {
    setCollapsedGroups((prev) => ({
      ...prev,
      [groupKey]: !prev[groupKey],
    }))
  }

  const invalidateReprocessQueries = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['documents'] }),
      queryClient.invalidateQueries({ queryKey: ['occurrences'] }),
      queryClient.invalidateQueries({ queryKey: ['dashboards'] }),
      queryClient.invalidateQueries({ queryKey: ['daily'] }),
    ])
    window.dispatchEvent(new Event('atc:occurrence-updated'))
  }

  const formatReprocessToast = (res: DocumentReprocessResult) => {
    const parts = [
      `${res.reprocessed_count} reprocessado(s)`,
      `${res.total_updated} atualizada(s)`,
      `${res.total_created} criada(s)`,
    ]
    if (res.skipped_missing_count > 0) parts.push(`${res.skipped_missing_count} sem PDF em disco`)
    if (res.error_count > 0) parts.push(`${res.error_count} erro(s)`)
    return parts.join(' • ')
  }

  const handleReprocessSingle = async (doc: PdfDocument) => {
    if (!user?.is_admin) {
      toast.error('Apenas administradores podem reprocessar PDFs.')
      return
    }
    if (!doc.has_binary) {
      toast.warning('Arquivo PDF físico ausente no disco (espaço otimizado).')
      return
    }
    setReprocessingDocId(doc.id)
    try {
      const res = await documentsApi.reprocessOne(doc.id)
      const firstItem = res.items?.[0]
      if (res.error_count > 0 || firstItem?.status === 'error') {
        toast.error(`Falha ao reprocessar "${doc.filename}"`, {
          description: firstItem?.message || formatReprocessToast(res),
        })
      } else if (res.skipped_missing_count > 0 || firstItem?.status === 'missing_file') {
        toast.warning(`Arquivo físico não encontrado para "${doc.filename}"`, {
          description: firstItem?.message || formatReprocessToast(res),
        })
      } else {
        toast.success(`"${doc.filename}" reprocessado com sucesso!`, {
          description: `${formatReprocessToast(res)}. Flags, tags e pareceres ATC preservados.`,
        })
      }
      await Promise.all([loadData(page), invalidateReprocessQueries()])
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao reprocessar PDF')
    } finally {
      setReprocessingDocId(null)
    }
  }

  const openBatchReprocessModal = (scope: 'all' | 'selected') => {
    setReprocessScope(scope)
    setReprocessResult(null)
    setReprocessOpen(true)
  }

  const handleConfirmBatchReprocess = async () => {
    if (!user?.is_admin || reprocessingBatch) return
    setReprocessingBatch(true)
    try {
      const payload =
        reprocessScope === 'selected' && selectedDocIds.length > 0
          ? { document_ids: selectedDocIds, all_documents: false }
          : { all_documents: true }
      const res = await documentsApi.reprocessBatch(payload)
      setReprocessResult(res)
      if (res.error_count > 0 && res.reprocessed_count === 0) {
        toast.error('Erro no reprocessamento em lote', { description: formatReprocessToast(res) })
      } else {
        toast.success('Reprocessamento de PDFs concluído!', {
          description: `${formatReprocessToast(res)}. Dados ATC preservados.`,
        })
      }
      await Promise.all([loadData(page), invalidateReprocessQueries()])
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao reprocessar PDFs')
    } finally {
      setReprocessingBatch(false)
    }
  }

  const withBinaryCount = useMemo(() => documents.filter((d) => d.has_binary).length, [documents])
  const selectedWithBinaryCount = useMemo(
    () => documents.filter((d) => selectedDocIds.includes(d.id) && d.has_binary).length,
    [documents, selectedDocIds]
  )

  // Single Document Actions
  const handlePurgeSingle = async (doc: PdfDocument) => {
    if (!user?.is_admin) {
      toast.error('Apenas administradores podem liberar espaço em disco de documentos.')
      return
    }
    if (!confirm(`Deseja liberar o arquivo físico "${doc.filename}" do disco?\n\nTodas as ocorrências e notas continuarão preservadas no sistema.`)) return
    try {
      const res = await documentsApi.remove(doc.id, true, false)
      toast.success(res.message)
      loadData(page)
    } catch {
      toast.error('Erro ao liberar espaço do documento')
    }
  }

  const handleDeleteSingle = async (doc: PdfDocument) => {
    if (!user?.is_admin) {
      toast.error('Apenas administradores podem excluir documentos definitivamente do sistema.')
      return
    }
    if (!confirm(`ATENÇÃO: Deseja EXCLUIR DEFINITIVAMENTE o documento "${doc.filename}" e TODAS as suas ocorrências exclusivas?`)) return
    try {
      const res = await documentsApi.remove(doc.id, false, true)
      toast.success(res.message)
      loadData(page)
    } catch {
      toast.error('Erro ao excluir documento')
    }
  }

  // Calculate selected total bytes
  const selectedTotalBytes = useMemo(() => {
    return documents
      .filter((d) => selectedDocIds.includes(d.id))
      .reduce((acc, d) => acc + (d.file_size_bytes || 0), 0)
  }, [documents, selectedDocIds])

  return (
    <div className="flex flex-col h-full w-full overflow-hidden bg-background">
      {/* Top Header & Storage KPI Metric Cards */}
      <div className="bg-card border-b p-3 space-y-3 shrink-0 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-sm font-bold flex items-center gap-2 text-foreground">
              <FileText className="size-4 text-primary" />
              Gestão de Relatórios & Banco de Arquivos ({total})
            </h1>
            <p className="text-[11px] text-muted-foreground">
              Organização cronológica, auditoria de coordenadas e saneamento de armazenamento físico
            </p>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {/* Primary Tab Switcher: List vs Annual Calendar */}
            <div className="flex items-center gap-0.5 bg-muted/60 p-0.5 rounded-md border border-border/50">
              <Button
                type="button"
                size="xs"
                variant={activeTab === 'list' ? 'default' : 'ghost'}
                onClick={() => navigate('/documentos')}
                className="h-6.5 gap-1 text-xs"
              >
                <List className="size-3.5" />
                Lista de Documentos
              </Button>
              <Button
                type="button"
                size="xs"
                variant={activeTab === 'calendar' ? 'default' : 'ghost'}
                onClick={() => navigate('/documentos/calendario')}
                className="h-6.5 gap-1 text-xs"
              >
                <Calendar className="size-3.5" />
                Calendário Anual
              </Button>
            </div>

            {user?.is_admin && (
              <>
                <Button
                  size="xs"
                  variant="outline"
                  disabled={withBinaryCount === 0 || reprocessingBatch}
                  onClick={() => openBatchReprocessModal(selectedDocIds.length > 0 ? 'selected' : 'all')}
                  className="gap-1 border-sky-500/40 hover:bg-sky-500/10 text-sky-700 dark:text-sky-300 font-medium"
                  title={
                    withBinaryCount === 0
                      ? 'Nenhum PDF físico armazenado para reprocessar'
                      : 'Reprocessar PDFs armazenados sem perder flags, tags e pareceres ATC'
                  }
                >
                  <RefreshCw className={cn('size-3.5', reprocessingBatch && 'animate-spin')} />
                  Reprocessar PDFs
                </Button>

                <Button
                  size="xs"
                  variant="outline"
                  onClick={() => {
                    setCleanupAction('purge_binaries')
                    setCleanupOpen(true)
                  }}
                  className="gap-1 border-primary/30 hover:bg-primary/10 text-primary font-medium"
                >
                  <HardDrive className="size-3.5" />
                  Sanear Armazenamento
                </Button>
              </>
            )}

            <Button size="xs" onClick={() => setUploadOpen(true)} className="gap-1">
              <FileUp className="size-3.5" /> Inserir PDF SAP
            </Button>
          </div>
        </div>

        {/* Storage & Audit Metric Bar */}
        {stats && (
          <div className="space-y-2.5 pt-1 border-t border-border/40">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              <div className="bg-muted/30 p-2 rounded-md flex items-center gap-2.5">
                <div className="size-7 rounded bg-primary/10 text-primary flex items-center justify-center shrink-0">
                  <FileText className="size-3.5" />
                </div>
                <div className="overflow-hidden">
                  <span className="text-[10px] text-muted-foreground block truncate">Relatórios Ingeridos</span>
                  <span className="text-xs font-bold font-mono text-foreground block">
                    {stats.total_documents} arquivos
                  </span>
                  <span className="text-[10px] text-muted-foreground font-mono truncate block">
                    {stats.total_with_binary_documents ?? Math.max(0, stats.total_documents - stats.total_purged_documents)} em disco • {stats.total_purged_documents} otim.
                  </span>
                </div>
              </div>

              <div className="bg-muted/30 p-2 rounded-md flex items-center gap-2.5">
                <div className="size-7 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shrink-0">
                  <HardDrive className="size-3.5" />
                </div>
                <div className="overflow-hidden">
                  <span className="text-[10px] text-muted-foreground block truncate">PDFs Armazenados</span>
                  <span className="text-xs font-bold font-mono text-foreground block">
                    {formatBytes(stats.total_storage_bytes)}
                  </span>
                  {(stats.original_storage_bytes !== undefined || stats.ocr_storage_bytes !== undefined) && (
                    <span className="text-[10px] text-muted-foreground font-mono truncate block">
                      Orig: {formatBytes(stats.original_storage_bytes)} • OCR: {formatBytes(stats.ocr_storage_bytes)}
                    </span>
                  )}
                </div>
              </div>

              <div className="bg-muted/30 p-2 rounded-md flex items-center gap-2.5">
                <div className="size-7 rounded bg-amber-500/10 text-amber-600 dark:text-amber-400 flex items-center justify-center shrink-0">
                  <Database className="size-3.5" />
                </div>
                <div className="overflow-hidden">
                  <span className="text-[10px] text-muted-foreground block truncate">Banco de Dados</span>
                  <span className="text-xs font-bold font-mono text-foreground block">
                    {stats.database_size_bytes != null ? formatBytes(stats.database_size_bytes) : 'N/D'}
                  </span>
                  <span className="text-[10px] text-muted-foreground font-mono truncate block">
                    {stats.total_occurrences} registros mapeados
                  </span>
                </div>
              </div>

              <div className="bg-muted/30 p-2 rounded-md flex items-center gap-2.5">
                <div className="size-7 rounded bg-blue-500/10 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0">
                  <Calendar className="size-3.5" />
                </div>
                <div className="overflow-hidden">
                  <span className="text-[10px] text-muted-foreground block truncate">Cobertura do Acervo</span>
                  <span className="text-[11px] font-medium font-mono text-foreground truncate block">
                    {stats.oldest_report_date
                      ? `${fmtNaiveDate(stats.oldest_report_date)} → ${stats.newest_report_date ? fmtNaiveDate(stats.newest_report_date) : 'Hoje'}`
                      : 'Em sincronização'}
                  </span>
                </div>
              </div>
            </div>

            {/* Diagnostic Capacity & Health Banner (100% Informational / Zero Auto-Delete) */}
            {(() => {
              const health = stats.health_status || 'unknown'
              const capSource = stats.capacity_source || 'unknown'
              const usedPct =
                typeof stats.used_percent === 'number' && Number.isFinite(stats.used_percent)
                  ? Math.min(100, Math.max(0, stats.used_percent))
                  : null
              const sourceLabel =
                capSource === 'configured_quota'
                  ? `Cota Configurada (${stats.storage_quota_mb} MB)`
                  : capSource === 'host_disk'
                    ? 'Disco do Servidor'
                    : 'Não legível'

              return (
                <div
                  className={cn(
                    'rounded-md border p-2.5 text-xs space-y-2',
                    health === 'critical'
                      ? 'border-red-500/50 bg-red-500/10'
                      : health === 'warning'
                        ? 'border-amber-500/50 bg-amber-500/10'
                        : 'border-border/60 bg-muted/20'
                  )}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2 min-w-0">
                      {health === 'critical' ? (
                        <ShieldAlert className="size-4 text-red-600 dark:text-red-400 shrink-0" />
                      ) : health === 'warning' ? (
                        <AlertTriangle className="size-4 text-amber-600 dark:text-amber-400 shrink-0" />
                      ) : (
                        <HardDrive className="size-4 text-primary shrink-0" />
                      )}

                      <span className="font-semibold text-foreground">
                        Diagnóstico de Capacidade e Disco
                      </span>

                      <Badge variant="outline" className="text-[10px] font-mono">
                        {sourceLabel}
                      </Badge>

                      {health === 'critical' && (
                        <Badge variant="destructive" className="text-[10px]">
                          Espaço Crítico — Recomenda-se sanear PDFs armazenados
                        </Badge>
                      )}
                      {health === 'warning' && (
                        <Badge variant="warning" className="text-[10px]">
                          Alerta de Capacidade ({usedPct?.toFixed(1)}%)
                        </Badge>
                      )}
                    </div>

                    <div className="flex items-center gap-1.5 flex-wrap">
                      {stats.effective_capacity_bytes != null && (
                        <span className="text-[11px] font-mono text-foreground">
                          <strong>{formatBytes(stats.effective_used_bytes)}</strong> /{' '}
                          {formatBytes(stats.effective_capacity_bytes)}
                          {stats.effective_free_bytes != null && (
                            <span className="text-muted-foreground">
                              {' '}
                              ({formatBytes(stats.effective_free_bytes)} livres)
                            </span>
                          )}
                        </span>
                      )}

                      {user?.is_admin && (health === 'critical' || health === 'warning') && (
                        <Button
                          type="button"
                          size="xs"
                          variant={health === 'critical' ? 'destructive' : 'outline'}
                          onClick={() => {
                            setCleanupAction('purge_binaries')
                            setCleanupOpen(true)
                          }}
                          className="h-6 text-[11px] gap-1"
                        >
                          <HardDrive className="size-3" />
                          Sanear PDFs
                        </Button>
                      )}

                      {user?.is_admin && (
                        <Button
                          type="button"
                          size="xs"
                          variant="outline"
                          onClick={openQuotaModal}
                          className="h-6 text-[11px] gap-1"
                        >
                          <SlidersHorizontal className="size-3" />
                          Definir Cota / Parâmetros
                        </Button>
                      )}
                    </div>
                  </div>

                  {usedPct !== null && (
                    <div className="flex items-center gap-2">
                      <div className="flex-1 h-1.5 rounded-full bg-muted overflow-hidden">
                        <div
                          className={cn(
                            'h-full transition-all duration-300',
                            health === 'critical'
                              ? 'bg-red-500'
                              : health === 'warning'
                                ? 'bg-amber-500'
                                : 'bg-emerald-500'
                          )}
                          style={{ width: `${usedPct}%` }}
                        />
                      </div>
                      <span className="text-[10px] font-mono font-bold w-12 text-right">
                        {usedPct.toFixed(1)}%
                      </span>
                    </div>
                  )}

                  {(stats.diagnostic_message || (!stats.disk_readable && !stats.storage_quota_mb)) && (
                    <p className="text-[11px] text-muted-foreground">
                      {stats.diagnostic_message ||
                        'Não foi possível ler o disco do servidor automaticamente. Configure uma Cota Diagnóstica em MB para monitorar a capacidade.'}
                    </p>
                  )}
                </div>
              )
            })()}
          </div>
        )}

        {/* Filter and View Toolbar (List tab only) */}
        {activeTab === 'list' && (
        <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-border/40 text-xs">
          {/* Search Box */}
          <div className="relative flex-1 min-w-0 w-full sm:w-auto sm:min-w-[200px] max-w-sm">
            <Search className="absolute left-2.5 top-2 size-3.5 text-muted-foreground" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filtrar por nome do arquivo (ex: 19_10, IPAG)..."
              className="pl-8 h-7 text-xs bg-background"
            />
            {search && (
              <button
                onClick={() => setSearch('')}
                className="absolute right-2 top-1.5 text-muted-foreground hover:text-foreground"
              >
                <X className="size-3.5" />
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {/* View Switcher */}
            <div className="flex items-center gap-0.5 bg-muted/60 p-0.5 rounded-md">
              <Button
                size="xs"
                variant={viewMode === 'grouped' ? 'default' : 'ghost'}
                onClick={() => setViewMode('grouped')}
                className="h-6 gap-1"
                title="Agrupar por Mês / Ano"
              >
                <Layers className="size-3" />
                <span className="hidden sm:inline">Por Mês</span>
              </Button>
              <Button
                size="xs"
                variant={viewMode === 'table' ? 'default' : 'ghost'}
                onClick={() => setViewMode('table')}
                className="h-6 gap-1"
                title="Tabela Plana Contínua"
              >
                <List className="size-3" />
                <span className="hidden sm:inline">Tabela Plana</span>
              </Button>
            </div>

            {/* Binary / Storage Status Filter */}
            <div className="flex items-center gap-0.5 bg-muted/60 p-0.5 rounded-md">
              <Button
                size="xs"
                variant={binaryFilter === 'all' ? 'default' : 'ghost'}
                onClick={() => setBinaryFilter('all')}
                className="h-6"
              >
                Todos
              </Button>
              <Button
                size="xs"
                variant={binaryFilter === 'with_binary' ? 'default' : 'ghost'}
                onClick={() => setBinaryFilter('with_binary')}
                className="h-6"
                title="Apenas relatórios com arquivo PDF preservado no disco"
              >
                Com PDF
              </Button>
              <Button
                size="xs"
                variant={binaryFilter === 'purged' ? 'default' : 'ghost'}
                onClick={() => setBinaryFilter('purged')}
                className="h-6"
                title="Apenas relatórios com espaço otimizado (binário liberado)"
              >
                Otimizados
              </Button>
            </div>

            {/* Period Quick Filter */}
            <div className="flex items-center gap-0.5 bg-muted/60 p-0.5 rounded-md">
              <Button
                size="xs"
                variant={periodFilter === 'all' ? 'default' : 'ghost'}
                onClick={() => setPeriodFilter('all')}
                className="h-6"
              >
                Todo Período
              </Button>
              <Button
                size="xs"
                variant={periodFilter === '7d' ? 'default' : 'ghost'}
                onClick={() => setPeriodFilter('7d')}
                className="h-6"
              >
                7d
              </Button>
              <Button
                size="xs"
                variant={periodFilter === '30d' ? 'default' : 'ghost'}
                onClick={() => setPeriodFilter('30d')}
                className="h-6"
              >
                30d
              </Button>
              <Button
                size="xs"
                variant={periodFilter === 'this_month' ? 'default' : 'ghost'}
                onClick={() => setPeriodFilter('this_month')}
                className="h-6"
              >
                Este Mês
              </Button>
            </div>

            {/* Sort Dropdown */}
            <div className="flex items-center gap-1">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button size="xs" variant="outline" className="h-6 gap-1">
                    <ArrowUpDown className="size-3 text-muted-foreground" />
                    <span>Ordenar</span>
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="text-xs">
                  <DropdownMenuItem onClick={() => setSortKey('recent')}>
                    Mais Recentes Primeiro {sortKey === 'recent' && '✓'}
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => setSortKey('oldest')}>
                    Mais Antigos Primeiro {sortKey === 'oldest' && '✓'}
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => setSortKey('name')}>
                    Nome do Arquivo (A-Z) {sortKey === 'name' && '✓'}
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => setSortKey('size')}>
                    Maior Tamanho em Disco {sortKey === 'size' && '✓'}
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => setSortKey('occurrences')}>
                    Mais Ocorrências {sortKey === 'occurrences' && '✓'}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          </div>
        </div>
        )}
      </div>

      {/* Main Content Area */}
      <div className="flex-1 overflow-y-auto p-4 max-w-7xl mx-auto w-full space-y-4">
        {activeTab === 'calendar' ? (
          <DocumentAnnualCalendar
            onOpenUpload={() => setUploadOpen(true)}
            onDataMutated={() => loadData(page)}
            refreshKey={calendarRefreshKey}
          />
        ) : loading ? (
          <div className="flex items-center justify-center p-16 text-muted-foreground">
            <Loader2 className="size-6 animate-spin mr-2" />
            <span>Carregando acervo de relatórios...</span>
          </div>
        ) : filteredDocuments.length === 0 ? (
          <div className="p-16 text-center text-muted-foreground border rounded-lg bg-card">
            <FileText className="size-10 mb-2 mx-auto opacity-30" />
            <p className="font-semibold text-sm">Nenhum relatório encontrado</p>
            <p className="text-xs mt-1">Ajuste os filtros de pesquisa ou insira novos PDFs SAP.</p>
          </div>
        ) : viewMode === 'grouped' ? (
          /* Grouped by Month View */
          <div className="space-y-4">
            {groupedDocuments.map((group) => {
              const isCollapsed = collapsedGroups[group.key] || false
              const allInGroupSelected = group.items.length > 0 && group.items.every((d) => selectedDocIds.includes(d.id))
              const someInGroupSelected = group.items.some((d) => selectedDocIds.includes(d.id))

              return (
                <div key={group.key} className="border rounded-lg bg-card overflow-hidden shadow-2xs">
                  {/* Group Header */}
                  <div className="p-2.5 bg-muted/40 border-b flex items-center justify-between gap-3 text-xs">
                    <div className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={allInGroupSelected}
                        ref={(el) => {
                          if (el) el.indeterminate = someInGroupSelected && !allInGroupSelected
                        }}
                        onChange={() => toggleGroupSelection(group.items)}
                        className="rounded border-border size-3.5 cursor-pointer text-primary focus:ring-primary"
                        title="Selecionar todos os relatórios deste mês"
                      />

                      <button
                        onClick={() => toggleGroupCollapse(group.key)}
                        className="flex items-center gap-1.5 font-bold text-foreground hover:text-primary transition-colors text-left"
                      >
                        {isCollapsed ? <ChevronRight className="size-4" /> : <ChevronDown className="size-4" />}
                        <FolderArchive className="size-4 text-primary" />
                        <span>{group.label}</span>
                      </button>

                      <Badge variant="outline" className="text-[10px] font-mono">
                        {group.items.length} {group.items.length === 1 ? 'relatório' : 'relatórios'}
                      </Badge>
                    </div>

                    <div className="flex items-center gap-3 text-[11px] text-muted-foreground font-mono">
                      <span>Espaço: <strong className="text-foreground">{formatBytes(group.totalSize)}</strong></span>
                      <span className="hidden sm:inline">•</span>
                      <span className="hidden sm:inline">Ocorrências: <strong className="text-primary">{group.totalOccurrences}</strong></span>
                    </div>
                  </div>

                  {/* Group Items Table */}
                  {!isCollapsed && (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-muted/20 border-b text-muted-foreground text-[10px] uppercase tracking-wider">
                          <tr>
                            <th className="p-2 w-8 text-center"></th>
                            <th className="p-2">Nome do Arquivo &amp; Status</th>
                            <th className="p-2 hidden md:table-cell">Período de Turno</th>
                            <th className="p-2 hidden xl:table-cell">Emissão</th>
                            <th className="p-2 text-center hidden sm:table-cell">Págs</th>
                            <th className="p-2 text-center">Ocorr.</th>
                            <th className="p-2 hidden 2xl:table-cell">Disco</th>
                            <th className="p-2 text-right">Ações</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border/30">
                          {group.items.map((doc) => (
                            <DocumentRow
                              key={doc.id}
                              doc={doc}
                              isSelected={selectedDocIds.includes(doc.id)}
                              onToggleSelect={() => toggleDocSelection(doc.id)}
                              onReprocessSingle={() => handleReprocessSingle(doc)}
                              isReprocessing={reprocessingDocId === doc.id}
                              onPurgeSingle={() => handlePurgeSingle(doc)}
                              onDeleteSingle={() => handleDeleteSingle(doc)}
                              formatBytes={formatBytes}
                              navigate={navigate}
                              isAdmin={Boolean(user?.is_admin)}
                            />
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        ) : (
          /* Table View */
          <div className="border rounded-lg bg-card overflow-hidden shadow-2xs">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-muted/40 border-b text-muted-foreground text-[11px]">
                  <tr>
                    <th className="p-3 w-8 text-center">
                      <input
                        type="checkbox"
                        checked={filteredDocuments.length > 0 && filteredDocuments.every((d) => selectedDocIds.includes(d.id))}
                        onChange={toggleAllVisible}
                        className="rounded border-border size-3.5 cursor-pointer text-primary focus:ring-primary"
                        title="Selecionar todos os visíveis"
                      />
                    </th>
                    <th className="p-2">Nome do Arquivo</th>
                    <th className="p-2 hidden md:table-cell">Período de Turno</th>
                    <th className="p-2 hidden xl:table-cell">Emissão</th>
                    <th className="p-2 text-center hidden sm:table-cell">Págs</th>
                    <th className="p-2 text-center">Ocorr.</th>
                    <th className="p-2 hidden 2xl:table-cell">Disco</th>
                    <th className="p-2 text-right">Ações</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/40">
                  {filteredDocuments.map((doc) => (
                    <DocumentRow
                      key={doc.id}
                      doc={doc}
                      isSelected={selectedDocIds.includes(doc.id)}
                      onToggleSelect={() => toggleDocSelection(doc.id)}
                      onReprocessSingle={() => handleReprocessSingle(doc)}
                      isReprocessing={reprocessingDocId === doc.id}
                      onPurgeSingle={() => handlePurgeSingle(doc)}
                      onDeleteSingle={() => handleDeleteSingle(doc)}
                      formatBytes={formatBytes}
                      navigate={navigate}
                      isAdmin={Boolean(user?.is_admin)}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* Pagination Controls */}
        {Math.ceil(total / pageSize) > 1 && (
          <div className="flex items-center justify-between p-3 border rounded-lg bg-card text-xs">
            <span className="text-muted-foreground">
              Mostrando {Math.min((page - 1) * pageSize + 1, total)} - {Math.min(page * pageSize, total)} de {total} documentos
            </span>
            <div className="flex items-center gap-2">
              <Button
                size="xs"
                variant="outline"
                disabled={page <= 1 || loading}
                onClick={() => {
                  const newPage = page - 1
                  setPage(newPage)
                  loadData(newPage)
                }}
              >
                Anterior
              </Button>
              <span className="font-mono text-muted-foreground">
                Página {page} de {Math.max(1, Math.ceil(total / pageSize))}
              </span>
              <Button
                size="xs"
                variant="outline"
                disabled={page >= Math.ceil(total / pageSize) || loading}
                onClick={() => {
                  const newPage = page + 1
                  setPage(newPage)
                  loadData(newPage)
                }}
              >
                Próxima
              </Button>
            </div>
          </div>
        )}
      </div>

      {/* Floating Batch Action Bar when documents are selected */}
      {selectedDocIds.length > 0 && (
        <div className="fixed bottom-3 left-1/2 -translate-x-1/2 z-40 max-w-[calc(100vw-1rem)] bg-popover/95 border border-primary/30 backdrop-blur-md px-3 py-2 rounded-xl shadow-xl flex flex-wrap items-center justify-center gap-2 text-xs animate-in slide-in-from-bottom-3 duration-200">
          <div className="flex items-center gap-2 pr-2 sm:border-r">
            <div className="size-5 rounded-full bg-primary text-primary-foreground font-bold flex items-center justify-center text-[11px]">
              {selectedDocIds.length}
            </div>
            <span className="font-semibold text-foreground">
              {selectedDocIds.length} {selectedDocIds.length === 1 ? 'relatório selecionado' : 'relatórios selecionados'}
            </span>
            <Badge variant="outline" className="text-[10px] font-mono">
              ~{formatBytes(selectedTotalBytes)}
            </Badge>
          </div>

          <div className="flex items-center gap-2">
            {user?.is_admin && (
              <>
                <Button
                  size="xs"
                  variant="outline"
                  disabled={selectedWithBinaryCount === 0 || reprocessingBatch}
                  onClick={() => openBatchReprocessModal('selected')}
                  className="gap-1.5 border-sky-500/40 hover:bg-sky-500/10 text-sky-700 dark:text-sky-300 font-medium"
                  title={
                    selectedWithBinaryCount === 0
                      ? 'Nenhum dos PDFs selecionados possui binário em disco'
                      : 'Reprocessar relatórios selecionados preservando dados ATC'
                  }
                >
                  <RefreshCw className={cn('size-3', reprocessingBatch && 'animate-spin')} />
                  Reprocessar Selecionados
                </Button>

                <Button
                  size="xs"
                  variant="outline"
                  onClick={() => {
                    setCleanupAction('purge_binaries')
                    setCleanupOpen(true)
                  }}
                  className="gap-1.5 border-emerald-500/40 hover:bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-medium"
                >
                  <Sparkles className="size-3 text-emerald-500" />
                  Liberar Espaço Físico
                </Button>

                <Button
                  size="xs"
                  variant="destructive"
                  onClick={() => {
                    setCleanupAction('delete_complete')
                    setCleanupOpen(true)
                  }}
                  className="gap-1.5"
                >
                  <Trash2 className="size-3" />
                  Excluir Relatórios e Ocorrências
                </Button>
              </>
            )}

            <Button
              size="xs"
              variant="ghost"
              onClick={() => setSelectedDocIds([])}
              className="text-muted-foreground hover:text-foreground h-7"
            >
              Desmarcar
            </Button>
          </div>
        </div>
      )}

      {/* Upload Modal */}
      <UploadModal open={uploadOpen} onOpenChange={setUploadOpen} onSuccess={loadData} />

      {/* Smart Cleanup & Sanitization Modal */}
      {cleanupOpen && (
        <DocumentCleanupModal
          open={cleanupOpen}
          onOpenChange={setCleanupOpen}
          initialAction={cleanupAction}
          selectedDocIds={selectedDocIds}
          allDocuments={documents}
          onSuccess={() => {
            setSelectedDocIds([])
            loadData()
          }}
        />
      )}

      {/* Non-destructive Batch Reprocess Confirmation & Result Modal */}
      <Dialog
        open={reprocessOpen}
        onOpenChange={(open) => {
          if (!reprocessingBatch) setReprocessOpen(open)
        }}
      >
        <DialogContent className="sm:max-w-lg max-w-[95vw] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold flex items-center gap-2">
              <RefreshCw className={cn('size-4 text-sky-600', reprocessingBatch && 'animate-spin')} />
              Reprocessar PDFs Armazenados (Não-Destrutivo)
            </DialogTitle>
            <DialogDescription className="text-xs">
              Atualiza os campos extraídos do SAP e coordenadas do PDF usando o extrator atual.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-3 py-1 text-xs">
            <div className="p-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 text-emerald-900 dark:text-emerald-200 space-y-1">
              <p className="font-semibold flex items-center gap-1.5">
                <ShieldCheck className="size-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
                Preservação Integral das Análises ATC
              </p>
              <p className="text-[11px] leading-relaxed">
                Flags (<strong>Analisar</strong>, <strong>Relevante</strong>, <strong>Reunião</strong>),{' '}
                <strong>Status ATC</strong>, <strong>Prioridade</strong>, <strong>Tags</strong>,{' '}
                <strong>Pareceres/Comentários</strong> e baixas manuais de Jump são <strong>100% preservados</strong>.
              </p>
            </div>

            {!reprocessResult ? (
              <div className="space-y-2">
                <span className="font-semibold text-foreground block">Escopo do Reprocessamento:</span>
                <div className="space-y-1.5">
                  {selectedDocIds.length > 0 && (
                    <label className="flex items-center justify-between gap-2 p-2 rounded border cursor-pointer hover:bg-muted/40">
                      <span className="flex items-center gap-2">
                        <input
                          type="radio"
                          name="reprocess-scope"
                          checked={reprocessScope === 'selected'}
                          onChange={() => setReprocessScope('selected')}
                          className="size-3.5"
                        />
                        <span>Somente selecionados ({selectedDocIds.length} arquivo(s))</span>
                      </span>
                      <Badge variant="outline" className="text-[10px] font-mono">
                        {selectedWithBinaryCount} com PDF
                      </Badge>
                    </label>
                  )}

                  <label className="flex items-center justify-between gap-2 p-2 rounded border cursor-pointer hover:bg-muted/40">
                    <span className="flex items-center gap-2">
                      <input
                        type="radio"
                        name="reprocess-scope"
                        checked={reprocessScope === 'all'}
                        onChange={() => setReprocessScope('all')}
                        className="size-3.5"
                      />
                      <span>Todo o acervo com PDF em disco ({total} arquivo(s))</span>
                    </span>
                    <Badge variant="outline" className="text-[10px] font-mono">
                      {withBinaryCount} com PDF
                    </Badge>
                  </label>
                </div>

                {((reprocessScope === 'selected' && selectedDocIds.length > selectedWithBinaryCount) ||
                  (reprocessScope === 'all' && documents.length > withBinaryCount)) && (
                  <p className="text-[11px] text-amber-700 dark:text-amber-300 flex items-center gap-1.5">
                    <Info className="size-3.5 shrink-0" />
                    Documentos com binário já liberado do disco serão ignorados com segurança.
                  </p>
                )}
              </div>
            ) : (
              <div className="space-y-2.5">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center">
                  <div className="p-2 rounded border bg-muted/30">
                    <span className="text-[10px] text-muted-foreground block">Reprocessados</span>
                    <strong className="text-sm font-mono text-emerald-600 dark:text-emerald-400">
                      {reprocessResult.reprocessed_count}
                    </strong>
                  </div>
                  <div className="p-2 rounded border bg-muted/30">
                    <span className="text-[10px] text-muted-foreground block">Atualizadas</span>
                    <strong className="text-sm font-mono text-primary">{reprocessResult.total_updated}</strong>
                  </div>
                  <div className="p-2 rounded border bg-muted/30">
                    <span className="text-[10px] text-muted-foreground block">Criadas</span>
                    <strong className="text-sm font-mono text-foreground">{reprocessResult.total_created}</strong>
                  </div>
                  <div className="p-2 rounded border bg-muted/30">
                    <span className="text-[10px] text-muted-foreground block">Ausentes/Erros</span>
                    <strong className="text-sm font-mono text-amber-600 dark:text-amber-400">
                      {reprocessResult.skipped_missing_count + reprocessResult.error_count}
                    </strong>
                  </div>
                </div>

                <div className="max-h-52 overflow-y-auto border rounded-md divide-y divide-border/50">
                  {reprocessResult.items.map((item) => (
                    <div key={item.document_id} className="px-2.5 py-1.5 flex items-center justify-between gap-2 text-[11px]">
                      <div className="min-w-0">
                        <p className="font-mono truncate font-medium text-foreground">{item.filename}</p>
                        {item.message && (
                          <p className="text-[10px] text-muted-foreground truncate">{item.message}</p>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <Badge
                          variant={
                            item.status === 'reprocessed'
                              ? 'success'
                              : item.status === 'missing_file'
                                ? 'secondary'
                                : 'destructive'
                          }
                          className="text-[9px]"
                        >
                          {item.status === 'reprocessed'
                            ? `${item.updated_count} at. / ${item.created_count} cr.`
                            : item.status === 'missing_file'
                              ? 'Sem PDF'
                              : 'Erro'}
                        </Badge>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          <DialogFooter>
            {reprocessResult ? (
              <Button
                size="sm"
                onClick={() => {
                  setReprocessOpen(false)
                  setSelectedDocIds([])
                }}
              >
                <CheckCircle2 className="size-3.5 mr-1.5" /> Concluir
              </Button>
            ) : (
              <>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setReprocessOpen(false)}
                  disabled={reprocessingBatch}
                >
                  Cancelar
                </Button>
                <Button
                  size="sm"
                  onClick={handleConfirmBatchReprocess}
                  disabled={
                    reprocessingBatch ||
                    (reprocessScope === 'selected' ? selectedWithBinaryCount === 0 : withBinaryCount === 0)
                  }
                  className="bg-sky-600 hover:bg-sky-700 text-white"
                >
                  {reprocessingBatch ? (
                    <>
                      <Loader2 className="size-3.5 mr-1.5 animate-spin" />
                      Reprocessando...
                    </>
                  ) : (
                    <>
                      <RefreshCw className="size-3.5 mr-1.5" />
                      Iniciar Reprocessamento
                    </>
                  )}
                </Button>
              </>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Diagnostic Storage Quota & Thresholds Modal */}
      <Dialog open={quotaOpen} onOpenChange={setQuotaOpen}>
        <DialogContent className="sm:max-w-md max-w-[95vw]">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold flex items-center gap-2">
              <SlidersHorizontal className="size-4 text-primary" />
              Parâmetros Diagnósticos de Capacidade
            </DialogTitle>
            <DialogDescription className="text-xs">
              Configuração exclusivamente informativa para alertas visuais. Nenhum PDF é apagado automaticamente.
            </DialogDescription>
          </DialogHeader>

          {loadingQuota ? (
            <div className="py-8 flex items-center justify-center text-xs text-muted-foreground gap-2">
              <Loader2 className="size-4 animate-spin" /> Carregando configurações...
            </div>
          ) : (
            <form onSubmit={handleSaveQuota} className="space-y-3 text-xs">
              <div>
                <label className="font-medium text-foreground block mb-1">
                  Cota Diagnóstica de Armazenamento (MB)
                </label>
                <Input
                  type="number"
                  min={1}
                  step={1}
                  value={quotaMbInput}
                  onChange={(e) => setQuotaMbInput(e.target.value)}
                  placeholder="Vazio = leitura automática do disco do servidor"
                  className="h-8 text-xs font-mono"
                />
                <span className="text-[10px] text-muted-foreground block mt-1">
                  Deixe em branco para monitorar automaticamente o disco do servidor. Quando preenchido, usa (PDFs + Banco) / Cota.
                </span>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="font-medium text-foreground block mb-1">Alerta Amarelo (%)</label>
                  <Input
                    type="number"
                    min={1}
                    max={98}
                    value={warningPctInput}
                    onChange={(e) => setWarningPctInput(e.target.value)}
                    className="h-8 text-xs font-mono"
                  />
                </div>
                <div>
                  <label className="font-medium text-foreground block mb-1">Alerta Crítico (%)</label>
                  <Input
                    type="number"
                    min={2}
                    max={99}
                    value={criticalPctInput}
                    onChange={(e) => setCriticalPctInput(e.target.value)}
                    className="h-8 text-xs font-mono"
                  />
                </div>
              </div>

              <DialogFooter className="pt-2">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setQuotaOpen(false)}
                  disabled={savingQuota}
                >
                  Cancelar
                </Button>
                <Button type="submit" size="sm" disabled={savingQuota}>
                  {savingQuota ? (
                    <>
                      <Loader2 className="size-3.5 mr-1.5 animate-spin" /> Salvando...
                    </>
                  ) : (
                    'Salvar Parâmetros'
                  )}
                </Button>
              </DialogFooter>
            </form>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}

interface DocumentRowProps {
  doc: PdfDocument
  isSelected: boolean
  onToggleSelect: () => void
  onReprocessSingle: () => void
  isReprocessing?: boolean
  onPurgeSingle: () => void
  onDeleteSingle: () => void
  formatBytes: (b?: number) => string
  navigate: (path: string) => void
  isAdmin?: boolean
}

function DocumentRow({
  doc,
  isSelected,
  onToggleSelect,
  onReprocessSingle,
  isReprocessing = false,
  onPurgeSingle,
  onDeleteSingle,
  formatBytes,
  navigate,
  isAdmin,
}: DocumentRowProps) {
  return (
    <tr
      className={cn(
        'transition-colors hover:bg-muted/20',
        isSelected && 'bg-primary/5'
      )}
    >
      <td className="p-2 text-center">
        <input
          type="checkbox"
          checked={isSelected}
          onChange={onToggleSelect}
          className="rounded border-border size-3.5 cursor-pointer text-primary focus:ring-primary"
        />
      </td>

      {/* Filename & Binary Status */}
      <td className="p-2 font-medium text-foreground">
        <div className="flex items-center gap-2">
          {doc.has_binary ? (
            <FileText className="size-4 text-primary shrink-0" />
          ) : (
            <span title="Binário liberado do disco — Dados preservados">
              <FileCheck className="size-4 text-emerald-500 shrink-0" />
            </span>
          )}

          <div className="flex flex-col overflow-hidden">
            <span className="truncate max-w-[150px] sm:max-w-[200px] lg:max-w-[240px] xl:max-w-[280px] font-mono text-[11px] text-foreground">
              {doc.filename}
            </span>
            <div className="flex items-center gap-1.5 mt-0.5">
              {doc.has_binary ? (
                <span className="text-[10px] text-muted-foreground font-mono">
                  {formatBytes(doc.file_size_bytes)}
                </span>
              ) : (
                <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-medium">
                  Espaço Otimizado (Dados Preservados)
                </span>
              )}
              {doc.ocr_applied && (
                <span className="text-[9px] bg-sky-500/10 text-sky-600 dark:text-sky-400 px-1 rounded font-mono">
                  OCR
                </span>
              )}
            </div>
          </div>
        </div>

        {doc.parse_warnings && doc.parse_warnings.length > 0 && (
          <p className="text-[10px] text-amber-600 dark:text-amber-400 mt-0.5 pl-6">
            ⚠️ {doc.parse_warnings[0]}
          </p>
        )}
      </td>

      {/* Shift Period */}
      <td className="p-2 text-muted-foreground text-[11px] whitespace-nowrap hidden md:table-cell">
        {doc.report_period_start ? (
          <span>
            {fmtNaiveDateTime(doc.report_period_start)}
            {' → '}
            {doc.report_period_end ? fmtNaiveDateTime(doc.report_period_end) : ''}
          </span>
        ) : (
          '-'
        )}
      </td>

      {/* Emission Date */}
      <td className="p-2 text-muted-foreground text-[11px] whitespace-nowrap hidden xl:table-cell">
        {doc.emitted_at ? fmtNaiveDateTime(doc.emitted_at) : '-'}
      </td>

      {/* Pages */}
      <td className="p-2 text-center font-mono text-muted-foreground text-[11px] hidden sm:table-cell">
        {doc.page_count}
      </td>

      {/* Occurrences count */}
      <td className="p-2 text-center font-bold font-mono text-primary text-xs">
        {doc.occurrence_count}
      </td>

      {/* Size / Status Badge */}
      <td className="p-2 text-[11px] font-mono hidden 2xl:table-cell">
        {doc.has_binary ? (
          <Badge variant="outline" className="text-[10px] font-mono font-normal">
            {formatBytes(doc.file_size_bytes)}
          </Badge>
        ) : (
          <Badge variant="outline" className="text-[9px] font-medium bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30">
            Liberado
          </Badge>
        )}
      </td>

      {/* Actions */}
      <td className="p-2 text-right whitespace-nowrap">
        <div className="flex items-center justify-end gap-1">
          <Button
            size="xs"
            variant="outline"
            onClick={() => navigate(`/ocorrencias?document_ids=${doc.id}`)}
            className="h-6 text-[11px] gap-1"
            title="Abrir ocorrências deste PDF"
          >
            <Eye className="size-3" />
            <span className="hidden sm:inline">Ocorrências</span>
          </Button>

          {isAdmin && (
            <span
              title={
                doc.has_binary
                  ? 'Reprocessar este PDF para atualizar dados SAP e bboxes (preserva flags, tags e pareceres ATC)'
                  : 'Arquivo PDF físico indisponível (binário liberado no saneamento)'
              }
            >
              <Button
                size="xs"
                variant="outline"
                disabled={!doc.has_binary || isReprocessing}
                onClick={onReprocessSingle}
                className="h-6 px-1.5 text-[11px] gap-1 text-sky-700 dark:text-sky-300 border-sky-500/30 hover:bg-sky-500/10 disabled:opacity-40"
                aria-label={`Reprocessar ${doc.filename}`}
              >
                <RefreshCw className={cn('size-3', isReprocessing && 'animate-spin')} />
                <span className="hidden lg:inline">Reprocessar</span>
              </Button>
            </span>
          )}

          {doc.has_binary ? (
            <Button
              size="xs"
              variant="ghost"
              onClick={() => window.open(documentsApi.fileUrl(doc.id), '_blank')}
              className="h-6 px-1.5"
              title="Abrir PDF original em nova aba"
            >
              <ExternalLink className="size-3 text-muted-foreground" />
            </Button>
          ) : (
            <Button
              size="xs"
              variant="ghost"
              disabled
              className="h-6 px-1.5 opacity-40 cursor-not-allowed"
              title="Arquivo binário físico liberado no saneamento"
            >
              <ExternalLink className="size-3 text-muted-foreground" />
            </Button>
          )}

          {/* More Actions Dropdown */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="xs" variant="ghost" className="h-6 px-1 text-muted-foreground hover:text-foreground">
                <MoreVertical className="size-3" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="text-xs">
              {isAdmin && doc.has_binary && (
                <DropdownMenuItem onClick={onPurgeSingle} className="text-emerald-600 dark:text-emerald-400 gap-1.5 cursor-pointer">
                  <Sparkles className="size-3.5" />
                  Liberar Espaço Físico (Manter Dados)
                </DropdownMenuItem>
              )}
              {isAdmin && doc.has_binary && <DropdownMenuSeparator />}
              {isAdmin && (
                <DropdownMenuItem onClick={onDeleteSingle} className="text-destructive gap-1.5 cursor-pointer">
                  <Trash2 className="size-3.5" />
                  Excluir Documento e Ocorrências
                </DropdownMenuItem>
              )}
              {!isAdmin && (
                <div className="p-2 text-muted-foreground text-[10px]">
                  Sem ações administrativas disponíveis
                </div>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </td>
    </tr>
  )
}
