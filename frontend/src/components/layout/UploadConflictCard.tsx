import React, { useState } from 'react'
import type { DocumentConflict, UploadConflictDecision } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import {
  ArrowRight,
  ChevronDown,
  FileDiff,
  GitMerge,
  History,
  Loader2,
  Replace,
  ShieldCheck,
} from 'lucide-react'
import { cn, formatBytes } from '@/lib/utils'
import { fmtNaiveDate, fmtSystemDateTime } from '@/lib/datetime'

export interface UploadConflictCardProps {
  conflict: DocumentConflict
  resolving: boolean
  onResolve: (decision: UploadConflictDecision) => void
}

export function UploadConflictCard({
  conflict,
  resolving,
  onResolve,
}: UploadConflictCardProps) {
  const [detailsOpen, setDetailsOpen] = useState(true)
  const { reasons, existing_documents, new_summary, diff_summary } = conflict

  return (
    <div
      data-testid="conflict-panel"
      className="mt-2 rounded-lg border border-amber-500/50 bg-amber-500/8 p-3 space-y-2.5 text-xs"
    >
      {/* Conflict Title & Reasons */}
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-1 min-w-0">
          <div className="flex items-center gap-1.5 font-bold text-amber-800 dark:text-amber-300">
            <FileDiff className="size-4 shrink-0" />
            <span>Conflito de Arquivo / Dados Divergentes (Antigo vs Novo)</span>
          </div>
          {reasons.length > 0 && (
            <ul className="space-y-0.5 text-[11px] text-amber-900/90 dark:text-amber-200/90 list-disc list-inside">
              {reasons.map((reason, idx) => (
                <li key={idx}>{reason}</li>
              ))}
            </ul>
          )}
        </div>
        <Badge variant="warning" className="text-[10px] shrink-0">
          Ação Necessária
        </Badge>
      </div>

      {/* Old vs New Side-by-Side Comparison */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px]">
        <div className="rounded-md border bg-background/80 p-2 space-y-1">
          <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground flex items-center gap-1">
            <History className="size-3" /> Arquivo Antigo no Banco ({existing_documents.length})
          </span>
          {existing_documents.map((oldDoc) => (
            <div key={oldDoc.document_id} className="space-y-0.5 border-t border-border/40 pt-1 first:border-t-0 first:pt-0">
              <p className="font-mono font-semibold text-foreground truncate" title={oldDoc.filename}>
                {oldDoc.filename}
              </p>
              <div className="flex flex-wrap gap-x-2 gap-y-0.5 text-[10px] text-muted-foreground font-mono">
                <span>{oldDoc.occurrences_count} reg.</span>
                <span>•</span>
                <span>{formatBytes(oldDoc.file_size_bytes)}</span>
                {oldDoc.uploaded_at && (
                  <>
                    <span>•</span>
                    <span>Envio: {fmtSystemDateTime(oldDoc.uploaded_at)}</span>
                  </>
                )}
              </div>
              {(oldDoc.report_period_start || oldDoc.report_period_end) && (
                <p className="text-[10px] text-muted-foreground font-mono">
                  Período: {fmtNaiveDate(oldDoc.report_period_start)} → {fmtNaiveDate(oldDoc.report_period_end)}
                </p>
              )}
            </div>
          ))}
        </div>

        <div className="rounded-md border border-primary/30 bg-primary/5 p-2 space-y-1">
          <span className="text-[10px] font-bold uppercase tracking-wider text-primary flex items-center gap-1">
            Novo Upload Pendente
          </span>
          <p className="font-mono font-semibold text-foreground truncate" title={new_summary.filename}>
            {new_summary.filename}
          </p>
          <div className="flex flex-wrap gap-x-2 gap-y-0.5 text-[10px] text-muted-foreground font-mono">
            <span>
              <strong className="text-foreground">{new_summary.occurrences_extracted}</strong> reg. extraídos
            </span>
            <span>•</span>
            <span>{formatBytes(new_summary.file_size_bytes)}</span>
            {new_summary.ocr_applied && (
              <Badge variant="info" className="text-[9px] h-4 px-1">
                OCR
              </Badge>
            )}
          </div>
          {(new_summary.report_period_start || new_summary.report_period_end) && (
            <p className="text-[10px] text-muted-foreground font-mono">
              Período: {fmtNaiveDate(new_summary.report_period_start)} → {fmtNaiveDate(new_summary.report_period_end)}
            </p>
          )}
        </div>
      </div>

      {/* Diff Summary Counters */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-background/70 px-2.5 py-1.5">
        <div className="flex flex-wrap items-center gap-1.5 text-[10px] font-mono">
          <Badge variant="success" className="text-[10px]">
            +{diff_summary.added_count} novos
          </Badge>
          <Badge variant="warning" className="text-[10px]">
            ~{diff_summary.changed_count} alterados
          </Badge>
          <Badge variant="secondary" className="text-[10px]">
            {diff_summary.only_in_old_count} apenas no antigo
          </Badge>
          <span className="text-muted-foreground">
            ({diff_summary.unchanged_count} inalterado(s))
          </span>
        </div>

        {(diff_summary.changed_items.length > 0 ||
          diff_summary.added_samples.length > 0 ||
          diff_summary.only_in_old_samples.length > 0) && (
          <button
            type="button"
            onClick={() => setDetailsOpen((v) => !v)}
            className="inline-flex items-center gap-1 text-[10px] font-semibold text-primary hover:underline cursor-pointer"
          >
            <span>{detailsOpen ? 'Ocultar diferenças' : 'Ver diferenças'}</span>
            <ChevronDown className={cn('size-3 transition-transform', detailsOpen && 'rotate-180')} />
          </button>
        )}
      </div>

      {/* Changed Fields List */}
      {detailsOpen &&
        (diff_summary.changed_items.length > 0 ||
          diff_summary.added_samples.length > 0 ||
          diff_summary.only_in_old_samples.length > 0) && (
          <div className="max-h-40 overflow-y-auto rounded-md border bg-background/90 p-2 space-y-1.5 text-[11px]">
            {diff_summary.changed_items.map((item) => (
              <div key={item.unique_sap_key} className="border-b border-border/40 pb-1.5 last:border-b-0 last:pb-0">
                <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
                  <strong className="text-foreground">{item.unique_sap_key}</strong>
                  {item.numero_nota && (
                    <span className="text-muted-foreground">Nota {item.numero_nota}</span>
                  )}
                  {item.numero_ordem && (
                    <span className="text-muted-foreground">Ordem {item.numero_ordem}</span>
                  )}
                  {item.titulo && (
                    <span className="font-sans text-foreground/85 truncate max-w-[260px]">
                      — {item.titulo}
                    </span>
                  )}
                </div>
                <div className="mt-1 space-y-0.5 pl-2">
                  {item.changed_fields.map((chg) => (
                    <div key={chg.field} className="flex flex-wrap items-center gap-1 text-[10px]">
                      <span className="font-semibold text-muted-foreground">{chg.label}:</span>
                      <span className="px-1 rounded bg-rose-500/10 text-rose-700 dark:text-rose-300 line-through break-all">
                        {chg.old_value ?? '—'}
                      </span>
                      <ArrowRight className="size-2.5 text-muted-foreground shrink-0" />
                      <span className="px-1 rounded bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-medium break-all">
                        {chg.new_value ?? '—'}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            ))}

            {diff_summary.added_samples.length > 0 && (
              <p className="text-[10px] font-mono text-emerald-700 dark:text-emerald-300">
                + Novos ({diff_summary.added_count}): {diff_summary.added_samples.join(', ')}
              </p>
            )}
            {diff_summary.only_in_old_samples.length > 0 && (
              <p className="text-[10px] font-mono text-muted-foreground">
                Apenas no antigo ({diff_summary.only_in_old_count}): {diff_summary.only_in_old_samples.join(', ')}
              </p>
            )}
          </div>
        )}

      {/* ATC Preservation Info + 3 Decision Buttons */}
      <div className="space-y-2 pt-0.5">
        <p className="text-[10px] text-emerald-700 dark:text-emerald-300 flex items-center gap-1 font-medium">
          <ShieldCheck className="size-3.5 shrink-0" />
          Ao substituir ou mesclar, flags, prioridades e comentários ATC são preservados.
        </p>

        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            type="button"
            size="xs"
            variant="outline"
            disabled={resolving}
            onClick={() => onResolve('keep_old')}
            data-testid="conflict-keep-old"
            className="h-7 gap-1 text-[11px]"
          >
            {resolving ? <Loader2 className="size-3 animate-spin" /> : <History className="size-3" />}
            Manter Antigo
          </Button>

          <Button
            type="button"
            size="xs"
            variant="default"
            disabled={resolving}
            onClick={() => onResolve('keep_new')}
            data-testid="conflict-keep-new"
            className="h-7 gap-1 text-[11px] bg-amber-600 hover:bg-amber-700 text-white"
          >
            {resolving ? <Loader2 className="size-3 animate-spin" /> : <Replace className="size-3" />}
            Substituir pelo Novo
          </Button>

          <Button
            type="button"
            size="xs"
            variant="secondary"
            disabled={resolving}
            onClick={() => onResolve('merge')}
            data-testid="conflict-merge"
            className="h-7 gap-1 text-[11px]"
          >
            {resolving ? <Loader2 className="size-3 animate-spin" /> : <GitMerge className="size-3" />}
            Manter Ambos (Mesclar)
          </Button>
        </div>
      </div>
    </div>
  )
}
