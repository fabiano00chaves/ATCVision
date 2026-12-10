import React, { useMemo, useRef, useState } from 'react'
import { documentsApi } from '@/api'
import type { UploadConflictDecision, UploadResultItem } from '@/api/types'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Badge } from '@/components/ui/badge'
import { UploadConflictCard } from '@/components/layout/UploadConflictCard'
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ClipboardList,
  Copy,
  FileDiff,
  FilePlus2,
  FileUp,
  Info,
  Loader2,
  Trash2,
  UploadCloud,
  X,
} from 'lucide-react'
import { toast } from 'sonner'
import { cn, copyToClipboard, formatBytes } from '@/lib/utils'
import { fmtNaiveDate, fmtSystemDateTime } from '@/lib/datetime'

interface UploadModalProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onSuccess?: () => void
}

interface QueuedFile {
  key: string
  file: File
  status: 'pending' | 'uploading' | 'done' | 'error'
  progress: number
  result?: UploadResultItem
  errorMsg?: string
}

type LogFilter = 'all' | 'alerts' | 'conflicts' | 'duplicates'

function fileKey(f: File): string {
  return `${f.name}__${f.size}__${f.lastModified}`
}

function getExtractedCount(r?: UploadResultItem): number | undefined {
  if (!r) return undefined
  if (typeof r.occurrences_extracted === 'number') return r.occurrences_extracted
  if (r.document && typeof r.document.occurrence_count === 'number') return r.document.occurrence_count
  return undefined
}

function isZeroRecordsItem(r?: UploadResultItem): boolean {
  if (!r) return false
  if (r.alert_codes?.includes('zero_records')) return true
  const ext = getExtractedCount(r)
  return (
    ext === 0 &&
    r.status !== 'error' &&
    r.status !== 'duplicate' &&
    r.status !== 'discarded'
  )
}

function isLowRecordsItem(r?: UploadResultItem): boolean {
  if (!r) return false
  if (r.alert_codes?.includes('low_records')) return true
  const ext = getExtractedCount(r)
  return (
    typeof ext === 'number' &&
    ext > 0 &&
    ext < 10 &&
    r.status !== 'error' &&
    r.status !== 'duplicate' &&
    r.status !== 'discarded'
  )
}

function hasOcrApplied(r?: UploadResultItem): boolean {
  return Boolean(r?.ocr_applied || r?.document?.ocr_applied)
}

function getParseWarnings(r?: UploadResultItem): string[] {
  if (!r) return []
  if (r.parse_warnings && r.parse_warnings.length > 0) return r.parse_warnings
  return r.document?.parse_warnings || []
}

function buildItemLogText(q: QueuedFile): string {
  const r = q.result
  const lines: string[] = []
  const stLabel =
    q.status === 'error' || r?.status === 'error'
      ? 'ERRO'
      : r?.status === 'conflict'
        ? 'CONFLITO'
        : r?.status === 'duplicate'
          ? 'DUPLICADO SHA-256'
          : r?.status === 'discarded'
            ? 'DESCARTADO (ANTIGO MANTIDO)'
            : isZeroRecordsItem(r)
              ? 'ALERTA (0 REGISTROS)'
              : isLowRecordsItem(r)
                ? 'ALERTA (<10 REGISTROS)'
                : 'SUCESSO'

  const ext = getExtractedCount(r)
  const metaParts: string[] = [`[${stLabel}]`, q.file.name]
  if (ext !== undefined) metaParts.push(`extraídos=${ext}`)
  if (r) metaParts.push(`novos=${r.occurrences_created}`, `atualizados=${r.occurrences_updated}`)
  if (hasOcrApplied(r)) metaParts.push('OCR=sim')
  lines.push(metaParts.join(' | '))

  if (q.errorMsg || r?.error) {
    lines.push(`  Erro: ${q.errorMsg || r?.error}`)
  }
  if (r?.duplicate_of) {
    lines.push(
      `  Duplicado de: ${r.duplicate_of.filename} (${r.duplicate_of.occurrences_count} reg.)`
    )
  }
  if (r?.alerts?.length) {
    for (const a of r.alerts) lines.push(`  Alerta: ${a}`)
  }
  for (const w of getParseWarnings(r)) {
    lines.push(`  Parser: ${w}`)
  }
  if (r?.conflict) {
    lines.push(`  Conflito: ${r.conflict.reasons.join('; ')}`)
    lines.push(
      `  Diff: +${r.conflict.diff_summary.added_count} novos, ~${r.conflict.diff_summary.changed_count} alterados, ${r.conflict.diff_summary.only_in_old_count} apenas no antigo`
    )
  }
  return lines.join('\n')
}

export function UploadModal({ open, onOpenChange, onSuccess }: UploadModalProps) {
  const [queue, setQueue] = useState<QueuedFile[]>([])
  const [uploading, setUploading] = useState(false)
  const [finished, setFinished] = useState(false)
  const [dragActive, setDragActive] = useState(false)
  const [resolvingKeys, setResolvingKeys] = useState<Record<string, boolean>>({})
  const [logFilter, setLogFilter] = useState<LogFilter>('all')
  const dragDepthRef = useRef(0)
  const inputRef = useRef<HTMLInputElement>(null)

  const addIncomingFiles = (incoming: FileList | File[]) => {
    const arr = Array.from(incoming)
    const pdfs = arr.filter(
      (f) => f.name.toLowerCase().endsWith('.pdf') || f.type === 'application/pdf'
    )
    const ignoredCount = arr.length - pdfs.length
    if (ignoredCount > 0) {
      toast.warning(`${ignoredCount} arquivo(s) ignorado(s): apenas arquivos .PDF são aceitos.`)
    }
    if (!pdfs.length) return

    setQueue((prev) => {
      // If a previous batch had already finished (with no unresolved conflicts), start fresh
      const hasPendingConflicts = prev.some((q) => q.result?.status === 'conflict')
      const base = finished && !hasPendingConflicts ? [] : prev
      const existingKeys = new Set(base.map((q) => q.key))
      const additions: QueuedFile[] = []
      let dupes = 0
      for (const f of pdfs) {
        const k = fileKey(f)
        if (existingKeys.has(k)) {
          dupes++
          continue
        }
        existingKeys.add(k)
        additions.push({
          key: k,
          file: f,
          status: 'pending',
          progress: 0,
        })
      }
      if (dupes > 0 && additions.length === 0) {
        toast.info('Arquivo(s) já estão na fila de envio.')
      } else if (additions.length > 0 && base.length > 0) {
        toast.success(`${additions.length} arquivo(s) adicionado(s) à fila.`)
      }
      return [...base, ...additions]
    })

    if (finished) setFinished(false)
  }

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      addIncomingFiles(e.target.files)
    }
    e.target.value = ''
  }

  const handleDragEnter = (e: React.DragEvent) => {
    e.preventDefault()
    e.stopPropagation()
    dragDepthRef.current += 1
    if (e.dataTransfer?.types?.includes('Files')) {
      setDragActive(true)
    }
  }

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault()
    e.stopPropagation()
    if (e.dataTransfer) {
      e.dataTransfer.dropEffect = 'copy'
    }
    if (!dragActive && e.dataTransfer?.types?.includes('Files')) {
      setDragActive(true)
    }
  }

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault()
    e.stopPropagation()
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1)
    if (dragDepthRef.current === 0) {
      setDragActive(false)
    }
  }

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault()
    e.stopPropagation()
    dragDepthRef.current = 0
    setDragActive(false)
    if (uploading) return
    if (e.dataTransfer?.files && e.dataTransfer.files.length > 0) {
      addIncomingFiles(e.dataTransfer.files)
    }
  }

  const removeQueuedFile = (key: string) => {
    if (uploading || resolvingKeys[key]) return
    setQueue((prev) => prev.filter((item) => item.key !== key))
  }

  const handleUpload = async () => {
    const pendingItems = queue.filter((q) => q.status === 'pending' || q.status === 'error')
    if (!pendingItems.length) return

    setUploading(true)
    setFinished(false)

    let successCount = 0
    let warningCount = 0
    let conflictCount = 0
    let errorCount = 0
    let mutatedDb = false

    for (const item of pendingItems) {
      setQueue((prev) =>
        prev.map((q) =>
          q.key === item.key ? { ...q, status: 'uploading', progress: 0, errorMsg: undefined } : q
        )
      )

      try {
        const res = await documentsApi.upload(
          [item.file],
          (fraction) => {
            const pct = Math.min(99, Math.max(1, Math.round(fraction * 100)))
            setQueue((prev) =>
              prev.map((q) => (q.key === item.key ? { ...q, progress: pct } : q))
            )
          },
          'ask'
        )

        const firstResult = res.results?.[0]
        if (firstResult?.status === 'error') {
          errorCount++
          setQueue((prev) =>
            prev.map((q) =>
              q.key === item.key
                ? {
                    ...q,
                    status: 'error',
                    progress: 100,
                    result: firstResult,
                    errorMsg: firstResult.error || 'Erro ao processar PDF',
                  }
                : q
            )
          )
        } else {
          if (firstResult?.status === 'conflict') {
            conflictCount++
          } else {
            if (firstResult?.status === 'created' || firstResult?.status === 'success' || firstResult?.status === 'warning') {
              mutatedDb = true
            }
            if (
              firstResult?.alert_level === 'warning' ||
              firstResult?.status === 'duplicate' ||
              isZeroRecordsItem(firstResult) ||
              isLowRecordsItem(firstResult)
            ) {
              warningCount++
            } else {
              successCount++
            }
          }
          setQueue((prev) =>
            prev.map((q) =>
              q.key === item.key
                ? {
                    ...q,
                    status: 'done',
                    progress: 100,
                    result: firstResult,
                  }
                : q
            )
          )
        }
      } catch (err: any) {
        errorCount++
        setQueue((prev) =>
          prev.map((q) =>
            q.key === item.key
              ? {
                  ...q,
                  status: 'error',
                  progress: 0,
                  errorMsg: err?.message || 'Falha ao enviar arquivo ao servidor',
                }
              : q
          )
        )
      }
    }

    setUploading(false)
    setFinished(true)

    if (mutatedDb) {
      onSuccess?.()
    }

    if (conflictCount > 0) {
      toast.warning(`${conflictCount} arquivo(s) com conflito aguardando sua decisão.`)
    } else if (errorCount > 0 && successCount + warningCount === 0) {
      toast.error(`Falha no processamento de ${errorCount} arquivo(s).`)
    } else if (errorCount > 0 || warningCount > 0) {
      toast.warning(
        `Lote concluído com ${warningCount} alerta(s) e ${errorCount} erro(s). Revise o log abaixo.`
      )
    } else if (successCount > 0) {
      toast.success(`${successCount} arquivo(s) processado(s) com sucesso!`)
    }
  }

  const handleResolveConflict = async (
    itemKey: string,
    pendingId: string,
    decision: UploadConflictDecision
  ) => {
    setResolvingKeys((prev) => ({ ...prev, [itemKey]: true }))
    try {
      const resolved = await documentsApi.resolveConflict(pendingId, decision)
      setQueue((prev) =>
        prev.map((q) =>
          q.key === itemKey
            ? {
                ...q,
                status: resolved.status === 'error' ? 'error' : 'done',
                result: resolved,
                errorMsg: resolved.error || undefined,
              }
            : q
        )
      )

      if (decision === 'keep_old') {
        toast.info(`Upload descartado; documento antigo mantido para "${resolved.filename}".`)
      } else {
        toast.success(
          decision === 'keep_new'
            ? `"${resolved.filename}" substituiu o documento anterior (dados ATC preservados).`
            : `"${resolved.filename}" mesclado ao acervo com sucesso.`
        )
        onSuccess?.()
      }
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao resolver conflito do arquivo')
    } finally {
      setResolvingKeys((prev) => ({ ...prev, [itemKey]: false }))
    }
  }

  const summary = useMemo(() => {
    let success = 0
    let zeroRecords = 0
    let lowRecords = 0
    let duplicates = 0
    let conflicts = 0
    let errors = 0
    let discarded = 0

    for (const q of queue) {
      const r = q.result
      if (q.status === 'error' || r?.status === 'error') {
        errors++
      } else if (r?.status === 'conflict') {
        conflicts++
      } else if (r?.status === 'duplicate') {
        duplicates++
      } else if (r?.status === 'discarded') {
        discarded++
      } else if (q.status === 'done' && r) {
        if (isZeroRecordsItem(r)) zeroRecords++
        else if (isLowRecordsItem(r)) lowRecords++
        else success++
      }
    }

    const totalAlerted = zeroRecords + lowRecords + duplicates + conflicts + errors
    return {
      success,
      zeroRecords,
      lowRecords,
      duplicates,
      conflicts,
      errors,
      discarded,
      totalAlerted,
      processedCount: success + zeroRecords + lowRecords + duplicates + conflicts + errors + discarded,
    }
  }, [queue])

  const logEntries = useMemo(() => {
    const completed = queue.filter((q) => q.status === 'done' || q.status === 'error')
    return completed.filter((q) => {
      const r = q.result
      if (logFilter === 'conflicts') return r?.status === 'conflict'
      if (logFilter === 'duplicates') return r?.status === 'duplicate'
      if (logFilter === 'alerts') {
        return (
          q.status === 'error' ||
          r?.status === 'error' ||
          r?.status === 'conflict' ||
          r?.status === 'duplicate' ||
          r?.alert_level === 'warning' ||
          r?.alert_level === 'error' ||
          isZeroRecordsItem(r) ||
          isLowRecordsItem(r) ||
          getParseWarnings(r).length > 0
        )
      }
      return true
    })
  }, [queue, logFilter])

  const showLogPanel =
    summary.processedCount > 0 && (finished || summary.totalAlerted > 0)

  const handleCopyLog = async () => {
    const lines = [
      `=== Log de Ingestão ATC Vision (${new Date().toLocaleString('pt-BR')}) ===`,
      `Sucesso: ${summary.success} | Sem Registros (0): ${summary.zeroRecords} | <10 Reg.: ${summary.lowRecords} | Duplicados: ${summary.duplicates} | Conflitos: ${summary.conflicts} | Erros: ${summary.errors}`,
      '',
      ...queue
        .filter((q) => q.status === 'done' || q.status === 'error')
        .map(buildItemLogText),
    ]
    const ok = await copyToClipboard(lines.join('\n'))
    if (ok) toast.success('Log de ingestão copiado!')
    else toast.error('Não foi possível copiar o log.')
  }

  const handleClose = (nextOpen?: boolean) => {
    if (uploading) return
    if (nextOpen === true) {
      onOpenChange(true)
      return
    }
    if (summary.conflicts > 0) {
      const confirmed = window.confirm(
        `Ainda há ${summary.conflicts} conflito(s) de arquivo aguardando decisão (Manter Antigo / Substituir / Mesclar). Deseja fechar mesmo assim?`
      )
      if (!confirmed) return
    }
    setQueue([])
    setFinished(false)
    setDragActive(false)
    setLogFilter('all')
    dragDepthRef.current = 0
    onOpenChange(false)
  }

  const pendingCount = queue.filter((q) => q.status === 'pending' || q.status === 'error').length
  const doneCount = queue.filter((q) => q.status === 'done').length
  const totalBytes = queue.reduce((acc, q) => acc + q.file.size, 0)
  const hasBlockingStates = summary.conflicts > 0 || summary.errors > 0 || summary.zeroRecords > 0

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent
        data-testid="upload-modal"
        onDragEnter={handleDragEnter}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        onEscapeKeyDown={(e) => {
          if (uploading || hasBlockingStates) e.preventDefault()
        }}
        onInteractOutside={(e) => {
          if (uploading || hasBlockingStates) e.preventDefault()
        }}
        className={cn(
          'sm:max-w-3xl max-w-[96vw] max-h-[90vh] flex flex-col overflow-hidden transition-all duration-150',
          dragActive && 'ring-2 ring-primary border-primary bg-primary/5'
        )}
      >
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2 text-sm font-semibold">
            <UploadCloud className="size-4 text-primary" />
            Ingestão em Lote de Relatórios SAP PM (PDF)
          </DialogTitle>
          <DialogDescription className="text-xs">
            Arraste vários relatórios de turno ou selecione múltiplos PDFs. Cada arquivo é validado, auditado quanto a registros/duplicidades/conflitos e registrado no log de ingestão.
          </DialogDescription>
        </DialogHeader>

        <input
          ref={inputRef}
          id="pdf-upload-input"
          type="file"
          multiple
          accept=".pdf,application/pdf"
          className="hidden"
          onChange={handleFileChange}
        />

        <div className="flex-1 overflow-y-auto space-y-3 pr-1">
          {/* Dropzone Header / Trigger Box */}
          {!uploading && (
            <div
              onClick={() => inputRef.current?.click()}
              className={cn(
                'flex flex-col items-center justify-center border-2 border-dashed rounded-xl p-4 text-center cursor-pointer transition-all select-none',
                dragActive
                  ? 'border-primary bg-primary/15 scale-[1.01]'
                  : 'border-border/80 hover:border-primary/60 hover:bg-muted/40'
              )}
            >
              <FileUp
                className={cn(
                  'size-6 mb-1',
                  dragActive ? 'text-primary animate-bounce' : 'text-muted-foreground'
                )}
              />
              <p className="text-xs font-semibold text-foreground">
                {dragActive
                  ? 'Solte os arquivos PDF aqui para adicionar à fila'
                  : queue.length > 0
                    ? 'Clique ou arraste mais relatórios PDF para adicionar ao lote'
                    : 'Clique para selecionar ou arraste vários relatórios PDF para cá'}
              </p>
              <p className="text-[11px] text-muted-foreground mt-0.5">
                Suporta múltiplos arquivos .PDF simultâneos (máx. 100 MB por arquivo)
              </p>
            </div>
          )}

          {/* Summary Bar after/during batch */}
          {summary.processedCount > 0 && (
            <div
              data-testid="upload-summary-bar"
              className="flex flex-wrap items-center gap-1.5 rounded-lg border bg-muted/25 p-2 text-[10px] font-mono"
            >
              <Badge variant="success" className="text-[10px]" data-testid="summary-success">
                Sucesso: {summary.success}
              </Badge>
              <Badge
                variant={summary.zeroRecords > 0 ? 'destructive' : 'outline'}
                className="text-[10px]"
                data-testid="summary-zero-records"
              >
                Sem Registros (0): {summary.zeroRecords}
              </Badge>
              <Badge
                variant={summary.lowRecords > 0 ? 'warning' : 'outline'}
                className="text-[10px]"
                data-testid="summary-low-records"
              >
                &lt; 10 Registros: {summary.lowRecords}
              </Badge>
              <Badge
                variant={summary.duplicates > 0 ? 'secondary' : 'outline'}
                className="text-[10px]"
                data-testid="summary-duplicates"
              >
                Duplicados: {summary.duplicates}
              </Badge>
              <Badge
                variant={summary.conflicts > 0 ? 'warning' : 'outline'}
                className="text-[10px]"
                data-testid="summary-conflicts"
              >
                Conflitos: {summary.conflicts}
              </Badge>
              <Badge
                variant={summary.errors > 0 ? 'destructive' : 'outline'}
                className="text-[10px]"
                data-testid="summary-errors"
              >
                Erros: {summary.errors}
              </Badge>
            </div>
          )}

          {/* Queue & Results List */}
          {queue.length > 0 && (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-[11px] px-1">
                <span className="font-semibold text-muted-foreground">
                  Fila de Processamento:{' '}
                  <b className="text-foreground">{queue.length} arquivo(s)</b> (
                  {(totalBytes / 1024 / 1024).toFixed(2)} MB)
                </span>
                <div className="flex items-center gap-2">
                  {uploading ? (
                    <span className="text-primary font-mono font-bold">
                      {doneCount}/{queue.length} concluído(s)
                    </span>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() => inputRef.current?.click()}
                        className="inline-flex items-center gap-1 text-primary hover:underline font-semibold cursor-pointer"
                      >
                        <FilePlus2 className="size-3" /> Adicionar mais
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          if (
                            summary.conflicts > 0 &&
                            !window.confirm('Limpar a fila descartará visualmente os conflitos listados. Continuar?')
                          ) {
                            return
                          }
                          setQueue([])
                          setFinished(false)
                        }}
                        className="inline-flex items-center gap-1 text-muted-foreground hover:text-red-500 font-medium cursor-pointer"
                      >
                        <Trash2 className="size-3" /> Limpar fila
                      </button>
                    </>
                  )}
                </div>
              </div>

              <div className="max-h-72 overflow-y-auto space-y-2 rounded-xl border border-border/70 p-2 bg-muted/10">
                {queue.map((item) => {
                  const r = item.result
                  const zeroRecs = isZeroRecordsItem(r)
                  const lowRecs = isLowRecordsItem(r)
                  const isConflict = r?.status === 'conflict'
                  const isDuplicate = r?.status === 'duplicate'
                  const isDiscarded = r?.status === 'discarded'
                  const parseWarnings = getParseWarnings(r)
                  const extracted = getExtractedCount(r)
                  const resolving = Boolean(resolvingKeys[item.key])

                  return (
                    <div
                      key={item.key}
                      data-testid="upload-queue-item"
                      className={cn(
                        'rounded-lg border p-2.5 text-xs space-y-1.5 transition-colors bg-card',
                        item.status === 'uploading' && 'border-primary/60 bg-primary/5',
                        isConflict && 'border-amber-500/60 bg-amber-500/5',
                        item.status === 'done' &&
                          !isConflict &&
                          zeroRecs &&
                          'border-orange-500/50 bg-orange-500/5',
                        item.status === 'done' &&
                          !isConflict &&
                          !zeroRecs &&
                          lowRecs &&
                          'border-amber-500/40 bg-amber-500/5',
                        item.status === 'done' &&
                          !isConflict &&
                          !zeroRecs &&
                          !lowRecs &&
                          (r?.status === 'created' || r?.status === 'success') &&
                          'border-emerald-500/40',
                        item.status === 'error' && 'border-red-500/50 bg-red-500/5'
                      )}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0 flex-1">
                          {item.status === 'uploading' ? (
                            <Loader2 className="size-3.5 animate-spin text-primary shrink-0" />
                          ) : item.status === 'error' ? (
                            <AlertCircle className="size-3.5 text-red-500 shrink-0" />
                          ) : isConflict ? (
                            <FileDiff className="size-3.5 text-amber-500 shrink-0" />
                          ) : zeroRecs || lowRecs ? (
                            <AlertTriangle className="size-3.5 text-amber-500 shrink-0" />
                          ) : (
                            <CheckCircle2 className="size-3.5 text-emerald-500 shrink-0" />
                          )}
                          <span className="font-medium truncate text-foreground">{item.file.name}</span>
                          <span className="text-[10px] text-muted-foreground font-mono shrink-0">
                            {formatBytes(item.file.size)}
                          </span>
                        </div>

                        <div className="flex items-center gap-1.5 shrink-0 flex-wrap justify-end">
                          {item.status === 'pending' && (
                            <Badge variant="outline" className="text-[10px]">
                              Na fila
                            </Badge>
                          )}
                          {item.status === 'uploading' && (
                            <Badge variant="info" className="text-[10px] font-mono">
                              {item.progress < 99 ? `Enviando ${item.progress}%` : 'Extraindo PDF...'}
                            </Badge>
                          )}
                          {isConflict && (
                            <Badge variant="warning" className="text-[10px]">
                              Conflito (Antigo vs Novo)
                            </Badge>
                          )}
                          {isDuplicate && (
                            <Badge variant="secondary" className="text-[10px]">
                              Duplicado SHA-256
                            </Badge>
                          )}
                          {isDiscarded && (
                            <Badge variant="secondary" className="text-[10px]">
                              Descartado
                            </Badge>
                          )}
                          {item.status === 'done' &&
                            !isConflict &&
                            !isDuplicate &&
                            !isDiscarded &&
                            zeroRecs && (
                              <Badge
                                variant="outline"
                                className="text-[10px] border-orange-500/50 bg-orange-500/15 text-orange-700 dark:text-orange-300"
                              >
                                0 registros SAP PM detectados
                              </Badge>
                            )}
                          {item.status === 'done' &&
                            !isConflict &&
                            !isDuplicate &&
                            !isDiscarded &&
                            !zeroRecs &&
                            lowRecs && (
                              <Badge variant="warning" className="text-[10px]">
                                Apenas {extracted} registro(s) (&lt; 10)
                              </Badge>
                            )}
                          {item.status === 'done' &&
                            !isConflict &&
                            !isDuplicate &&
                            !isDiscarded &&
                            !zeroRecs &&
                            !lowRecs && (
                              <Badge variant="success" className="text-[10px]">
                                Criado / Processado
                              </Badge>
                            )}
                          {item.status === 'error' && (
                            <Badge variant="destructive" className="text-[10px]">
                              Erro
                            </Badge>
                          )}

                          {!uploading && !resolving && (
                            <button
                              type="button"
                              onClick={() => removeQueuedFile(item.key)}
                              className="p-0.5 rounded text-muted-foreground hover:text-red-500 hover:bg-muted cursor-pointer"
                              title="Remover arquivo da fila"
                            >
                              <X className="size-3.5" />
                            </button>
                          )}
                        </div>
                      </div>

                      {/* Progress bar while uploading */}
                      {item.status === 'uploading' && (
                        <div className="h-1 w-full bg-muted rounded-full overflow-hidden">
                          <div
                            className="h-full bg-primary transition-all duration-200"
                            style={{ width: `${item.progress}%` }}
                          />
                        </div>
                      )}

                      {/* Detailed Extraction Result */}
                      {item.status === 'done' && r && !isConflict && (
                        <div className="text-[11px] text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1 pl-5">
                          {extracted !== undefined && (
                            <span>
                              Extraídos: <b className="text-foreground">{extracted}</b>
                            </span>
                          )}
                          <span>
                            Novas: <b className="text-foreground">{r.occurrences_created}</b>
                          </span>
                          <span>
                            Atualizadas: <b className="text-foreground">{r.occurrences_updated}</b>
                          </span>
                          {hasOcrApplied(r) && (
                            <Badge variant="info" className="text-[9px] h-4">
                              OCR
                            </Badge>
                          )}
                        </div>
                      )}

                      {/* Exact Duplicate Metadata */}
                      {isDuplicate && r?.duplicate_of && (
                        <div className="text-[11px] text-muted-foreground bg-muted/40 border rounded px-2 py-1 ml-5 flex flex-wrap items-center gap-x-2">
                          <Info className="size-3 text-primary shrink-0" />
                          <span>
                            Idêntico a <strong className="font-mono text-foreground">{r.duplicate_of.filename}</strong>
                          </span>
                          {r.duplicate_of.uploaded_at && (
                            <span>• Enviado em {fmtSystemDateTime(r.duplicate_of.uploaded_at)}</span>
                          )}
                          {(r.duplicate_of.report_period_start || r.duplicate_of.report_period_end) && (
                            <span className="font-mono">
                              • {fmtNaiveDate(r.duplicate_of.report_period_start)} →{' '}
                              {fmtNaiveDate(r.duplicate_of.report_period_end)}
                            </span>
                          )}
                        </div>
                      )}

                      {/* Item Alerts */}
                      {r?.alerts && r.alerts.length > 0 && !isConflict && (
                        <div className="space-y-0.5 ml-5">
                          {r.alerts.map((al, ai) => (
                            <p
                              key={ai}
                              className={cn(
                                'text-[11px] px-2 py-0.5 rounded border',
                                r.alert_level === 'error'
                                  ? 'bg-red-500/10 border-red-500/30 text-red-700 dark:text-red-300'
                                  : r.alert_level === 'warning'
                                    ? 'bg-amber-500/10 border-amber-500/30 text-amber-800 dark:text-amber-300'
                                    : 'bg-muted/40 border-border/50 text-muted-foreground'
                              )}
                            >
                              {al}
                            </p>
                          ))}
                        </div>
                      )}

                      {item.status === 'error' && item.errorMsg && (
                        <p className="text-[11px] text-red-500 pl-5">{item.errorMsg}</p>
                      )}

                      {parseWarnings.length > 0 && (
                        <div className="text-[10px] text-amber-700 dark:text-amber-300 bg-amber-500/10 border border-amber-500/30 p-1.5 rounded ml-5 space-y-0.5">
                          {parseWarnings.map((w, wi) => (
                            <p key={wi}>⚠️ {w}</p>
                          ))}
                        </div>
                      )}

                      {/* Interactive Conflict Resolution Panel */}
                      {isConflict && r?.conflict && (
                        <div className="pl-2 sm:pl-5">
                          <UploadConflictCard
                            conflict={r.conflict}
                            resolving={resolving}
                            onResolve={(decision) =>
                              handleResolveConflict(item.key, r.conflict!.pending_id, decision)
                            }
                          />
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          {/* Dedicated Ingestion Error & Alert Log Panel */}
          {showLogPanel && (
            <div
              data-testid="upload-alerts-log"
              className="rounded-xl border border-border bg-card p-3 space-y-2 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 font-semibold text-foreground">
                  <ClipboardList className="size-4 text-primary" />
                  <span>Log de Erros e Alertas da Ingestão</span>
                </div>

                <div className="flex flex-wrap items-center gap-1">
                  {(
                    [
                      { id: 'all', label: 'Todos' },
                      { id: 'alerts', label: 'Alertas/Erros' },
                      { id: 'conflicts', label: 'Conflitos' },
                      { id: 'duplicates', label: 'Duplicados' },
                    ] as const
                  ).map((tab) => (
                    <Button
                      key={tab.id}
                      type="button"
                      size="xs"
                      variant={logFilter === tab.id ? 'default' : 'ghost'}
                      onClick={() => setLogFilter(tab.id)}
                      className="h-6 px-2 text-[10px]"
                    >
                      {tab.label}
                    </Button>
                  ))}

                  <Button
                    type="button"
                    size="xs"
                    variant="outline"
                    onClick={handleCopyLog}
                    data-testid="upload-copy-log-btn"
                    className="h-6 px-2 text-[10px] gap-1 ml-1"
                  >
                    <Copy className="size-3" />
                    Copiar Log
                  </Button>
                </div>
              </div>

              <div className="max-h-36 overflow-y-auto rounded-md border bg-muted/20 p-2 font-mono text-[10px] space-y-1.5">
                {logEntries.length === 0 ? (
                  <p className="text-muted-foreground text-center py-2">
                    Nenhum registro encontrado para este filtro no log.
                  </p>
                ) : (
                  logEntries.map((entry) => (
                    <pre
                      key={`log-${entry.key}`}
                      className={cn(
                        'whitespace-pre-wrap break-words rounded px-1.5 py-1 border-l-2',
                        entry.status === 'error' || entry.result?.status === 'error'
                          ? 'border-red-500 bg-red-500/8 text-red-700 dark:text-red-300'
                          : entry.result?.status === 'conflict' || isZeroRecordsItem(entry.result)
                            ? 'border-orange-500 bg-orange-500/8 text-orange-800 dark:text-orange-200'
                            : isLowRecordsItem(entry.result) || entry.result?.status === 'duplicate'
                              ? 'border-amber-500 bg-amber-500/8 text-amber-800 dark:text-amber-200'
                              : 'border-emerald-500 bg-emerald-500/5 text-foreground'
                      )}
                    >
                      {buildItemLogText(entry)}
                    </pre>
                  ))
                )}
              </div>
            </div>
          )}
        </div>

        <DialogFooter className="flex justify-between items-center sm:justify-between shrink-0 pt-2 border-t">
          <Button variant="ghost" size="sm" onClick={() => handleClose(false)} disabled={uploading}>
            {finished && pendingCount === 0 && summary.conflicts === 0 ? 'Fechar' : 'Cancelar'}
          </Button>
          {pendingCount > 0 && (
            <Button size="sm" onClick={handleUpload} disabled={uploading}>
              {uploading ? (
                <>
                  <Loader2 className="size-3.5 animate-spin mr-1.5" />
                  Processando lote...
                </>
              ) : (
                `Iniciar Processamento (${pendingCount})`
              )}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
