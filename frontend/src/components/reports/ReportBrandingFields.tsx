import React, { useState } from 'react'
import { Input } from '@/components/ui/input'
import { Building2, ChevronDown, Image as ImageIcon } from 'lucide-react'
import { cn } from '@/lib/utils'

export interface ReportBrandingValues {
  system_name: string
  company_name: string
  department: string
  author_name: string
  include_logo: boolean
}

export const DEFAULT_REPORT_BRANDING: ReportBrandingValues = {
  system_name: 'ATC Vision',
  company_name: 'Confiabilidade & Auditoria SAP PM',
  department: '',
  author_name: '',
  include_logo: true,
}

export interface ReportBrandingFieldsProps {
  value: ReportBrandingValues
  onChange: (next: ReportBrandingValues) => void
  logoDataUrl?: string | null
  headerTitle?: string
  onHeaderTitleChange?: (v: string) => void
  headerTitlePlaceholder?: string
  subtitle?: string
  onSubtitleChange?: (v: string) => void
  subtitlePlaceholder?: string
  compact?: boolean
  defaultOpen?: boolean
}

export function ReportBrandingFields({
  value,
  onChange,
  logoDataUrl,
  headerTitle,
  onHeaderTitleChange,
  headerTitlePlaceholder,
  subtitle,
  onSubtitleChange,
  subtitlePlaceholder,
  compact = false,
  defaultOpen = false,
}: ReportBrandingFieldsProps) {
  const [open, setOpen] = useState(defaultOpen)

  const update = (patch: Partial<ReportBrandingValues>) => onChange({ ...value, ...patch })

  return (
    <div className={cn('rounded-lg border bg-muted/15 text-xs', compact ? 'p-2.5' : 'p-3')}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between gap-2 text-left cursor-pointer"
      >
        <div className="flex items-center gap-1.5 min-w-0">
          <Building2 className="size-3.5 text-primary shrink-0" />
          <span className="font-semibold text-foreground truncate">
            Identidade &amp; Cabeçalho Executivo
          </span>
          {logoDataUrl && value.include_logo && (
            <span className="text-[10px] px-1.5 py-0.2 rounded bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30 font-medium shrink-0">
              Logo ativo
            </span>
          )}
        </div>
        <ChevronDown
          className={cn(
            'size-3.5 text-muted-foreground transition-transform shrink-0',
            open && 'rotate-180'
          )}
        />
      </button>

      {open && (
        <div className="mt-2.5 pt-2.5 border-t border-border/50 space-y-2.5">
          {onHeaderTitleChange && (
            <div>
              <label className="text-[11px] font-medium text-foreground block mb-1">
                Título do Relatório
              </label>
              <Input
                value={headerTitle ?? ''}
                onChange={(e) => onHeaderTitleChange(e.target.value)}
                placeholder={headerTitlePlaceholder || 'Título automático'}
                className="h-7 text-xs bg-background"
              />
            </div>
          )}

          {onSubtitleChange && (
            <div>
              <label className="text-[11px] font-medium text-foreground block mb-1">
                Subtítulo
              </label>
              <Input
                value={subtitle ?? ''}
                onChange={(e) => onSubtitleChange(e.target.value)}
                placeholder={subtitlePlaceholder || 'Subtítulo automático'}
                className="h-7 text-xs bg-background"
              />
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <div>
              <label className="text-[11px] font-medium text-foreground block mb-1">
                Nome do Sistema
              </label>
              <Input
                value={value.system_name}
                onChange={(e) => update({ system_name: e.target.value })}
                placeholder="ATC Vision"
                className="h-7 text-xs bg-background"
              />
            </div>
            <div>
              <label className="text-[11px] font-medium text-foreground block mb-1">
                Empresa / Planta
              </label>
              <Input
                value={value.company_name}
                onChange={(e) => update({ company_name: e.target.value })}
                placeholder="Ex: Aciaria & Refino"
                className="h-7 text-xs bg-background"
              />
            </div>
            <div>
              <label className="text-[11px] font-medium text-foreground block mb-1">
                Departamento / Área
              </label>
              <Input
                value={value.department}
                onChange={(e) => update({ department: e.target.value })}
                placeholder="Ex: Manutenção Elétrica"
                className="h-7 text-xs bg-background"
              />
            </div>
            <div>
              <label className="text-[11px] font-medium text-foreground block mb-1">
                Emitente / Autor
              </label>
              <Input
                value={value.author_name}
                onChange={(e) => update({ author_name: e.target.value })}
                placeholder="Responsável pela emissão"
                className="h-7 text-xs bg-background"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <label className="flex items-center gap-2 cursor-pointer text-[11px] font-medium text-foreground">
              <input
                type="checkbox"
                checked={value.include_logo}
                onChange={(e) => update({ include_logo: e.target.checked })}
                className="size-3.5"
              />
              <span>Exibir Logo no cabeçalho (PDF / HTML / Excel)</span>
            </label>

            {logoDataUrl ? (
              <div className="flex items-center gap-1.5 px-2 py-0.5 rounded border bg-background">
                <img
                  src={logoDataUrl}
                  alt="Logo configurado"
                  className="h-5 max-w-[72px] object-contain"
                />
              </div>
            ) : (
              <span className="inline-flex items-center gap-1 text-[10px] text-muted-foreground">
                <ImageIcon className="size-3" />
                Configure o logo em Configurações
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
