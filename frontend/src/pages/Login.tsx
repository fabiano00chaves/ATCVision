import React, { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { useAuth } from '@/context/AuthContext'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { AlertCircle, ArrowRight, Eye, EyeOff, Loader2, Lock, Mail, PlayCircle, ShieldCheck } from 'lucide-react'
import { toast } from 'sonner'

export function Login() {
  const { user, login, refresh } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showManual, setShowManual] = useState(false)

  useEffect(() => {
    if (user) {
      navigate('/', { replace: true })
    }
  }, [user, navigate])

  const handleDirectAccess = async () => {
    setLoading(true)
    setError(null)
    try {
      await refresh()
      navigate('/', { replace: true })
    } catch (err: any) {
      setError('Acesso direto indisponível. Utilize as credenciais abaixo.')
      setShowManual(true)
    } finally {
      setLoading(false)
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!email || !password) return
    setError(null)
    setLoading(true)
    try {
      await login(email, password)
      toast.success('Autenticado com sucesso!')
      navigate('/')
    } catch (err: any) {
      setError(err.message || 'Falha na autenticação. Verifique suas credenciais.')
    } finally {
      setLoading(false)
    }
  }

  const handleReplayBanner = () => {
    window.dispatchEvent(new CustomEvent('atc:replay-entry-banner'))
  }

  return (
    <div className="relative min-h-screen w-full overflow-hidden bg-[#0e151d] text-foreground flex items-center justify-center p-4 lg:p-8">
      {/* Subtle ambient background from the official entry banner */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-cover bg-center opacity-20 blur-sm scale-105"
        style={{ backgroundImage: "url('/media/entry-banner.jpg')" }}
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-gradient-to-br from-[#0b1017]/95 via-[#0e151d]/90 to-[#141c26]/95"
      />

      <div className="relative z-10 w-full max-w-5xl grid grid-cols-1 lg:grid-cols-12 gap-6 items-center">
        {/* Left Showcase Panel (Desktop) */}
        <div className="hidden lg:flex lg:col-span-7 flex-col gap-4 pr-2">
          <div className="relative overflow-hidden rounded-2xl border border-white/10 bg-[#111820] shadow-2xl">
            <img
              src="/media/entry-banner.jpg"
              alt="ATC Vision — Refino Secundário do Aço"
              className="w-full aspect-video object-cover"
            />
            <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 via-black/40 to-transparent p-5 flex items-end justify-between gap-4">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wider text-amber-400">
                  Aciaria • Refino Secundário (RH)
                </p>
                <p className="text-sm text-slate-200 mt-0.5">
                  Auditoria Visual e Gestão de Confiabilidade SAP PM
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleReplayBanner}
                className="shrink-0 border-white/20 bg-black/50 text-slate-100 hover:bg-white/10 hover:text-white backdrop-blur-md"
              >
                <PlayCircle className="size-3.5 mr-1.5 text-amber-400" />
                Ver vídeo (8s)
              </Button>
            </div>
          </div>
        </div>

        {/* Right Authentication Panel */}
        <div className="w-full max-w-sm mx-auto lg:col-span-5 space-y-4">
          <div className="text-center space-y-1">
            <div className="inline-flex size-12 rounded-xl bg-amber-600 items-center justify-center text-white font-mono font-bold text-lg shadow-lg shadow-amber-950/50 mb-2">
              ATC
            </div>
            <h1 className="text-xl font-bold tracking-tight text-white">ATC Vision</h1>
            <p className="text-xs text-slate-400">
              Auditoria Visual e Gestão de Confiabilidade SAP PM
            </p>
          </div>

          <Card className="shadow-2xl border-white/10 bg-card/95 backdrop-blur-md">
            <CardHeader className="pb-3 text-center">
              <div className="mx-auto size-8 rounded-full bg-emerald-500/10 text-emerald-500 flex items-center justify-center mb-1">
                <ShieldCheck className="size-4" />
              </div>
              <CardTitle className="text-sm font-semibold">Autenticação Integrada</CardTitle>
              <CardDescription className="text-xs">
                Acesso protegido e autenticado via Cloudflare Zero Trust
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {error && (
                <div className="p-2 rounded bg-red-50 dark:bg-red-950/50 border border-red-300 dark:border-red-900 text-red-600 dark:text-red-300 text-xs flex items-center gap-2">
                  <AlertCircle className="size-4 shrink-0" />
                  <span>{error}</span>
                </div>
              )}

              <Button
                type="button"
                className="w-full bg-amber-600 hover:bg-amber-700 text-white font-medium"
                size="sm"
                disabled={loading}
                onClick={handleDirectAccess}
              >
                {loading ? (
                  <>
                    <Loader2 className="size-3.5 animate-spin mr-1.5" />
                    Conectando...
                  </>
                ) : (
                  <>
                    Acessar ATC Vision
                    <ArrowRight className="size-3.5 ml-1.5" />
                  </>
                )}
              </Button>

              <div className="flex items-center justify-center gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setShowManual(!showManual)}
                  className="text-[11px] text-muted-foreground hover:text-foreground underline underline-offset-2 transition-colors"
                >
                  {showManual ? 'Ocultar login manual' : 'Entrar com senha local'}
                </button>
                <span className="text-border lg:hidden">•</span>
                <button
                  type="button"
                  onClick={handleReplayBanner}
                  className="text-[11px] text-amber-400/90 hover:text-amber-300 underline underline-offset-2 transition-colors lg:hidden"
                >
                  Rever banner (8s)
                </button>
              </div>

              {showManual && (
                <form onSubmit={handleSubmit} className="space-y-3 pt-2 border-t border-border/60">
                  <div className="space-y-1">
                    <label className="text-[11px] font-medium text-muted-foreground">E-mail</label>
                    <div className="relative">
                      <Mail className="absolute left-2.5 top-2 size-3.5 text-muted-foreground" />
                      <Input
                        type="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        placeholder="admin@vision.fk.adm.br"
                        required
                        className="pl-8 text-xs h-8"
                      />
                    </div>
                  </div>

                  <div className="space-y-1">
                    <label className="text-[11px] font-medium text-muted-foreground">Senha</label>
                    <div className="relative">
                      <Lock className="absolute left-2.5 top-2 size-3.5 text-muted-foreground" />
                      <Input
                        type={showPassword ? 'text' : 'password'}
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder="••••••••"
                        required
                        className="pl-8 pr-8 text-xs h-8"
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword(!showPassword)}
                        className="absolute right-2.5 top-2 text-muted-foreground hover:text-foreground"
                      >
                        {showPassword ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                      </button>
                    </div>
                  </div>

                  <Button type="submit" variant="secondary" className="w-full mt-2" size="sm" disabled={loading}>
                    Entrar com Senha
                  </Button>
                </form>
              )}
            </CardContent>
          </Card>

          <p className="text-center text-[10px] text-slate-400 font-mono">
            ArcelorMittal Tubarão • Aciaria / Refino Secundário
          </p>
        </div>
      </div>
    </div>
  )
}
