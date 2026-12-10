import React, { useEffect, useState } from 'react'
import { presetsApi, settingsApi, tokensApi, webhooksApi } from '@/api'
import type {
  ApiTokenCreated,
  ApiTokenItem,
  Preset,
  Settings as SystemSettingsType,
  Webhook,
} from '@/api/types'
import { useAuth } from '@/context/AuthContext'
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
  BookmarkPlus,
  Building2,
  Copy,
  FolderSync,
  Image as ImageIcon,
  KeyRound,
  Layers,
  Pencil,
  Plus,
  Save,
  Send,
  Settings as SettingsIcon,
  Shield,
  Trash2,
  Upload,
  Webhook as WebhookIcon,
} from 'lucide-react'
import { toast } from 'sonner'
import { cn } from '@/lib/utils'
import { PresetEditorModal } from '@/components/presets/PresetEditorModal'
import { OperationalUnitsManager } from '@/components/operational-units/OperationalUnitsManager'

const MAX_LOGO_DATA_URL_CHARS = 400_000

async function resizeLogoToDataUrl(file: File): Promise<string> {
  if (!file.type.startsWith('image/')) {
    throw new Error('Selecione um arquivo de imagem válido (PNG, JPG, WebP ou SVG).')
  }
  const objectUrl = URL.createObjectURL(file)
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image()
      el.onload = () => resolve(el)
      el.onerror = () => reject(new Error('Não foi possível ler a imagem selecionada.'))
      el.src = objectUrl
    })

    const renderScaled = (maxHeight: number, mime: 'image/png' | 'image/jpeg', quality?: number) => {
      const ratio = img.naturalHeight > maxHeight ? maxHeight / img.naturalHeight : 1
      const maxWidth = 640
      const widthRatio = img.naturalWidth * ratio > maxWidth ? maxWidth / img.naturalWidth : ratio
      const w = Math.max(1, Math.round(img.naturalWidth * widthRatio))
      const h = Math.max(1, Math.round(img.naturalHeight * widthRatio))
      const canvas = document.createElement('canvas')
      canvas.width = w
      canvas.height = h
      const ctx = canvas.getContext('2d')
      if (!ctx) throw new Error('Falha ao inicializar canvas do navegador.')
      if (mime === 'image/jpeg') {
        ctx.fillStyle = '#ffffff'
        ctx.fillRect(0, 0, w, h)
      }
      ctx.drawImage(img, 0, 0, w, h)
      return canvas.toDataURL(mime, quality)
    }

    let dataUrl = renderScaled(160, 'image/png')
    if (dataUrl.length > MAX_LOGO_DATA_URL_CHARS) {
      dataUrl = renderScaled(110, 'image/png')
    }
    if (dataUrl.length > MAX_LOGO_DATA_URL_CHARS) {
      dataUrl = renderScaled(160, 'image/jpeg', 0.88)
    }
    if (dataUrl.length > MAX_LOGO_DATA_URL_CHARS) {
      throw new Error('A imagem é muito complexa/grande mesmo após redimensionamento (máx. 400 KB).')
    }
    return dataUrl
  } finally {
    URL.revokeObjectURL(objectUrl)
  }
}

export function Settings() {
  const { user } = useAuth()
  const [activeTab, setActiveTab] = useState<'general' | 'units'>('general')
  const [settingsData, setSettingsData] = useState<SystemSettingsType | null>(null)
  const [presets, setPresets] = useState<Preset[]>([])
  const [tokens, setTokens] = useState<ApiTokenItem[]>([])
  const [webhooks, setWebhooks] = useState<Webhook[]>([])
  const [loading, setLoading] = useState(true)

  // Preset Creation/Editing modal
  const [presetModalOpen, setPresetModalOpen] = useState(false)
  const [presetToEdit, setPresetToEdit] = useState<Preset | null>(null)

  // API Token Generation modal
  const [tokenModalOpen, setTokenModalOpen] = useState(false)
  const [tokenName, setTokenName] = useState('')
  const [createdTokenResult, setCreatedTokenResult] = useState<ApiTokenCreated | null>(null)

  // Webhook Creation modal
  const [webhookModalOpen, setWebhookModalOpen] = useState(false)
  const [webhookName, setWebhookName] = useState('')
  const [webhookUrl, setWebhookUrl] = useState('')

  const loadAll = async () => {
    setLoading(true)
    try {
      const isAdmin = Boolean(user?.is_admin)
      const [s, p, t, w] = await Promise.all([
        settingsApi.get().catch((err) => {
          console.warn('Erro ao carregar configurações gerais:', err)
          return null
        }),
        presetsApi.list().catch((err) => {
          console.warn('Erro ao carregar presets:', err)
          return []
        }),
        isAdmin
          ? tokensApi.list().catch((err) => {
              console.warn('Erro ao carregar tokens:', err)
              return []
            })
          : Promise.resolve([]),
        isAdmin
          ? webhooksApi.list().catch((err) => {
              console.warn('Erro ao carregar webhooks:', err)
              return []
            })
          : Promise.resolve([]),
      ])
      if (s) setSettingsData(s)
      setPresets(p)
      setTokens(t)
      setWebhooks(w)
    } catch {
      toast.error('Erro ao carregar configurações do sistema')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadAll()
  }, [user?.is_admin])

  const handleSaveSettings = async () => {
    if (!settingsData) return
    const warn = settingsData.storage_warning_pct ?? 75
    const crit = settingsData.storage_critical_pct ?? 90
    if (warn >= crit) {
      toast.error('O limite de alerta amarelo deve ser menor que o limite crítico.')
      return
    }
    try {
      const updated = await settingsApi.put(settingsData)
      setSettingsData(updated)
      toast.success('Configurações do sistema salvas com sucesso!')
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao atualizar configurações')
    }
  }

  const handleDeletePreset = async (id: string) => {
    try {
      await presetsApi.remove(id)
      setPresets((prev) => prev.filter((p) => p.id !== id))
      toast.success('Preset removido')
    } catch {
      toast.error('Erro ao remover preset')
    }
  }

  const handleCreateToken = async () => {
    if (!tokenName.trim()) return
    try {
      const res = await tokensApi.create(tokenName.trim())
      setCreatedTokenResult(res)
      setTokens((prev) => [res.item, ...prev])
      toast.success('Token de API gerado com sucesso!')
    } catch {
      toast.error('Erro ao gerar token de API')
    }
  }

  const handleRevokeToken = async (id: string) => {
    try {
      await tokensApi.revoke(id)
      setTokens((prev) => prev.filter((t) => t.id !== id))
      toast.success('Token revogado')
    } catch {
      toast.error('Erro ao revogar token')
    }
  }

  const handleCreateWebhook = async () => {
    if (!webhookName.trim() || !webhookUrl.trim()) return
    try {
      const created = await webhooksApi.create({
        name: webhookName.trim(),
        target_url: webhookUrl.trim(),
        events: ['document.ingested'],
        is_active: true,
      })
      setWebhooks((prev) => [...prev, created])
      toast.success('Webhook cadastrado com sucesso!')
      setWebhookModalOpen(false)
      setWebhookName('')
      setWebhookUrl('')
    } catch {
      toast.error('Erro ao cadastrar webhook')
    }
  }

  const handleDeleteWebhook = async (id: string) => {
    try {
      await webhooksApi.remove(id)
      setWebhooks((prev) => prev.filter((w) => w.id !== id))
      toast.success('Webhook excluído')
    } catch {
      toast.error('Erro ao excluir webhook')
    }
  }

  if (loading || !settingsData) {
    return <div className="p-8 text-center text-xs text-muted-foreground">Carregando configurações...</div>
  }

  return (
    <div className="flex flex-col h-full w-full overflow-hidden bg-background">
      <div className="bg-card border-b p-3 flex flex-wrap items-center justify-between gap-2 shrink-0 shadow-2xs">
        <div>
          <h1 className="text-sm font-bold flex items-center gap-2">
            <SettingsIcon className="size-4 text-primary" />
            Configurações e Parâmetros Operacionais
          </h1>
          <p className="text-[11px] text-muted-foreground">
            Ajustes da rotina matinal, unidades operacionais, OCR, tokens de API e filtros salvos
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center gap-1 bg-muted/60 p-0.5 rounded-md border border-border/50">
            <Button
              type="button"
              size="xs"
              variant={activeTab === 'general' ? 'default' : 'ghost'}
              onClick={() => setActiveTab('general')}
              className="h-7 text-xs gap-1"
            >
              <SettingsIcon className="size-3.5" /> Geral &amp; Presets
            </Button>
            <Button
              type="button"
              size="xs"
              variant={activeTab === 'units' ? 'default' : 'ghost'}
              onClick={() => setActiveTab('units')}
              className="h-7 text-xs gap-1"
            >
              <Layers className="size-3.5" /> Unidades Operacionais (Áreas)
            </Button>
          </div>

          {activeTab === 'general' && (
            <Button size="sm" onClick={handleSaveSettings}>
              <Save className="size-3.5 mr-1.5" /> Salvar Preferências
            </Button>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-4 space-y-6 max-w-5xl mx-auto w-full">
        {activeTab === 'units' ? (
          <OperationalUnitsManager />
        ) : (
          <>
        {/* System Settings Section */}
        <Card className="shadow-2xs p-4 space-y-4">
          <CardTitle className="text-xs font-semibold flex items-center gap-1.5">
            <Shield className="size-4 text-primary" /> Janela Operacional do Relatório Diário e OCR
          </CardTitle>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs">
            <div>
              <label className="font-medium">Horário de Corte Inicial</label>
              <Input
                value={settingsData.daily_cutoff_start}
                onChange={(e) =>
                  setSettingsData({ ...settingsData, daily_cutoff_start: e.target.value })
                }
                placeholder="06:00"
                className="mt-1 font-mono"
              />
              <span className="text-[10px] text-muted-foreground">Horário padrão de início de turno</span>
            </div>

            <div>
              <label className="font-medium">Horário de Corte Final</label>
              <Input
                value={settingsData.daily_cutoff_end}
                onChange={(e) =>
                  setSettingsData({ ...settingsData, daily_cutoff_end: e.target.value })
                }
                placeholder="06:00"
                className="mt-1 font-mono"
              />
              <span className="text-[10px] text-muted-foreground">Horário de fechamento da rotina matinal</span>
            </div>

            <div>
              <label className="font-medium">Tela Inicial Padrão</label>
              <select
                value={settingsData.default_home}
                onChange={(e) =>
                  setSettingsData({ ...settingsData, default_home: e.target.value as any })
                }
                className="h-8 mt-1 w-full rounded-md border bg-background px-2 text-xs"
              >
                <option value="daily">Relatório Diário (Recomendado)</option>
                <option value="occurrences">Explorador de Ocorrências</option>
                <option value="dashboards">Dashboards de Confiabilidade</option>
              </select>
            </div>
          </div>

          <div className="pt-3 border-t grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
            <div>
              <label className="font-medium">Pasta Monitorada (Watch Folder Inbox)</label>
              <Input
                value={settingsData.watch_folder_path}
                onChange={(e) =>
                  setSettingsData({ ...settingsData, watch_folder_path: e.target.value })
                }
                className="mt-1 font-mono text-[11px]"
              />
              <label className="flex items-center gap-2 mt-2 cursor-pointer text-[11px]">
                <input
                  type="checkbox"
                  checked={settingsData.watch_folder_enabled}
                  onChange={(e) =>
                    setSettingsData({ ...settingsData, watch_folder_enabled: e.target.checked })
                  }
                  className="size-3.5"
                />
                Ativar monitoramento contínuo em segundo plano
              </label>
            </div>

            <div>
              <label className="font-medium">Motor de OCR Híbrido (OCRmyPDF + Tesseract)</label>
              <div className="flex items-center gap-2 mt-1">
                <label className="flex items-center gap-2 cursor-pointer text-[11px]">
                  <input
                    type="checkbox"
                    checked={settingsData.ocr_enabled}
                    onChange={(e) =>
                      setSettingsData({ ...settingsData, ocr_enabled: e.target.checked })
                    }
                    className="size-3.5"
                  />
                  Ativar fallback automático de OCR para PDFs sem texto selecionável
                </label>
              </div>
              <div className="mt-2">
                <span className="text-[11px] text-muted-foreground">
                  Mínimo de caracteres por página para disparar OCR:
                </span>
                <Input
                  type="number"
                  value={settingsData.ocr_min_chars_per_page}
                  onChange={(e) =>
                    setSettingsData({
                      ...settingsData,
                      ocr_min_chars_per_page: parseInt(e.target.value) || 40,
                    })
                  }
                  className="w-24 mt-1 font-mono text-xs"
                />
              </div>
            </div>
          </div>

          {/* Storage Diagnostic Quota & Alert Thresholds */}
          <div className="pt-3 border-t space-y-2 text-xs">
            <div>
              <span className="font-medium text-foreground block">
                Diagnóstico de Capacidade de Armazenamento (PDFs + Banco)
              </span>
              <span className="text-[10px] text-muted-foreground">
                Exclusivamente informativo (nunca remove PDFs automaticamente). Deixe a cota vazia para ler o disco do servidor.
              </span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <div>
                <label className="font-medium">Cota Diagnóstica (MB)</label>
                <Input
                  type="number"
                  min={1}
                  value={settingsData.storage_quota_mb ?? ''}
                  onChange={(e) => {
                    const v = e.target.value.trim()
                    setSettingsData({
                      ...settingsData,
                      storage_quota_mb: v ? Math.max(1, parseInt(v, 10) || 1) : null,
                    })
                  }}
                  placeholder="Automático (disco)"
                  className="mt-1 font-mono text-xs"
                />
              </div>
              <div>
                <label className="font-medium">Limite de Alerta (%)</label>
                <Input
                  type="number"
                  min={1}
                  max={98}
                  value={settingsData.storage_warning_pct ?? 75}
                  onChange={(e) =>
                    setSettingsData({
                      ...settingsData,
                      storage_warning_pct: Math.min(98, Math.max(1, parseInt(e.target.value, 10) || 75)),
                    })
                  }
                  className="mt-1 font-mono text-xs"
                />
              </div>
              <div>
                <label className="font-medium">Limite Crítico (%)</label>
                <Input
                  type="number"
                  min={2}
                  max={99}
                  value={settingsData.storage_critical_pct ?? 90}
                  onChange={(e) =>
                    setSettingsData({
                      ...settingsData,
                      storage_critical_pct: Math.min(99, Math.max(2, parseInt(e.target.value, 10) || 90)),
                    })
                  }
                  className="mt-1 font-mono text-xs"
                />
              </div>
            </div>
          </div>
        </Card>

        {/* Report Identity & Header Logo Customization */}
        <Card className="shadow-2xs p-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="text-xs font-semibold flex items-center gap-1.5">
                <Building2 className="size-4 text-primary" /> Identidade Visual e Cabeçalho dos Relatórios
              </CardTitle>
              <CardDescription className="text-[11px]">
                Personalize o logotipo, nome do sistema, planta/departamento e emitente padrão exibidos nos relatórios PDF, HTML e Excel
              </CardDescription>
            </div>
            <Button size="xs" variant="outline" onClick={handleSaveSettings} className="gap-1">
              <Save className="size-3" /> Salvar Identidade
            </Button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-12 gap-4 items-start text-xs">
            {/* Logo Uploader + Preview */}
            <div className="md:col-span-4 space-y-2 p-3 rounded-lg border bg-muted/20">
              <label className="font-medium block text-foreground">Logotipo do Cabeçalho</label>
              <div className="h-24 rounded-md border border-dashed bg-background flex items-center justify-center p-2 overflow-hidden">
                {settingsData.report_logo_data_url ? (
                  <img
                    src={settingsData.report_logo_data_url}
                    alt="Logotipo dos relatórios"
                    className="max-h-20 max-w-full object-contain"
                  />
                ) : (
                  <div className="text-center text-muted-foreground space-y-1">
                    <ImageIcon className="size-6 mx-auto opacity-35" />
                    <span className="text-[10px] block">Nenhum logo configurado</span>
                  </div>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <label className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border bg-background hover:bg-muted text-[11px] font-medium cursor-pointer">
                  <Upload className="size-3 text-primary" />
                  <span>{settingsData.report_logo_data_url ? 'Trocar Logo' : 'Enviar Logo'}</span>
                  <input
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={async (e) => {
                      const file = e.target.files?.[0]
                      e.target.value = ''
                      if (!file) return
                      try {
                        const pngUrl = await resizeLogoToDataUrl(file)
                        setSettingsData((prev) =>
                          prev ? { ...prev, report_logo_data_url: pngUrl } : prev
                        )
                        toast.success('Logo carregado! Clique em Salvar Preferências para persistir.')
                      } catch (err: any) {
                        toast.error(err?.message || 'Erro ao processar imagem de logo')
                      }
                    }}
                  />
                </label>

                {settingsData.report_logo_data_url && (
                  <Button
                    type="button"
                    size="xs"
                    variant="ghost"
                    onClick={() =>
                      setSettingsData((prev) =>
                        prev ? { ...prev, report_logo_data_url: null } : prev
                      )
                    }
                    className="text-destructive hover:bg-destructive/10 h-7 px-2"
                  >
                    <Trash2 className="size-3 mr-1" /> Remover
                  </Button>
                )}
              </div>
              <span className="text-[10px] text-muted-foreground block">
                Convertido automaticamente para PNG (altura máx. 160 px).
              </span>
            </div>

            {/* Branding Text Metadata */}
            <div className="md:col-span-8 grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="font-medium">Nome do Sistema</label>
                <Input
                  value={settingsData.report_system_name ?? 'ATC Vision'}
                  onChange={(e) =>
                    setSettingsData({ ...settingsData, report_system_name: e.target.value })
                  }
                  placeholder="ATC Vision"
                  className="mt-1 text-xs"
                />
              </div>

              <div>
                <label className="font-medium">Empresa / Planta</label>
                <Input
                  value={settingsData.report_company_name ?? ''}
                  onChange={(e) =>
                    setSettingsData({ ...settingsData, report_company_name: e.target.value })
                  }
                  placeholder="Ex: Confiabilidade & Auditoria SAP PM"
                  className="mt-1 text-xs"
                />
              </div>

              <div>
                <label className="font-medium">Departamento / Área</label>
                <Input
                  value={settingsData.report_department ?? ''}
                  onChange={(e) =>
                    setSettingsData({ ...settingsData, report_department: e.target.value })
                  }
                  placeholder="Ex: Manutenção Aciaria & Refino"
                  className="mt-1 text-xs"
                />
              </div>

              <div>
                <label className="font-medium">Emitente Padrão</label>
                <Input
                  value={settingsData.report_author_default ?? ''}
                  onChange={(e) =>
                    setSettingsData({ ...settingsData, report_author_default: e.target.value })
                  }
                  placeholder="Ex: Equipe ATC / Nome do usuário"
                  className="mt-1 text-xs"
                />
              </div>
            </div>
          </div>
        </Card>

        {/* Presets Management Section */}
        <Card className="shadow-2xs p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div>
              <CardTitle className="text-xs font-semibold flex items-center gap-1.5">
                <BookmarkPlus className="size-4 text-primary" /> Filtros Pré-Cadastrados da Área (Presets)
              </CardTitle>
              <CardDescription className="text-[11px]">
                Configuração dos botões de 1 clique exibidos na rotina matinal e no explorador
              </CardDescription>
            </div>

            <Button
              size="xs"
              variant="outline"
              onClick={() => {
                setPresetToEdit(null)
                setPresetModalOpen(true)
              }}
              className="gap-1 border-primary/30 hover:bg-primary/10 text-primary font-medium"
            >
              <Plus className="size-3" /> Novo Filtro da Área
            </Button>
          </div>

          <div className="space-y-2">
            {presets.map((p) => (
              <div key={p.id} className="p-2.5 rounded border bg-card flex items-center justify-between text-xs hover:border-primary/30 transition-colors">
                <div className="flex items-center gap-2.5 overflow-hidden">
                  <div
                    className="size-3 rounded-full shrink-0"
                    style={{ backgroundColor: p.color || '#3b82f6' }}
                  />
                  <div className="overflow-hidden">
                    <p className="font-semibold text-foreground flex items-center gap-2">
                      <span>{p.name}</span>
                    </p>
                    <div className="flex flex-wrap items-center gap-1.5 mt-0.5 text-[10px] text-muted-foreground">
                      {p.filter_payload.functional_locations_prefixes && p.filter_payload.functional_locations_prefixes.length > 0 && (
                        <span className="font-mono text-[10px] text-primary font-bold bg-primary/10 border border-primary/20 px-1.5 py-0.2 rounded">
                          PF ({p.filter_payload.functional_locations_prefixes.length}):{' '}
                          {p.filter_payload.functional_locations_prefixes.join(', ')}
                        </span>
                      )}
                      {p.filter_payload.arvores && p.filter_payload.arvores.length > 0 && (
                        <span className="font-mono text-muted-foreground">
                          Árvores: {p.filter_payload.arvores.join(', ')}
                        </span>
                      )}
                      {p.filter_payload.specialties && p.filter_payload.specialties.length > 0 && (
                        <span className="font-mono text-amber-600 dark:text-amber-400">
                          {p.filter_payload.specialties.join(', ')}
                        </span>
                      )}
                      {p.filter_payload.only_pane && <Badge variant="outline" className="text-[9px] text-destructive py-0 px-1 border-destructive/30">Apenas Panes</Badge>}
                      {p.filter_payload.only_jump && <Badge variant="outline" className="text-[9px] text-amber-600 py-0 px-1 border-amber-600/30">Apenas Jumps</Badge>}
                      {p.filter_payload.only_relevant && <Badge variant="outline" className="text-[9px] text-emerald-600 py-0 px-1 border-emerald-600/30">Relevantes</Badge>}
                      {p.filter_payload.only_analyze && <Badge variant="outline" className="text-[9px] text-purple-600 py-0 px-1 border-purple-600/30">Analisar</Badge>}
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-1.5 shrink-0 ml-3">
                  {p.show_in_quickbar && <Badge variant="secondary" className="text-[10px]">Na Barra Rápida</Badge>}
                  {p.is_default && <Badge variant="outline" className="text-[10px]">Padrão</Badge>}
                  
                  <Button
                    size="xs"
                    variant="ghost"
                    className="text-muted-foreground hover:text-foreground h-7 px-2"
                    onClick={() => {
                      setPresetToEdit(p)
                      setPresetModalOpen(true)
                    }}
                    title="Editar configurações do filtro e Posições Funcionais"
                  >
                    <Pencil className="size-3 mr-1" /> Editar
                  </Button>

                  <Button
                    size="xs"
                    variant="ghost"
                    className="text-destructive hover:text-destructive hover:bg-destructive/10 h-7 px-2"
                    onClick={() => handleDeletePreset(p.id)}
                    title="Excluir este filtro pré-cadastrado"
                  >
                    <Trash2 className="size-3" />
                  </Button>
                </div>
              </div>
            ))}
            {presets.length === 0 && (
              <p className="text-[11px] text-muted-foreground italic text-center py-4">
                Nenhum filtro pré-cadastrado cadastrado. Clique no botão acima para criar o primeiro.
              </p>
            )}
          </div>
        </Card>

        {/* API Tokens Section */}
        {user?.is_admin && (
          <Card className="shadow-2xs p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <CardTitle className="text-xs font-semibold flex items-center gap-1.5">
                  <KeyRound className="size-4 text-primary" /> Tokens de API para Ingestão Automatizada
                </CardTitle>
                <CardDescription className="text-[11px]">
                  Chaves seguras para scripts, automações n8n e webhooks externos no header <code>X-API-Key</code>
                </CardDescription>
              </div>
              <Button size="xs" variant="outline" onClick={() => setTokenModalOpen(true)}>
                <Plus className="size-3 mr-1" /> Gerar Novo Token
              </Button>
            </div>

            <div className="space-y-2">
              {tokens.map((t) => (
                <div key={t.id} className="p-2.5 rounded border bg-card flex items-center justify-between text-xs">
                  <div>
                    <p className="font-semibold">{t.name}</p>
                    <p className="text-[10px] text-muted-foreground font-mono">
                      Prefixo: <b>{t.prefix || t.token_prefix}...</b> • Criado em:{' '}
                      {t.created_at ? new Date(t.created_at).toLocaleDateString('pt-BR') : '-'}
                    </p>
                  </div>
                  <Button
                    size="xs"
                    variant="ghost"
                    className="text-red-600 hover:text-red-700 hover:bg-red-50"
                    onClick={() => handleRevokeToken(t.id)}
                  >
                    <Trash2 className="size-3" />
                  </Button>
                </div>
              ))}
              {tokens.length === 0 && (
                <p className="text-muted-foreground text-[11px] italic text-center py-2">
                  Nenhum token de API adicional cadastrado.
                </p>
              )}
            </div>
          </Card>
        )}

        {/* Outgoing Webhooks Section */}
        {user?.is_admin && (
          <Card className="shadow-2xs p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <CardTitle className="text-xs font-semibold flex items-center gap-1.5">
                  <WebhookIcon className="size-4 text-primary" /> Webhooks de Notificação Externa
                </CardTitle>
                <CardDescription className="text-[11px]">
                  Notifique endpoints HTTP (n8n, Teams, alertas) instantaneamente ao ingerir novos PDFs
                </CardDescription>
              </div>
              <Button size="xs" variant="outline" onClick={() => setWebhookModalOpen(true)}>
                <Plus className="size-3 mr-1" /> Adicionar Webhook
              </Button>
            </div>

            <div className="space-y-2">
              {webhooks.map((w) => (
                <div key={w.id} className="p-2.5 rounded border bg-card flex items-center justify-between text-xs">
                  <div>
                    <p className="font-semibold">{w.name}</p>
                    <p className="text-[10px] text-muted-foreground font-mono truncate max-w-md">
                      {w.target_url}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant={w.is_active ? 'success' : 'secondary'}>
                      {w.is_active ? 'Ativo' : 'Inativo'}
                    </Badge>
                    <Button
                      size="xs"
                      variant="ghost"
                      className="text-red-600 hover:text-red-700 hover:bg-red-50"
                      onClick={() => handleDeleteWebhook(w.id)}
                    >
                      <Trash2 className="size-3" />
                    </Button>
                  </div>
                </div>
              ))}
              {webhooks.length === 0 && (
                <p className="text-muted-foreground text-[11px] italic text-center py-2">
                  Nenhum webhook cadastrado.
                </p>
              )}
            </div>
          </Card>
        )}
          </>
        )}
      </div>

      {/* Generate API Token Modal */}
      <Dialog
        open={tokenModalOpen}
        onOpenChange={(v) => {
          setTokenModalOpen(v)
          if (!v) {
            setCreatedTokenResult(null)
            setTokenName('')
          }
        }}
      >
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold">Gerar Token de API</DialogTitle>
            <DialogDescription className="text-xs">
              O token concederá permissão de ingestão direta de relatórios no endpoint <code>/api/v1/ingest</code>.
            </DialogDescription>
          </DialogHeader>

          {!createdTokenResult ? (
            <div className="space-y-3 py-2">
              <div>
                <label className="text-xs font-medium">Nome da Aplicação / Integração</label>
                <Input
                  value={tokenName}
                  onChange={(e) => setTokenName(e.target.value)}
                  placeholder="Ex: n8n Pipeline SAP"
                  className="mt-1"
                />
              </div>
            </div>
          ) : (
            <div className="space-y-3 py-2">
              <div className="p-3 bg-amber-50 dark:bg-amber-950/40 border border-amber-300 dark:border-amber-800 rounded text-xs space-y-1">
                <p className="font-bold text-amber-800 dark:text-amber-300">
                  Copie seu token agora. Ele não será exibido novamente!
                </p>
                <div className="flex items-center gap-2 mt-2">
                  <input
                    readOnly
                    value={createdTokenResult.token}
                    className="flex-1 font-mono text-[11px] p-1.5 border rounded bg-background"
                  />
                  <Button
                    size="xs"
                    onClick={() => {
                      navigator.clipboard.writeText(createdTokenResult.token)
                      toast.success('Token copiado!')
                    }}
                  >
                    <Copy className="size-3 mr-1" /> Copiar
                  </Button>
                </div>
              </div>
            </div>
          )}

          <DialogFooter>
            {!createdTokenResult ? (
              <Button size="sm" onClick={handleCreateToken} disabled={!tokenName.trim()}>
                Gerar Chave
              </Button>
            ) : (
              <Button size="sm" onClick={() => setTokenModalOpen(false)}>
                Concluído
              </Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Add Webhook Modal */}
      <Dialog open={webhookModalOpen} onOpenChange={setWebhookModalOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold">Cadastrar Webhook</DialogTitle>
            <DialogDescription className="text-xs">
              URL HTTPS para receber eventos com assinatura HMAC SHA256
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3 py-2">
            <div>
              <label className="text-xs font-medium">Nome do Webhook</label>
              <Input
                value={webhookName}
                onChange={(e) => setWebhookName(e.target.value)}
                placeholder="Ex: Notificador n8n / Teams"
                className="mt-1"
              />
            </div>
            <div>
              <label className="text-xs font-medium">URL Alvo (HTTPS)</label>
              <Input
                value={webhookUrl}
                onChange={(e) => setWebhookUrl(e.target.value)}
                placeholder="https://n8n.fk.adm.br/webhook/atc-vision"
                className="mt-1 font-mono text-xs"
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="ghost" size="sm" onClick={() => setWebhookModalOpen(false)}>
              Cancelar
            </Button>
            <Button size="sm" onClick={handleCreateWebhook} disabled={!webhookName.trim() || !webhookUrl.trim()}>
              Cadastrar
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Preset Creation & Editing Modal */}
      <PresetEditorModal
        open={presetModalOpen}
        onOpenChange={setPresetModalOpen}
        presetToEdit={presetToEdit}
        onSuccess={loadAll}
      />
    </div>
  )
}
