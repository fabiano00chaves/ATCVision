import React, { useRef } from 'react'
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
import { Eye, FileSpreadsheet, FileText, Globe, Loader2, Printer } from 'lucide-react'
import { downloadBlob } from '@/lib/utils'

interface ReportPreviewDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  htmlContent: string
  metaBadges?: string[]
  loading?: boolean
  exporting?: boolean
  filenameBase?: string
  onDownloadPdf?: () => void
  onDownloadXlsx?: () => void
  onDownloadHtml?: () => void
}

/**
 * Shared HTML preview modal for Reports and DailyReport so users can inspect
 * layout, Nota/Ordem, Notification descriptions, Confirmations, and KPIs before downloading.
 */
export function ReportPreviewDialog({
  open,
  onOpenChange,
  title,
  htmlContent,
  metaBadges,
  loading = false,
  exporting = false,
  filenameBase = 'relatorio_atc_vision',
  onDownloadPdf,
  onDownloadXlsx,
  onDownloadHtml,
}: ReportPreviewDialogProps) {
  const iframeRef = useRef<HTMLIFrameElement>(null)

  const handlePrint = () => {
    const win = iframeRef.current?.contentWindow
    if (win) {
      win.focus()
      win.print()
    }
  }

  const handleHtmlSave = () => {
    if (onDownloadHtml) {
      onDownloadHtml()
      return
    }
    if (!htmlContent) return
    const blob = new Blob([htmlContent], { type: 'text/html;charset=utf-8' })
    downloadBlob(blob, `${filenameBase}.html`)
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-6xl max-w-[95vw] h-[90dvh] sm:h-[88vh] flex flex-col p-0 gap-0 overflow-hidden">
        <DialogHeader className="px-4 py-3 border-b bg-card shrink-0 pr-10">
          <div className="flex flex-wrap items-center gap-2">
            <DialogTitle className="text-sm font-semibold flex items-center gap-2 truncate">
              <Eye className="size-4 text-primary shrink-0" />
              <span className="truncate">{title || 'Pré-visualização do Relatório'}</span>
            </DialogTitle>
            {metaBadges && metaBadges.length > 0 && (
              <div className="flex flex-wrap items-center gap-1">
                {metaBadges.map((b) => (
                  <Badge key={b} variant="outline" className="text-[10px] font-mono py-0 h-5">
                    {b}
                  </Badge>
                ))}
              </div>
            )}
          </div>
          <DialogDescription className="text-[11px]">
            Visualização fiel da estrutura, agrupamentos, Nota/Ordem, descrição da notificação e confirmações.
          </DialogDescription>
        </DialogHeader>

        <div className="flex-1 min-h-0 bg-muted/40 p-2 sm:p-3">
          {loading ? (
            <div className="h-full w-full flex flex-col items-center justify-center gap-2 text-xs text-muted-foreground">
              <Loader2 className="size-6 animate-spin text-primary" />
              <span>Montando pré-visualização do relatório...</span>
            </div>
          ) : htmlContent ? (
            <iframe
              ref={iframeRef}
              title={title || 'Pré-visualização do Relatório'}
              srcDoc={htmlContent}
              sandbox="allow-same-origin allow-modals"
              className="w-full h-full rounded-md border bg-white shadow-xs"
            />
          ) : (
            <div className="h-full w-full flex items-center justify-center text-xs text-muted-foreground">
              Nenhum conteúdo disponível para pré-visualização.
            </div>
          )}
        </div>

        <DialogFooter className="px-3 sm:px-4 py-2.5 border-t bg-card shrink-0 flex flex-row flex-wrap items-center justify-between gap-2 sm:justify-between">
          <Button variant="ghost" size="sm" onClick={() => onOpenChange(false)}>
            Fechar
          </Button>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={handlePrint}
              disabled={loading || !htmlContent}
            >
              <Printer className="size-3.5 mr-1.5" />
              Imprimir / Salvar PDF
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={handleHtmlSave}
              disabled={loading || exporting || !htmlContent}
            >
              <Globe className="size-3.5 mr-1.5" />
              Baixar HTML
            </Button>
            {onDownloadXlsx && (
              <Button
                variant="outline"
                size="sm"
                onClick={onDownloadXlsx}
                disabled={loading || exporting}
                className="text-emerald-700 dark:text-emerald-400 border-emerald-600/30 hover:bg-emerald-600/10"
              >
                <FileSpreadsheet className="size-3.5 mr-1.5" />
                Excel (.xlsx)
              </Button>
            )}
            {onDownloadPdf && (
              <Button
                size="sm"
                onClick={onDownloadPdf}
                disabled={loading || exporting}
                className="bg-red-700 hover:bg-red-800 text-white"
              >
                {exporting ? <Loader2 className="size-3.5 animate-spin mr-1.5" /> : <FileText className="size-3.5 mr-1.5" />}
                Baixar PDF
              </Button>
            )}
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
