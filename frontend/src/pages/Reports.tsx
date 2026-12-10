import React, { useEffect, useState } from 'react'
import { occurrencesApi, reportsApi, settingsApi } from '@/api'
import { filtersToReportJson } from '@/api/filters'
import { useAuth } from '@/context/AuthContext'
import type {
  ExportFormat,
  GenerateRequest,
  GroupingField,
  OccurrenceFilters,
  ReportField,
  ReportScope,
  ReportTemplate,
  SortKey,
} from '@/api/types'
import { FilterSidebar } from '@/components/filters/FilterSidebar'
import { QuickbarPresets } from '@/components/filters/QuickbarPresets'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Check,
  Copy,
  Database,
  Download,
  Eye,
  FileCode2,
  FileSpreadsheet,
  FileText,
  Globe,
  Loader2,
  MessageSquare,
  Plus,
  Save,
  Send,
  Share2,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { toast } from 'sonner'
import { cn, copyToClipboard, downloadBlob } from '@/lib/utils'
import { GROUPING_LABELS, SCOPE_LABELS } from '@/lib/labels'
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

export function Reports() {
  const { user } = useAuth()
  const [filters, setFilters] = useState<OccurrenceFilters>({})
  const [fields, setFields] = useState<ReportField[]>([])
  const [templates, setTemplates] = useState<ReportTemplate[]>([])
  const [selectedTemplateId, setSelectedTemplateId] = useState<string>('')

  // Report Builder State
  const [headerTitle, setHeaderTitle] = useState('ATC Vision — Relatório de Confiabilidade')
  const [customSubtitle, setCustomSubtitle] = useState('')
  const [branding, setBranding] = useState<ReportBrandingValues>(DEFAULT_REPORT_BRANDING)
  const [logoDataUrl, setLogoDataUrl] = useState<string | null>(null)
  const [scope, setScope] = useState<ReportScope>('relevant_or_analyze')
  const [groupingField, setGroupingField] = useState<GroupingField>('arvore_planta')
  const [sortKey, setSortKey] = useState<SortKey>('arvore_abertura_asc')
  const [selectedFieldKeys, setSelectedFieldKeys] = useState<string[]>([])
  const [includeComments, setIncludeComments] = useState<boolean>(true)
  const [exportFormat, setExportFormat] = useState<ExportFormat>('pdf')
  const [layoutPrefs, setLayoutPrefs] = useState<ResolvedReportLayoutPrefs>(DEFAULT_LAYOUT_PREFS)

  // Live match count preview
  const [matchingCount, setMatchingCount] = useState<number | null>(null)
  const [textPreviewFormat, setTextPreviewFormat] = useState<'whatsapp' | 'markdown'>('whatsapp')

  // Text preview modal for WhatsApp / Teams
  const [textPreviewOpen, setTextPreviewOpen] = useState(false)
  const [generatedText, setGeneratedText] = useState('')
  const [generating, setGenerating] = useState(false)

  // HTML visual preview modal
  const [htmlPreviewOpen, setHtmlPreviewOpen] = useState(false)
  const [htmlPreviewContent, setHtmlPreviewContent] = useState('')
  const [previewLoading, setPreviewLoading] = useState(false)

  // Save new template modal
  const [saveTemplateOpen, setSaveTemplateOpen] = useState(false)
  const [newTemplateName, setNewTemplateName] = useState('')
  const [newTemplateDesc, setNewTemplateDesc] = useState('')

  const loadInitial = async () => {
    try {
      const [fList, tList, sysCfg] = await Promise.all([
        reportsApi.fields(),
        reportsApi.templates(),
        settingsApi.get().catch(() => null),
      ])
      setFields(fList)
      setTemplates(tList)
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
      if (tList.length > 0) {
        applyTemplate(tList[0])
      } else {
        setSelectedFieldKeys(fList.filter((f) => f.default).map((f) => f.key))
      }
    } catch {
      toast.error('Erro ao carregar configurações de relatórios')
    }
  }

  useEffect(() => {
    loadInitial()
  }, [])

  // Live preview count matching active filters + scope
  useEffect(() => {
    const controller = new AbortController()
    const scoped: OccurrenceFilters = { ...filters }
    if (scope === 'relevant') scoped.only_relevant = true
    else if (scope === 'analyze') scoped.only_analyze = true
    else if (scope === 'meeting') scoped.only_meeting = true

    if (scope === 'relevant_or_analyze') {
      // Backend applies OR; estimate count via total - or fetch both cleanly
      Promise.all([
        occurrencesApi.list({ ...filters, only_relevant: true }, 1, 0, controller.signal),
        occurrencesApi.list({ ...filters, only_analyze: true }, 1, 0, controller.signal),
        occurrencesApi.list({ ...filters, only_relevant: true, only_analyze: true }, 1, 0, controller.signal),
      ])
        .then(([rel, ana, both]) => {
          if (!controller.signal.aborted) {
            setMatchingCount(rel.total + ana.total - both.total)
          }
        })
        .catch(() => {})
    } else {
      occurrencesApi
        .list(scoped, 1, 0, controller.signal)
        .then((res) => {
          if (!controller.signal.aborted) setMatchingCount(res.total)
        })
        .catch(() => {})
    }
    return () => controller.abort()
  }, [filters, scope])

  const normalizeGrouping = (raw?: string): GroupingField => {
    if (!raw || raw === 'nenhum' || raw === 'none') return 'none'
    if (raw === 'tipo' || raw === 'tipo_ocorrencia') return 'tipo_ocorrencia'
    if (raw in GROUPING_LABELS) return raw as GroupingField
    return 'arvore_planta'
  }

  const applyTemplate = (t: ReportTemplate) => {
    setSelectedTemplateId(t.id)
    setHeaderTitle(t.header_title)
    setSelectedFieldKeys(t.selected_fields)
    setGroupingField(normalizeGrouping(t.grouping_field))
    setIncludeComments(t.include_atc_comments)
    setExportFormat((t.export_format_default as ExportFormat) || 'pdf')
    setLayoutPrefs({
      orientation: t.orientation === 'portrait' ? 'portrait' : 'landscape',
      page_break_per_group: Boolean(t.page_break_per_group),
      layout_mode:
        t.layout_mode === 'cards' || t.layout_mode === 'table' ? t.layout_mode : 'auto',
      show_kpis: t.show_kpis !== false,
      hide_empty_fields: Boolean(t.hide_empty_fields),
    })
  }

  const toggleField = (key: string) => {
    setSelectedFieldKeys((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
    )
  }

  const buildGenerateRequest = (fmt: ExportFormat, preview = false): GenerateRequest => ({
    template_id: selectedTemplateId || undefined,
    selected_fields: selectedFieldKeys.length > 0 ? selectedFieldKeys : undefined,
    grouping_field: groupingField,
    header_title: headerTitle,
    subtitle:
      customSubtitle.trim() ||
      `${SCOPE_LABELS[scope]} | Agrupamento: ${GROUPING_LABELS[groupingField]}`,
    include_atc_comments: includeComments,
    format: fmt,
    scope: scope,
    filters: filtersToReportJson({ ...filters, sort: sortKey }),
    orientation: layoutPrefs.orientation,
    page_break_per_group: groupingField !== 'none' && layoutPrefs.page_break_per_group,
    layout_mode: layoutPrefs.layout_mode,
    show_kpis: layoutPrefs.show_kpis,
    hide_empty_fields: layoutPrefs.hide_empty_fields,
    system_name: branding.system_name.trim() || undefined,
    company_name: branding.company_name.trim() || undefined,
    department: branding.department.trim() || undefined,
    author_name: branding.author_name.trim() || undefined,
    include_logo: branding.include_logo,
    ...(preview ? { preview: true } : {}),
  })

  const handleGenerate = async (fmt: ExportFormat) => {
    setExportFormat(fmt)
    setGenerating(true)
    const req = buildGenerateRequest(fmt, false)

    try {
      const res = await reportsApi.generate(req)
      if (res.kind === 'json') {
        setTextPreviewFormat(fmt === 'markdown' ? 'markdown' : 'whatsapp')
        setGeneratedText(res.data.text)
        setTextPreviewOpen(true)
      } else {
        downloadBlob(res.data.blob, res.data.filename || `relatorio_atc_vision.${fmt}`)
        toast.success(`Relatório ${fmt.toUpperCase()} gerado com sucesso!`)
      }
    } catch (err: any) {
      toast.error(err.message || 'Erro ao gerar relatório')
    } finally {
      setGenerating(false)
    }
  }

  const handlePreviewHtml = async () => {
    setHtmlPreviewOpen(true)
    setPreviewLoading(true)
    setHtmlPreviewContent('')
    try {
      const res = await reportsApi.generate(buildGenerateRequest('html', true))
      if (res.kind === 'blob') {
        setHtmlPreviewContent(await res.data.blob.text())
      } else {
        setHtmlPreviewContent(`<pre>${res.data.text}</pre>`)
      }
    } catch (err: any) {
      toast.error(err.message || 'Erro ao pré-visualizar relatório')
      setHtmlPreviewOpen(false)
    } finally {
      setPreviewLoading(false)
    }
  }

  const availableKeySet = new Set(fields.map((f) => f.key))
  const hasNotaOrdem =
    selectedFieldKeys.includes('nota_ordem') ||
    (selectedFieldKeys.includes('numero_nota') && selectedFieldKeys.includes('numero_ordem'))
  const hasNotifDesc =
    selectedFieldKeys.includes('descricao_notificacao') || selectedFieldKeys.includes('descricoes_longas')
  const hasConfText =
    selectedFieldKeys.includes('texto_confirmacao') || selectedFieldKeys.includes('descricoes_longas')
  const missingCoreSapFields = !hasNotaOrdem || !hasNotifDesc || !hasConfText

  const applySapEssentials = () => {
    const base = [
      'nota_ordem',
      'posicao_funcional',
      'titulo_resumo',
      ...(availableKeySet.has('descricao_notificacao') ? ['descricao_notificacao'] : []),
      ...(availableKeySet.has('texto_confirmacao') ? ['texto_confirmacao'] : []),
      ...(!availableKeySet.has('descricao_notificacao') && !availableKeySet.has('texto_confirmacao')
        ? ['descricoes_longas']
        : []),
      'pane',
      'jump',
      'defeito_causa',
      'executantes_hh',
      'comentarios_atc',
    ]
    const next = base.filter((k) => availableKeySet.size === 0 || availableKeySet.has(k))
    setSelectedFieldKeys(next)
  }

  const ensureCoreSapFields = () => {
    setSelectedFieldKeys((prev) => {
      const next = new Set(prev)
      if (!hasNotaOrdem) {
        if (availableKeySet.has('nota_ordem')) next.add('nota_ordem')
        else {
          if (availableKeySet.has('numero_nota')) next.add('numero_nota')
          if (availableKeySet.has('numero_ordem')) next.add('numero_ordem')
        }
      }
      if (!hasNotifDesc) {
        if (availableKeySet.has('descricao_notificacao')) next.add('descricao_notificacao')
        else if (availableKeySet.has('descricoes_longas')) next.add('descricoes_longas')
      }
      if (!hasConfText) {
        if (availableKeySet.has('texto_confirmacao')) next.add('texto_confirmacao')
        else if (availableKeySet.has('descricoes_longas')) next.add('descricoes_longas')
      }
      return Array.from(next)
    })
  }

  const handleSaveTemplate = async () => {
    if (!newTemplateName.trim()) return
    try {
      const created = await reportsApi.createTemplate({
        name: newTemplateName.trim(),
        description: newTemplateDesc.trim(),
        selected_fields: selectedFieldKeys,
        grouping_field: groupingField,
        include_atc_comments: includeComments,
        header_title: headerTitle,
        export_format_default: exportFormat,
        ...layoutPrefs,
      })
      toast.success('Template salvo com sucesso!')
      setTemplates((prev) => [...prev, created])
      setSelectedTemplateId(created.id)
      setSaveTemplateOpen(false)
      setNewTemplateName('')
      setNewTemplateDesc('')
    } catch {
      toast.error('Erro ao salvar template')
    }
  }

  const handleUpdateTemplate = async () => {
    if (!selectedTemplateId) return
    const existing = templates.find((t) => t.id === selectedTemplateId)
    if (!existing) return
    try {
      const updated = await reportsApi.updateTemplate(selectedTemplateId, {
        name: existing.name,
        description: existing.description,
        selected_fields: selectedFieldKeys,
        grouping_field: groupingField,
        include_atc_comments: includeComments,
        header_title: headerTitle,
        export_format_default: exportFormat,
        ...layoutPrefs,
      })
      setTemplates((prev) => prev.map((t) => (t.id === updated.id ? updated : t)))
      toast.success(`Template "${updated.name}" atualizado!`)
    } catch {
      toast.error('Erro ao atualizar template')
    }
  }

  const handleDeleteTemplate = async (id: string) => {
    try {
      await reportsApi.deleteTemplate(id)
      setTemplates((prev) => prev.filter((t) => t.id !== id))
      if (selectedTemplateId === id) {
        setSelectedTemplateId('')
      }
      toast.success('Template removido')
    } catch {
      toast.error('Erro ao remover template')
    }
  }

  const handleCopyText = async () => {
    const ok = await copyToClipboard(generatedText)
    if (ok) {
      toast.success('Texto copiado para a área de transferência!')
    } else {
      toast.error('Erro ao copiar texto')
    }
  }

  return (
    <div className="flex h-full w-full overflow-hidden bg-background">
      <FilterSidebar filters={filters} onChange={setFilters} />

      <div className="flex-1 flex flex-col h-full overflow-hidden min-w-0">
        <QuickbarPresets filters={filters} onChange={setFilters} totalCount={matchingCount ?? undefined} />

        <div className="flex-1 overflow-y-auto p-4 space-y-6 max-w-5xl mx-auto w-full">
        {/* Template Selector Bar */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-3">
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold text-muted-foreground">Template:</span>
            <select
              value={selectedTemplateId}
              onChange={(e) => {
                if (!e.target.value) {
                  setSelectedTemplateId('')
                  return
                }
                const t = templates.find((x) => x.id === e.target.value)
                if (t) applyTemplate(t)
              }}
              className="h-8 rounded-md border bg-background px-2 text-xs font-medium"
            >
              <option value="">Configuração Personalizada</option>
              {templates.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
            {matchingCount !== null && (
              <Badge variant="outline" className="text-[11px] font-mono">
                {matchingCount} ocorrência(s) no escopo
              </Badge>
            )}
          </div>

          <div className="flex items-center gap-2">
            {selectedTemplateId && (
              <Button size="xs" variant="outline" onClick={handleUpdateTemplate}>
                <Save className="size-3 mr-1" /> Atualizar Template
              </Button>
            )}
            <Button size="xs" variant="outline" onClick={() => setSaveTemplateOpen(true)}>
              <Plus className="size-3 mr-1" /> Salvar Novo Template
            </Button>
            {selectedTemplateId && (
              <Button
                size="xs"
                variant="ghost"
                className="text-red-600 hover:text-red-700 hover:bg-red-50"
                onClick={() => handleDeleteTemplate(selectedTemplateId)}
              >
                <Trash2 className="size-3" />
              </Button>
            )}
          </div>
        </div>

        {/* Builder Settings Card */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {/* Column 1: Metadata & Scope */}
          <Card className="shadow-2xs space-y-3 p-4">
            <div>
              <label className="text-xs font-semibold">Título do Cabeçalho</label>
              <Input
                value={headerTitle}
                onChange={(e) => setHeaderTitle(e.target.value)}
                className="mt-1 text-xs"
              />
            </div>

            <ReportBrandingFields
              value={branding}
              onChange={setBranding}
              logoDataUrl={logoDataUrl}
              subtitle={customSubtitle}
              onSubtitleChange={setCustomSubtitle}
              subtitlePlaceholder={`${SCOPE_LABELS[scope]} | Agrupamento: ${GROUPING_LABELS[groupingField]}`}
              compact
            />

            <div className="space-y-1.5 pt-2 border-t">
              <label className="text-xs font-semibold">Escopo das Ocorrências</label>
              <div className="space-y-1 text-xs">
                {[
                  { id: 'meeting', label: '🎯 Pauta da Reunião Diária (Destacados)' },
                  { id: 'relevant_or_analyze', label: '⭐ Foco ATC (Relevantes ou Analisar)' },
                  { id: 'relevant', label: '⭐ Apenas Ocorrências Relevantes' },
                  { id: 'analyze', label: '🔍 Apenas Marcadas p/ Analisar' },
                  { id: 'all', label: '📋 Todas as Ocorrências do Filtro Ativo' },
                ].map((s) => (
                  <label key={s.id} className="flex items-center gap-2 cursor-pointer p-1 rounded hover:bg-muted">
                    <input
                      type="radio"
                      name="scope"
                      checked={scope === s.id}
                      onChange={() => setScope(s.id as any)}
                      className="size-3.5"
                    />
                    <span>{s.label}</span>
                  </label>
                ))}
              </div>
            </div>

            <div className="space-y-1.5 pt-2 border-t">
              <label className="text-xs font-semibold">Agrupamento de Linhas</label>
              <select
                value={groupingField}
                onChange={(e) => setGroupingField(e.target.value as GroupingField)}
                className="w-full h-8 rounded-md border bg-background px-2 text-xs font-medium"
              >
                <option value="area_operacional">Área Operacional</option>
                <option value="arvore_planta">Árvore de Planta / Linha</option>
                <option value="posicao_funcional">Posição Funcional</option>
                <option value="tipo_ocorrencia">Tipo de Ocorrência</option>
                <option value="status_atc">Status ATC</option>
                <option value="especialidade">Especialidade</option>
                <option value="turno">Turno</option>
                <option value="none">Sem Agrupamento</option>
              </select>
            </div>

            <div className="space-y-1.5 pt-2 border-t">
              <label className="text-xs font-semibold">Ordenação</label>
              <select
                value={sortKey}
                onChange={(e) => setSortKey(e.target.value as SortKey)}
                aria-label="Ordenação do Relatório"
                className="w-full h-8 rounded-md border bg-background px-2 text-xs font-medium"
              >
                <option value="arvore_abertura_asc">Árvore de cadastro → Data (crescente)</option>
                <option value="arvore_asc">Árvore de cadastro → Data (recente primeiro)</option>
                <option value="data_asc_arvore">Data (crescente) → Árvore de cadastro</option>
                <option value="data_desc_arvore">Data (recente) → Árvore de cadastro</option>
                <option value="abertura_desc">Data Abertura (mais recente)</option>
                <option value="abertura_asc">Data Abertura (mais antiga)</option>
                <option value="pane_desc">Maior Duração de Pane</option>
              </select>
            </div>

            <div className="pt-2 border-t">
              <label className="flex items-center gap-2 text-xs font-medium cursor-pointer">
                <input
                  type="checkbox"
                  checked={includeComments}
                  onChange={(e) => setIncludeComments(e.target.checked)}
                  className="size-3.5"
                />
                Incluir Parecer Técnico e Comentários ATC
              </label>
            </div>

            <div className="space-y-1.5">
              <span className="text-xs font-semibold block">Personalização Visual (PDF / HTML)</span>
              <ReportLayoutControls
                value={layoutPrefs}
                onChange={setLayoutPrefs}
                hasGrouping={groupingField !== 'none'}
              />
            </div>
          </Card>

          {/* Column 2: Field Selection Checklist */}
          <Card className="md:col-span-2 shadow-2xs p-4 space-y-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-xs font-semibold">Colunas e Campos Incluídos no Relatório</h3>
                  <Badge variant="outline" className="text-[10px] font-mono">
                    {selectedFieldKeys.length}/{fields.length}
                  </Badge>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  Selecione os dados técnicos exibidos em PDF, Excel, CSV, HTML, JSON, WhatsApp e Markdown
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-1">
                <Button
                  type="button"
                  size="xs"
                  variant="outline"
                  onClick={applySapEssentials}
                  className="h-6 text-[10px] gap-1 border-primary/40 text-primary hover:bg-primary/10"
                  title="Seleciona Nota/Ordem, Posição Funcional, Título, Descrição da Notificação, Textos das Confirmações, Pane, Jump e Parecer"
                >
                  <Sparkles className="size-3" /> Essenciais SAP
                </Button>
                <Button
                  type="button"
                  size="xs"
                  variant="ghost"
                  onClick={() => setSelectedFieldKeys(fields.filter((f) => f.default).map((f) => f.key))}
                  className="h-6 text-[10px]"
                >
                  Padrões
                </Button>
                <Button
                  type="button"
                  size="xs"
                  variant="ghost"
                  onClick={() => setSelectedFieldKeys(fields.map((f) => f.key))}
                  className="h-6 text-[10px]"
                >
                  Todos
                </Button>
                <Button
                  type="button"
                  size="xs"
                  variant="ghost"
                  onClick={() => setSelectedFieldKeys([])}
                  className="h-6 text-[10px] text-muted-foreground"
                >
                  Limpar
                </Button>
              </div>
            </div>

            {missingCoreSapFields && (
              <div className="flex flex-wrap items-center justify-between gap-2 px-2.5 py-1.5 rounded-md border border-amber-500/30 bg-amber-500/10 text-[11px] text-amber-800 dark:text-amber-200">
                <span>
                  Inclua <strong>Nota/Ordem</strong>, <strong>Descrição da Notificação</strong> e{' '}
                  <strong>Textos das Confirmações</strong> para exportação completa dos relatos SAP.
                </span>
                <Button
                  type="button"
                  size="xs"
                  variant="outline"
                  onClick={ensureCoreSapFields}
                  className="h-6 text-[10px] border-amber-500/40 hover:bg-amber-500/20 shrink-0"
                >
                  Incluir Agora
                </Button>
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
              {fields.map((f) => {
                const checked = selectedFieldKeys.includes(f.key)
                return (
                  <label
                    key={f.key}
                    className={`flex items-center gap-2 p-2 rounded border cursor-pointer transition-colors ${
                      checked ? 'bg-primary/5 border-primary/60 font-semibold' : 'bg-muted/30 border-border hover:bg-muted'
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleField(f.key)}
                      className="size-3.5"
                    />
                    <span className="flex-1">{f.label}</span>
                  </label>
                )
              })}
            </div>
          </Card>
        </div>

        {/* 1-Click Export Actions */}
        <Card className="shadow-2xs p-4 bg-muted/20 border-dashed">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div className="flex items-center gap-2">
              <h3 className="text-xs font-semibold">Pré-visualização &amp; Exportação (1 Clique)</h3>
              {matchingCount !== null && (
                <span className="text-[11px] text-muted-foreground">
                  · Exportando <strong className="text-foreground font-mono">{matchingCount}</strong> ocorrência(s)
                </span>
              )}
            </div>
            <Button
              type="button"
              size="xs"
              variant="outline"
              onClick={handlePreviewHtml}
              disabled={generating || previewLoading}
              className="h-7 px-2.5 text-xs font-semibold border-primary/50 text-primary hover:bg-primary/10"
            >
              {previewLoading ? (
                <Loader2 className="size-3.5 animate-spin mr-1.5" />
              ) : (
                <Eye className="size-3.5 mr-1.5" />
              )}
              Pré-visualizar Relatório
            </Button>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-2.5">
            <Button
              className={cn(
                'h-10 text-xs font-semibold bg-red-700 hover:bg-red-800 text-white',
                exportFormat === 'pdf' && 'ring-2 ring-primary ring-offset-1'
              )}
              onClick={() => handleGenerate('pdf')}
              disabled={generating}
            >
              {generating ? <Loader2 className="size-4 animate-spin mr-1" /> : <FileText className="size-4 mr-1" />}
              PDF
            </Button>

            <Button
              className={cn(
                'h-10 text-xs font-semibold bg-emerald-700 hover:bg-emerald-800 text-white',
                exportFormat === 'xlsx' && 'ring-2 ring-primary ring-offset-1'
              )}
              onClick={() => handleGenerate('xlsx')}
              disabled={generating}
            >
              {generating ? <Loader2 className="size-4 animate-spin mr-1" /> : <FileSpreadsheet className="size-4 mr-1" />}
              Excel (.xlsx)
            </Button>

            <Button
              variant="outline"
              className={cn(
                'h-10 text-xs font-semibold',
                exportFormat === 'csv' && 'ring-2 ring-primary ring-offset-1'
              )}
              onClick={() => handleGenerate('csv')}
              disabled={generating}
            >
              <Download className="size-4 mr-1" />
              CSV
            </Button>

            <Button
              variant="outline"
              className={cn(
                'h-10 text-xs font-semibold',
                exportFormat === 'html' && 'ring-2 ring-primary ring-offset-1'
              )}
              onClick={() => handleGenerate('html')}
              disabled={generating}
            >
              <Globe className="size-4 mr-1" />
              HTML
            </Button>

            <Button
              variant="outline"
              className={cn(
                'h-10 text-xs font-semibold',
                exportFormat === 'json' && 'ring-2 ring-primary ring-offset-1'
              )}
              onClick={() => handleGenerate('json')}
              disabled={generating}
            >
              <Database className="size-4 mr-1" />
              JSON
            </Button>

            <Button
              className={cn(
                'h-10 text-xs font-semibold bg-amber-600 hover:bg-amber-700 text-white',
                exportFormat === 'whatsapp' && 'ring-2 ring-primary ring-offset-1'
              )}
              onClick={() => handleGenerate('whatsapp')}
              disabled={generating}
            >
              <MessageSquare className="size-4 mr-1" />
              WhatsApp
            </Button>

            <Button
              variant="outline"
              className={cn(
                'h-10 text-xs font-semibold',
                exportFormat === 'markdown' && 'ring-2 ring-primary ring-offset-1'
              )}
              onClick={() => handleGenerate('markdown')}
              disabled={generating}
            >
              <FileCode2 className="size-4 mr-1" />
              Markdown
            </Button>
          </div>
        </Card>
      </div>

      {/* WhatsApp / Teams Text Preview Modal */}
      <Dialog open={textPreviewOpen} onOpenChange={setTextPreviewOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold flex items-center gap-2">
              <MessageSquare className="size-4 text-emerald-600" />
              {textPreviewFormat === 'markdown'
                ? 'Resumo Formatado em Markdown'
                : 'Resumo Formatado para WhatsApp e Microsoft Teams'}
            </DialogTitle>
            <DialogDescription className="text-xs">
              Texto enxuto pronto para envio à equipe e gerência com destaques e parecer do ATC.
            </DialogDescription>
          </DialogHeader>

          <div className="p-3 bg-muted/60 rounded-md border font-mono text-[11px] whitespace-pre-wrap max-h-80 overflow-y-auto leading-relaxed">
            {generatedText}
          </div>

          <DialogFooter className="flex justify-between items-center sm:justify-between">
            <Button variant="ghost" size="sm" onClick={() => setTextPreviewOpen(false)}>
              Fechar
            </Button>
            <Button size="sm" onClick={handleCopyText} className="bg-emerald-600 hover:bg-emerald-700">
              <Copy className="size-3.5 mr-1.5" />
              Copiar para Área de Transferência
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Save Template Modal */}
      <Dialog open={saveTemplateOpen} onOpenChange={setSaveTemplateOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold">Salvar Novo Template de Relatório</DialogTitle>
            <DialogDescription className="text-xs">
              Grave as colunas e configurações atuais para reutilizar nas próximas reuniões.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3 py-2">
            <div>
              <label className="text-xs font-medium">Nome do Template</label>
              <Input
                value={newTemplateName}
                onChange={(e) => setNewTemplateName(e.target.value)}
                placeholder="Ex: Alinhamento Matinal Operação"
                className="mt-1"
              />
            </div>
            <div>
              <label className="text-xs font-medium">Descrição</label>
              <Input
                value={newTemplateDesc}
                onChange={(e) => setNewTemplateDesc(e.target.value)}
                placeholder="Ex: Foco nas panes e intervenções elétricas"
                className="mt-1"
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="ghost" size="sm" onClick={() => setSaveTemplateOpen(false)}>
              Cancelar
            </Button>
            <Button size="sm" onClick={handleSaveTemplate} disabled={!newTemplateName.trim()}>
              Salvar Template
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ReportPreviewDialog
        open={htmlPreviewOpen}
        onOpenChange={setHtmlPreviewOpen}
        title={headerTitle}
        htmlContent={htmlPreviewContent}
        metaBadges={formatLayoutMetaBadges(layoutPrefs, groupingField !== 'none')}
        loading={previewLoading}
        exporting={generating}
        onDownloadPdf={() => handleGenerate('pdf')}
        onDownloadXlsx={() => handleGenerate('xlsx')}
        onDownloadHtml={() => handleGenerate('html')}
      />
    </div>
  </div>
  )
}
