import React, { useEffect, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { operationalUnitsApi } from '@/api'
import type {
  OperationalUnit,
  OperationalUnitInput,
  OperationalUnitMatchType,
  OperationalUnitPreviewResult,
} from '@/api/types'
import { useAuth } from '@/context/AuthContext'
import { FunctionalLocationTreeView } from '@/components/functional-locations/FunctionalLocationTreeView'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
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
  ArrowDown,
  ArrowUp,
  Check,
  FolderTree,
  Layers,
  ListPlus,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Trash2,
} from 'lucide-react'
import { toast } from 'sonner'
import { cn } from '@/lib/utils'
import { normalizeFlPrefix, normalizeFlPrefixes } from '@/lib/presets'

const UNIT_COLORS = [
  '#0ea5e9',
  '#3b82f6',
  '#10b981',
  '#f59e0b',
  '#ef4444',
  '#8b5cf6',
  '#ec4899',
  '#14b8a6',
]

export function OperationalUnitsManager() {
  const { user } = useAuth()
  const isAdmin = Boolean(user?.is_admin)
  const queryClient = useQueryClient()

  const [units, setUnits] = useState<OperationalUnit[]>([])
  const [loading, setLoading] = useState(true)
  const [selectedUnitId, setSelectedUnitId] = useState<string | null>(null)
  const [syncing, setSyncing] = useState(false)
  const [treeRefreshTick, setTreeRefreshTick] = useState(0)

  // Unit Create/Edit Modal
  const [unitModalOpen, setUnitModalOpen] = useState(false)
  const [editingUnit, setEditingUnit] = useState<OperationalUnit | null>(null)
  const [formCode, setFormCode] = useState('')
  const [formName, setFormName] = useState('')
  const [formDesc, setFormDesc] = useState('')
  const [formColor, setFormColor] = useState('#0ea5e9')
  const [formOrder, setFormOrder] = useState<number>(0)
  const [formActive, setFormActive] = useState(true)
  const [savingUnit, setSavingUnit] = useState(false)

  // Rule Attachment Mode Tabs
  const [attachTab, setAttachTab] = useState<'tree' | 'prefix' | 'batch'>('tree')
  const [treeSelectedCodes, setTreeSelectedCodes] = useState<string[]>([])
  const [treeMatchType, setTreeMatchType] = useState<OperationalUnitMatchType>('prefix')

  // Quick Prefix + Preview
  const [patternInput, setPatternInput] = useState('')
  const [patternMatchType, setPatternMatchType] = useState<OperationalUnitMatchType>('prefix')
  const [patternNotes, setPatternNotes] = useState('')
  const [previewResult, setPreviewResult] = useState<OperationalUnitPreviewResult | null>(null)
  const [previewing, setPreviewing] = useState(false)

  // Batch Paste
  const [batchText, setBatchText] = useState('')
  const [batchMatchType, setBatchMatchType] = useState<OperationalUnitMatchType>('prefix')
  const [savingRules, setSavingRules] = useState(false)

  const invalidateAll = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['operational-units'] }),
      queryClient.invalidateQueries({ queryKey: ['occurrences'] }),
      queryClient.invalidateQueries({ queryKey: ['dashboards'] }),
      queryClient.invalidateQueries({ queryKey: ['functional-locations'] }),
    ])
    setTreeRefreshTick((t) => t + 1)
    window.dispatchEvent(new Event('atc:occurrence-updated'))
    window.dispatchEvent(new Event('atc:operational-units-changed'))
  }

  const loadUnits = async (preferredId?: string | null) => {
    setLoading(true)
    try {
      const list = await operationalUnitsApi.list()
      const sorted = [...list].sort(
        (a, b) => a.sort_order - b.sort_order || a.code.localeCompare(b.code)
      )
      setUnits(sorted)
      const targetId = preferredId ?? selectedUnitId
      if (targetId && sorted.some((u) => u.id === targetId)) {
        setSelectedUnitId(targetId)
      } else {
        setSelectedUnitId(sorted[0]?.id ?? null)
      }
    } catch {
      toast.error('Erro ao carregar unidades operacionais')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadUnits()
  }, [])

  const selectedUnit = useMemo(
    () => units.find((u) => u.id === selectedUnitId) ?? null,
    [units, selectedUnitId]
  )

  // Debounced live preview when typing a prefix rule
  useEffect(() => {
    const clean = normalizeFlPrefix(patternInput)
    if (attachTab !== 'prefix' || !clean || !selectedUnit) {
      setPreviewResult(null)
      return
    }
    const timer = setTimeout(async () => {
      setPreviewing(true)
      try {
        const res = await operationalUnitsApi.previewMatches({
          fl_pattern: clean,
          match_type: patternMatchType,
          exclude_unit_id: selectedUnit.id,
        })
        setPreviewResult(res)
      } catch {
        setPreviewResult(null)
      } finally {
        setPreviewing(false)
      }
    }, 300)
    return () => clearTimeout(timer)
  }, [attachTab, patternInput, patternMatchType, selectedUnit?.id])

  const openUnitModal = (unit: OperationalUnit | null) => {
    setEditingUnit(unit)
    if (unit) {
      setFormCode(unit.code)
      setFormName(unit.name)
      setFormDesc(unit.description || '')
      setFormColor(unit.color || '#0ea5e9')
      setFormOrder(unit.sort_order)
      setFormActive(unit.is_active)
    } else {
      setFormCode('')
      setFormName('')
      setFormDesc('')
      setFormColor(UNIT_COLORS[units.length % UNIT_COLORS.length])
      setFormOrder(units.length > 0 ? Math.max(...units.map((u) => u.sort_order)) + 10 : 10)
      setFormActive(true)
    }
    setUnitModalOpen(true)
  }

  const handleSaveUnit = async (e: React.FormEvent) => {
    e.preventDefault()
    const code = formCode.trim().toUpperCase()
    const name = formName.trim()
    if (!code || !name) {
      toast.error('Informe código e nome da unidade operacional')
      return
    }
    setSavingUnit(true)
    const payload: OperationalUnitInput = {
      code,
      name,
      description: formDesc.trim() || null,
      color: formColor,
      sort_order: Number.isFinite(formOrder) ? formOrder : 0,
      is_active: formActive,
    }
    try {
      if (editingUnit) {
        const updated = await operationalUnitsApi.update(editingUnit.id, payload)
        toast.success(`Unidade "${updated.code}" atualizada!`)
        setUnitModalOpen(false)
        await Promise.all([loadUnits(updated.id), invalidateAll()])
      } else {
        const created = await operationalUnitsApi.create(payload)
        toast.success(`Unidade "${created.code}" criada!`)
        setUnitModalOpen(false)
        await Promise.all([loadUnits(created.id), invalidateAll()])
      }
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao salvar unidade operacional')
    } finally {
      setSavingUnit(false)
    }
  }

  const handleDeleteUnit = async (unit: OperationalUnit) => {
    if (!confirm(`Excluir a unidade operacional "${unit.code} — ${unit.name}" e suas regras?`)) {
      return
    }
    try {
      await operationalUnitsApi.remove(unit.id)
      toast.success(`Unidade "${unit.code}" removida`)
      await Promise.all([loadUnits(null), invalidateAll()])
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao remover unidade')
    }
  }

  const handleMoveUnit = async (idx: number, dir: 'up' | 'down') => {
    const targetIdx = dir === 'up' ? idx - 1 : idx + 1
    if (targetIdx < 0 || targetIdx >= units.length) return
    const current = units[idx]
    const swapWith = units[targetIdx]
    const orderA = current.sort_order === swapWith.sort_order ? idx * 10 : current.sort_order
    const orderB = current.sort_order === swapWith.sort_order ? targetIdx * 10 : swapWith.sort_order
    try {
      await Promise.all([
        operationalUnitsApi.update(current.id, { sort_order: orderB }),
        operationalUnitsApi.update(swapWith.id, { sort_order: orderA }),
      ])
      await Promise.all([loadUnits(current.id), invalidateAll()])
    } catch {
      toast.error('Erro ao reordenar unidades')
    }
  }

  const handleSyncAll = async () => {
    setSyncing(true)
    try {
      const res = await operationalUnitsApi.sync()
      toast.success(
        res.message ||
          `Ocorrências sincronizadas (${res.updated_count} atualizada(s), ${res.assigned_count} vinculada(s))!`
      )
      await Promise.all([loadUnits(selectedUnitId), invalidateAll()])
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao sincronizar ocorrências')
    } finally {
      setSyncing(false)
    }
  }

  const handleAttachTreeSelection = async () => {
    const normalizedCodes = normalizeFlPrefixes(treeSelectedCodes)
    if (!selectedUnit || normalizedCodes.length === 0) return
    setSavingRules(true)
    try {
      await operationalUnitsApi.addRules(
        selectedUnit.id,
        normalizedCodes.map((code) => ({
          fl_pattern: code,
          match_type: treeMatchType,
          priority: treeMatchType === 'exact' ? 10 : 0,
        }))
      )
      toast.success(`${normalizedCodes.length} regra(s) vinculada(s) a ${selectedUnit.code}!`)
      setTreeSelectedCodes([])
      await Promise.all([loadUnits(selectedUnit.id), invalidateAll()])
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao vincular nós da árvore')
    } finally {
      setSavingRules(false)
    }
  }

  const handleAddPrefixRule = async (e: React.FormEvent) => {
    e.preventDefault()
    const normalizedPattern = normalizeFlPrefix(patternInput)
    if (!selectedUnit || !normalizedPattern) return
    setSavingRules(true)
    try {
      await operationalUnitsApi.addRules(selectedUnit.id, [
        {
          fl_pattern: normalizedPattern,
          match_type: patternMatchType,
          priority: patternMatchType === 'exact' ? 10 : 0,
          notes: patternNotes.trim() || null,
        },
      ])
      toast.success(`Regra "${normalizedPattern}" adicionada em ${selectedUnit.code}`)
      setPatternInput('')
      setPatternNotes('')
      setPreviewResult(null)
      await Promise.all([loadUnits(selectedUnit.id), invalidateAll()])
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao adicionar regra')
    } finally {
      setSavingRules(false)
    }
  }

  const handleAddBatchRules = async () => {
    if (!selectedUnit || !batchText.trim()) return
    const items = normalizeFlPrefixes(batchText.split(/[\r\n,;]+/))
    if (items.length === 0) return
    setSavingRules(true)
    try {
      await operationalUnitsApi.addRules(
        selectedUnit.id,
        items.map((pat) => ({
          fl_pattern: pat,
          match_type: batchMatchType,
          priority: batchMatchType === 'exact' ? 10 : 0,
        }))
      )
      toast.success(`${items.length} regra(s) vinculada(s) em ${selectedUnit.code}`)
      setBatchText('')
      await Promise.all([loadUnits(selectedUnit.id), invalidateAll()])
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao vincular lista em massa')
    } finally {
      setSavingRules(false)
    }
  }

  const handleDeleteRule = async (ruleId: string) => {
    if (!selectedUnit) return
    try {
      await operationalUnitsApi.deleteRule(ruleId)
      toast.success('Regra removida')
      await Promise.all([loadUnits(selectedUnit.id), invalidateAll()])
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao remover regra')
    }
  }

  return (
    <div className="space-y-4">
      {/* Top Banner */}
      <Card className="p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xs font-bold flex items-center gap-1.5 text-foreground">
            <Layers className="size-4 text-primary" />
            Unidades Operacionais / Áreas (Agrupamento Personalizado da Árvore SAP)
          </h2>
          <p className="text-[11px] text-muted-foreground mt-0.5">
            Combine sub-árvores e equipamentos específicos de qualquer ramo SAP em áreas reais da operação (ex: RH01, RH02, IRUT).
          </p>
        </div>

        {isAdmin && (
          <div className="flex items-center gap-2 flex-wrap">
            <Button
              type="button"
              size="xs"
              variant="outline"
              onClick={handleSyncAll}
              disabled={syncing || units.length === 0}
              className="gap-1.5"
            >
              <RefreshCw className={cn('size-3.5', syncing && 'animate-spin')} />
              Sincronizar Ocorrências
            </Button>
            <Button type="button" size="xs" onClick={() => openUnitModal(null)} className="gap-1">
              <Plus className="size-3.5" /> Nova Unidade
            </Button>
          </div>
        )}
      </Card>

      {/* Main 2-Column Workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        {/* Left Panel: Ordered Units List */}
        <Card className="lg:col-span-4 p-3 space-y-2.5">
          <div className="flex items-center justify-between border-b pb-2">
            <span className="text-xs font-semibold text-foreground">
              Unidades Cadastradas ({units.length})
            </span>
            <span className="text-[10px] text-muted-foreground">Ordem de exibição</span>
          </div>

          {loading ? (
            <div className="py-8 flex items-center justify-center text-xs text-muted-foreground gap-2">
              <Loader2 className="size-4 animate-spin" /> Carregando unidades...
            </div>
          ) : units.length === 0 ? (
            <div className="py-8 text-center text-xs text-muted-foreground space-y-2">
              <p>Nenhuma unidade operacional configurada ainda.</p>
              {isAdmin && (
                <Button type="button" size="xs" variant="outline" onClick={() => openUnitModal(null)}>
                  <Plus className="size-3 mr-1" /> Criar Primeira Unidade
                </Button>
              )}
            </div>
          ) : (
            <div className="space-y-1.5">
              {units.map((u, idx) => {
                const selected = u.id === selectedUnitId
                return (
                  <div
                    key={u.id}
                    onClick={() => setSelectedUnitId(u.id)}
                    className={cn(
                      'p-2.5 rounded-lg border cursor-pointer transition-all text-xs space-y-1.5',
                      selected
                        ? 'border-primary bg-primary/5 ring-1 ring-primary/30'
                        : 'bg-card hover:bg-muted/40 border-border/70'
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <span
                          className="size-3 rounded-full shrink-0 border border-black/15"
                          style={{ backgroundColor: u.color || '#0ea5e9' }}
                        />
                        <Badge
                          variant="outline"
                          className="font-mono text-[10px] font-bold px-1.5 py-0 h-4 shrink-0"
                        >
                          {u.code}
                        </Badge>
                        <span className="font-semibold text-foreground truncate">{u.name}</span>
                      </div>
                      {!u.is_active && (
                        <Badge variant="secondary" className="text-[9px] shrink-0">
                          Inativa
                        </Badge>
                      )}
                    </div>

                    <div className="flex items-center justify-between text-[10px] text-muted-foreground">
                      <div className="flex items-center gap-2 font-mono">
                        <span>{u.rules.length} regra(s)</span>
                        <span>•</span>
                        <span>{u.occurrence_count ?? 0} ocorr.</span>
                      </div>

                      {isAdmin && (
                        <div className="flex items-center gap-0.5" onClick={(e) => e.stopPropagation()}>
                          <button
                            type="button"
                            disabled={idx === 0}
                            onClick={() => handleMoveUnit(idx, 'up')}
                            className="p-1 rounded hover:bg-muted disabled:opacity-25 cursor-pointer"
                            title="Mover para cima"
                          >
                            <ArrowUp className="size-3" />
                          </button>
                          <button
                            type="button"
                            disabled={idx === units.length - 1}
                            onClick={() => handleMoveUnit(idx, 'down')}
                            className="p-1 rounded hover:bg-muted disabled:opacity-25 cursor-pointer"
                            title="Mover para baixo"
                          >
                            <ArrowDown className="size-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => openUnitModal(u)}
                            className="p-1 rounded hover:bg-muted text-muted-foreground hover:text-foreground cursor-pointer"
                            title="Editar unidade"
                          >
                            <Pencil className="size-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDeleteUnit(u)}
                            className="p-1 rounded hover:bg-destructive/10 text-muted-foreground hover:text-destructive cursor-pointer"
                            title="Excluir unidade"
                          >
                            <Trash2 className="size-3" />
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </Card>

        {/* Right Panel: Selected Unit Rules + Tree Attachment */}
        <Card className="lg:col-span-8 p-4 space-y-4">
          {!selectedUnit ? (
            <div className="py-12 text-center text-xs text-muted-foreground">
              Selecione ou crie uma Unidade Operacional à esquerda para gerenciar suas regras na árvore SAP.
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-3">
                <div className="flex items-center gap-2">
                  <span
                    className="size-3.5 rounded-full shrink-0"
                    style={{ backgroundColor: selectedUnit.color || '#0ea5e9' }}
                  />
                  <h3 className="text-sm font-bold text-foreground font-mono">
                    {selectedUnit.code}
                  </h3>
                  <span className="text-xs font-semibold text-foreground">— {selectedUnit.name}</span>
                </div>
                <Badge variant="outline" className="text-[11px] font-mono">
                  {selectedUnit.occurrence_count ?? 0} ocorrência(s) vinculada(s)
                </Badge>
              </div>

              {/* Active Rules List */}
              <div className="space-y-2">
                <span className="text-xs font-semibold text-foreground block">
                  Regras de Mapeamento Ativas ({selectedUnit.rules.length})
                </span>
                {selectedUnit.rules.length === 0 ? (
                  <p className="text-[11px] text-muted-foreground italic p-3 rounded border bg-muted/20">
                    Nenhuma regra vinculada. Use as opções abaixo para selecionar nós ou sub-árvores SAP.
                  </p>
                ) : (
                  <div className="flex flex-wrap gap-1.5">
                    {selectedUnit.rules.map((r) => (
                      <div
                        key={r.id}
                        className="inline-flex items-center gap-1.5 px-2 py-1 rounded-md border bg-muted/30 text-[11px]"
                      >
                        <span className="font-mono font-bold text-foreground">{r.fl_pattern}</span>
                        <Badge variant="secondary" className="text-[9px] px-1 py-0 h-4">
                          {r.match_type === 'exact' ? 'Exato' : 'Prefixo'}
                        </Badge>
                        {r.notes && (
                          <span className="text-muted-foreground text-[10px] truncate max-w-[140px]">
                            ({r.notes})
                          </span>
                        )}
                        {isAdmin && (
                          <button
                            type="button"
                            onClick={() => handleDeleteRule(r.id)}
                            className="text-muted-foreground hover:text-destructive ml-0.5 cursor-pointer"
                            title="Remover regra"
                          >
                            <Trash2 className="size-3" />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* 3 Easy Ways to Attach Rules (Admin) */}
              {isAdmin && (
                <div className="pt-3 border-t space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-foreground">
                      Vincular Locais / Sub-árvores SAP a {selectedUnit.code}
                    </span>
                    <div className="flex items-center gap-1 bg-muted/60 p-0.5 rounded-md">
                      <Button
                        type="button"
                        size="xs"
                        variant={attachTab === 'tree' ? 'default' : 'ghost'}
                        onClick={() => setAttachTab('tree')}
                        className="h-6 text-[11px] gap-1"
                      >
                        <FolderTree className="size-3" /> Navegar Árvore
                      </Button>
                      <Button
                        type="button"
                        size="xs"
                        variant={attachTab === 'prefix' ? 'default' : 'ghost'}
                        onClick={() => setAttachTab('prefix')}
                        className="h-6 text-[11px] gap-1"
                      >
                        <Search className="size-3" /> Regra / Prefixo
                      </Button>
                      <Button
                        type="button"
                        size="xs"
                        variant={attachTab === 'batch' ? 'default' : 'ghost'}
                        onClick={() => setAttachTab('batch')}
                        className="h-6 text-[11px] gap-1"
                      >
                        <ListPlus className="size-3" /> Colar Lista
                      </Button>
                    </div>
                  </div>

                  {/* Mode 1: Integrated Tree Browser */}
                  {attachTab === 'tree' && (
                    <div className="space-y-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2 p-2 rounded border bg-muted/20 text-xs">
                        <div className="flex items-center gap-2">
                          <span className="text-[11px] text-muted-foreground font-medium">
                            Tipo de correspondência:
                          </span>
                          <select
                            value={treeMatchType}
                            onChange={(e) => setTreeMatchType(e.target.value as OperationalUnitMatchType)}
                            className="h-7 rounded border bg-background px-2 text-[11px] font-medium"
                          >
                            <option value="prefix">Prefixo (nó + subcomponentes)</option>
                            <option value="exact">Exato (somente o nó selecionado)</option>
                          </select>
                        </div>

                        <Button
                          type="button"
                          size="xs"
                          disabled={treeSelectedCodes.length === 0 || savingRules}
                          onClick={handleAttachTreeSelection}
                          className="gap-1"
                        >
                          {savingRules ? (
                            <Loader2 className="size-3 animate-spin" />
                          ) : (
                            <Check className="size-3" />
                          )}
                          Vincular Selecionados ({treeSelectedCodes.length})
                        </Button>
                      </div>

                      <div className="border rounded-lg p-2.5 min-h-[280px] h-[360px] max-h-[55vh] bg-background overflow-hidden">
                        <FunctionalLocationTreeView
                          selectionMode="multiple"
                          selectedCodes={treeSelectedCodes}
                          onToggleCode={(code) =>
                            setTreeSelectedCodes((prev) =>
                              prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]
                            )
                          }
                          onSelectMultiple={setTreeSelectedCodes}
                          showRebuildAction={false}
                          refreshTick={treeRefreshTick}
                          compact
                        />
                      </div>
                    </div>
                  )}

                  {/* Mode 2: Prefix Input + Live Match/Conflict Preview */}
                  {attachTab === 'prefix' && (
                    <form onSubmit={handleAddPrefixRule} className="space-y-3 text-xs">
                      <div className="grid grid-cols-1 sm:grid-cols-12 gap-2">
                        <div className="sm:col-span-5">
                          <label className="text-[11px] font-medium block mb-1">
                            Padrão / Posição Funcional *
                          </label>
                          <Input
                            value={patternInput}
                            onChange={(e) => setPatternInput(e.target.value)}
                            placeholder="Ex: BT-ST-SLM1-01 ou BT-ST-COM0-CR-05-CA"
                            className="h-8 text-xs font-mono"
                          />
                        </div>
                        <div className="sm:col-span-3">
                          <label className="text-[11px] font-medium block mb-1">Tipo</label>
                          <select
                            value={patternMatchType}
                            onChange={(e) => setPatternMatchType(e.target.value as OperationalUnitMatchType)}
                            className="w-full h-8 rounded-md border bg-background px-2 text-xs"
                          >
                            <option value="prefix">Prefixo (inclui filhos)</option>
                            <option value="exact">Exato (somente este nó)</option>
                          </select>
                        </div>
                        <div className="sm:col-span-4">
                          <label className="text-[11px] font-medium block mb-1">Observação (opcional)</label>
                          <Input
                            value={patternNotes}
                            onChange={(e) => setPatternNotes(e.target.value)}
                            placeholder="Ex: Subestação dedicada RH1"
                            className="h-8 text-xs"
                          />
                        </div>
                      </div>

                      {(previewing || previewResult) && (
                        <div className="p-2.5 rounded-md border bg-muted/25 space-y-1.5 text-[11px]">
                          {previewing ? (
                            <span className="text-muted-foreground flex items-center gap-1.5">
                              <Loader2 className="size-3 animate-spin" /> Verificando ocorrências e conflitos...
                            </span>
                          ) : (
                            previewResult && (
                              <>
                                <div className="flex flex-wrap items-center gap-2">
                                  <span>
                                    Ocorrências atingidas:{' '}
                                    <strong className="font-mono text-primary">
                                      {previewResult.matched_occurrences}
                                    </strong>
                                  </span>
                                  {previewResult.sample_positions.length > 0 && (
                                    <span className="text-muted-foreground font-mono truncate">
                                      Ex: {previewResult.sample_positions.slice(0, 3).join(', ')}
                                    </span>
                                  )}
                                </div>

                                {previewResult.conflicts.length > 0 && (
                                  <div className="p-2 rounded border border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-200 space-y-1">
                                    <p className="font-semibold flex items-center gap-1">
                                      <AlertTriangle className="size-3.5 shrink-0" />
                                      Sobreposição detectada com outra(s) unidade(s):
                                    </p>
                                    {previewResult.conflicts.map((c, ci) => (
                                      <p key={ci} className="font-mono text-[10px]">
                                        • [{c.unit_code}] {c.unit_name} ({c.fl_pattern} — {c.match_type}
                                        {c.overlap_count ? `, ${c.overlap_count} sobreposição(ões)` : ''})
                                        {c.resolution_note ? ` — ${c.resolution_note}` : ''}
                                      </p>
                                    ))}
                                  </div>
                                )}
                              </>
                            )
                          )}
                        </div>
                      )}

                      <Button
                        type="submit"
                        size="xs"
                        disabled={!patternInput.trim() || savingRules}
                        className="gap-1"
                      >
                        {savingRules ? <Loader2 className="size-3 animate-spin" /> : <Plus className="size-3" />}
                        Adicionar Regra em {selectedUnit.code}
                      </Button>
                    </form>
                  )}

                  {/* Mode 3: Batch Paste */}
                  {attachTab === 'batch' && (
                    <div className="space-y-2.5 text-xs">
                      <Textarea
                        value={batchText}
                        onChange={(e) => setBatchText(e.target.value)}
                        placeholder={'Cole uma lista de prefixos ou tags SAP (um por linha ou separados por vírgula):\nBT-ST-SLM1-01\nBT-ST-COM0-CR-05-CA'}
                        className="min-h-[110px] font-mono text-[11px]"
                      />
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <select
                          value={batchMatchType}
                          onChange={(e) => setBatchMatchType(e.target.value as OperationalUnitMatchType)}
                          className="h-7 rounded border bg-background px-2 text-[11px]"
                        >
                          <option value="prefix">Todas como Prefixo</option>
                          <option value="exact">Todas como Exato</option>
                        </select>
                        <Button
                          type="button"
                          size="xs"
                          disabled={!batchText.trim() || savingRules}
                          onClick={handleAddBatchRules}
                          className="gap-1"
                        >
                          {savingRules ? <Loader2 className="size-3 animate-spin" /> : <Check className="size-3" />}
                          Vincular Lista
                        </Button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </Card>
      </div>

      {/* Create / Edit Operational Unit Modal */}
      <Dialog open={unitModalOpen} onOpenChange={setUnitModalOpen}>
        <DialogContent className="sm:max-w-md max-w-[95vw] max-h-[90vh] overflow-y-auto">
          <form onSubmit={handleSaveUnit} className="space-y-3">
            <DialogHeader>
              <DialogTitle className="text-sm font-semibold">
                {editingUnit ? `Editar Unidade ${editingUnit.code}` : 'Nova Unidade Operacional'}
              </DialogTitle>
              <DialogDescription className="text-xs">
                Defina código curto, nome amigável, cor e ordem de prioridade nos dashboards e relatórios.
              </DialogDescription>
            </DialogHeader>

            <div className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <label className="font-medium block mb-1">Código *</label>
                <Input
                  value={formCode}
                  onChange={(e) => setFormCode(e.target.value.toUpperCase())}
                  placeholder="Ex: RH01"
                  maxLength={32}
                  className="h-8 font-mono text-xs"
                  required
                />
              </div>
              <div>
                <label className="font-medium block mb-1">Ordem de Exibição</label>
                <Input
                  type="number"
                  value={formOrder}
                  onChange={(e) => setFormOrder(Number(e.target.value) || 0)}
                  className="h-8 font-mono text-xs"
                />
              </div>
            </div>

            <div className="text-xs">
              <label className="font-medium block mb-1">Nome da Área *</label>
              <Input
                value={formName}
                onChange={(e) => setFormName(e.target.value)}
                placeholder="Ex: Desgaseificador RH1"
                className="h-8 text-xs"
                required
              />
            </div>

            <div className="text-xs">
              <label className="font-medium block mb-1">Descrição (opcional)</label>
              <Input
                value={formDesc}
                onChange={(e) => setFormDesc(e.target.value)}
                placeholder="Ex: Inclui utilidades e painel dedicado COM0"
                className="h-8 text-xs"
              />
            </div>

            <div className="flex items-center justify-between gap-3 text-xs">
              <div className="space-y-1">
                <label className="font-medium block">Cor</label>
                <div className="flex items-center gap-1.5">
                  {UNIT_COLORS.map((hex) => (
                    <button
                      key={hex}
                      type="button"
                      onClick={() => setFormColor(hex)}
                      className={cn(
                        'size-5 rounded-full border cursor-pointer',
                        formColor === hex && 'ring-2 ring-primary ring-offset-1 scale-110'
                      )}
                      style={{ backgroundColor: hex }}
                    />
                  ))}
                </div>
              </div>

              <label className="flex items-center gap-1.5 cursor-pointer pt-3">
                <input
                  type="checkbox"
                  checked={formActive}
                  onChange={(e) => setFormActive(e.target.checked)}
                  className="size-3.5"
                />
                <span>Ativa</span>
              </label>
            </div>

            <DialogFooter>
              <Button type="button" variant="ghost" size="sm" onClick={() => setUnitModalOpen(false)}>
                Cancelar
              </Button>
              <Button type="submit" size="sm" disabled={savingUnit || !formCode.trim() || !formName.trim()}>
                {savingUnit ? <Loader2 className="size-3.5 animate-spin mr-1.5" /> : null}
                {editingUnit ? 'Salvar Alterações' : 'Criar Unidade'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
