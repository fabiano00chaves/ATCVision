import React from 'react'
import type { ReportLayoutMode, ReportLayoutOptions, ReportOrientation } from '@/api/types'
import { Button } from '@/components/ui/button'
import { LayoutGrid, List, RectangleHorizontal, RectangleVertical, Sparkles } from 'lucide-react'

export interface ResolvedReportLayoutPrefs {
  orientation: ReportOrientation
  page_break_per_group: boolean
  layout_mode: ReportLayoutMode
  show_kpis: boolean
  hide_empty_fields: boolean
}

export const DEFAULT_LAYOUT_PREFS: ResolvedReportLayoutPrefs = {
  orientation: 'landscape',
  page_break_per_group: false,
  layout_mode: 'auto',
  show_kpis: true,
  hide_empty_fields: false,
}

export function formatLayoutMetaBadges(
  prefs: ResolvedReportLayoutPrefs,
  hasGrouping: boolean
): string[] {
  const badges: string[] = [prefs.orientation === 'portrait' ? 'Retrato A4' : 'Paisagem A4']
  if (prefs.page_break_per_group && hasGrouping) {
    badges.push('1 Área/página')
  }
  if (prefs.layout_mode === 'cards') badges.push('Layout: Fichas')
  else if (prefs.layout_mode === 'table') badges.push('Layout: Tabela')
  return badges
}

interface ReportLayoutControlsProps {
  value: ResolvedReportLayoutPrefs
  onChange: (next: ResolvedReportLayoutPrefs) => void
  hasGrouping?: boolean
  compact?: boolean
}

/**
 * Shared visual/print layout controls (orientation, layout mode, page-break per group, KPIs, hide empty)
 * reused across QuickReportModal and Reports builder.
 */
export function ReportLayoutControls({
  value,
  onChange,
  hasGrouping = true,
  compact = false,
}: ReportLayoutControlsProps) {
  const patch = (partial: Partial<ReportLayoutOptions>) => onChange({ ...value, ...partial })

  return (
    <div className={compact ? 'space-y-2.5 p-2.5 rounded-lg border bg-muted/20 text-xs' : 'space-y-2.5 pt-2 border-t text-xs'}>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        {/* Orientation Segmented Toggle */}
        <div className="space-y-1">
          <span className="text-[11px] font-semibold text-foreground block">Orientação (PDF / HTML)</span>
          <div className="grid grid-cols-2 gap-1 bg-muted/60 p-0.5 rounded-md border border-border/50">
            <Button
              type="button"
              size="xs"
              variant={value.orientation === 'landscape' ? 'default' : 'ghost'}
              onClick={() => patch({ orientation: 'landscape' })}
              className="h-6 text-[11px] gap-1"
            >
              <RectangleHorizontal className="size-3" /> Paisagem
            </Button>
            <Button
              type="button"
              size="xs"
              variant={value.orientation === 'portrait' ? 'default' : 'ghost'}
              onClick={() => patch({ orientation: 'portrait' })}
              className="h-6 text-[11px] gap-1"
            >
              <RectangleVertical className="size-3" /> Retrato
            </Button>
          </div>
        </div>

        {/* Layout Mode Selector */}
        <div className="space-y-1">
          <span className="text-[11px] font-semibold text-foreground block">Layout</span>
          <div className="grid grid-cols-3 gap-0.5 bg-muted/60 p-0.5 rounded-md border border-border/50">
            <Button
              type="button"
              size="xs"
              variant={value.layout_mode === 'auto' ? 'default' : 'ghost'}
              onClick={() => patch({ layout_mode: 'auto' })}
              className="h-6 px-1.5 text-[10px] gap-1"
              title="Tabela para <=5 campos simples, Fichas para relatos completos"
            >
              <Sparkles className="size-2.5 shrink-0" /> Auto
            </Button>
            <Button
              type="button"
              size="xs"
              variant={value.layout_mode === 'cards' ? 'default' : 'ghost'}
              onClick={() => patch({ layout_mode: 'cards' })}
              className="h-6 px-1.5 text-[10px] gap-1"
            >
              <LayoutGrid className="size-2.5 shrink-0" /> Fichas
            </Button>
            <Button
              type="button"
              size="xs"
              variant={value.layout_mode === 'table' ? 'default' : 'ghost'}
              onClick={() => patch({ layout_mode: 'table' })}
              className="h-6 px-1.5 text-[10px] gap-1"
            >
              <List className="size-2.5 shrink-0" /> Tabela
            </Button>
          </div>
        </div>
      </div>

      {/* Checkboxes */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11px]">
        <label
          className={`flex items-center gap-1.5 cursor-pointer ${!hasGrouping ? 'opacity-50' : ''}`}
          title={
            hasGrouping
              ? 'Inicia cada Área Operacional / Grupo em uma nova página ao imprimir'
              : 'Selecione um agrupamento para usar quebra de página por grupo'
          }
        >
          <input
            type="checkbox"
            checked={value.page_break_per_group}
            onChange={(e) => patch({ page_break_per_group: e.target.checked })}
            className="size-3.5"
          />
          <span>1 Área / Grupo por página</span>
        </label>

        <label className="flex items-center gap-1.5 cursor-pointer">
          <input
            type="checkbox"
            checked={value.show_kpis}
            onChange={(e) => patch({ show_kpis: e.target.checked })}
            className="size-3.5"
          />
          <span>Exibir KPIs</span>
        </label>

        <label className="flex items-center gap-1.5 cursor-pointer">
          <input
            type="checkbox"
            checked={value.hide_empty_fields}
            onChange={(e) => patch({ hide_empty_fields: e.target.checked })}
            className="size-3.5"
          />
          <span>Ocultar campos vazios</span>
        </label>
      </div>
    </div>
  )
}
