import React, { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowRight, Play, ShieldCheck, Volume2, VolumeX } from 'lucide-react'
import { Button } from '@/components/ui/button'

const BANNER_DURATION_MS = 8000
const FADE_OUT_MS = 450

interface EntryBannerProps {
  onComplete: () => void
}

export function EntryBanner({ onComplete }: EntryBannerProps) {
  const [remainingMs, setRemainingMs] = useState(BANNER_DURATION_MS)
  const [closing, setClosing] = useState(false)
  const [videoFailed, setVideoFailed] = useState(false)
  const [muted, setMuted] = useState(true)
  const [prefersReducedMotion, setPrefersReducedMotion] = useState(false)

  const videoRef = useRef<HTMLVideoElement | null>(null)
  const closedRef = useRef(false)

  const dismiss = useCallback(() => {
    if (closedRef.current) return
    closedRef.current = true
    setClosing(true)
    window.setTimeout(() => {
      onComplete()
    }, FADE_OUT_MS)
  }, [onComplete])

  useEffect(() => {
    const mediaQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
    setPrefersReducedMotion(mediaQuery.matches)
    const onChange = (e: MediaQueryListEvent) => setPrefersReducedMotion(e.matches)
    mediaQuery.addEventListener('change', onChange)
    return () => mediaQuery.removeEventListener('change', onChange)
  }, [])

  useEffect(() => {
    const start = performance.now()
    let rafId = 0

    const tick = (now: number) => {
      const elapsed = now - start
      const nextRemaining = Math.max(0, BANNER_DURATION_MS - elapsed)
      setRemainingMs(nextRemaining)

      if (nextRemaining <= 0) {
        dismiss()
        return
      }
      rafId = window.requestAnimationFrame(tick)
    }

    rafId = window.requestAnimationFrame(tick)
    return () => window.cancelAnimationFrame(rafId)
  }, [dismiss])

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' || e.key === 'Enter' || e.key === ' ') {
        e.preventDefault()
        dismiss()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [dismiss])

  const toggleMute = () => {
    const next = !muted
    setMuted(next)
    if (videoRef.current) {
      videoRef.current.muted = next
    }
  }

  const progressPct = Math.min(100, Math.max(0, ((BANNER_DURATION_MS - remainingMs) / BANNER_DURATION_MS) * 100))
  const secondsLeft = Math.ceil(remainingMs / 1000)

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Apresentação de entrada do sistema ATC Vision"
      className={`fixed inset-0 z-50 flex flex-col justify-between overflow-hidden bg-[#0e151d] text-slate-100 transition-opacity duration-500 ${
        closing ? 'opacity-0 pointer-events-none' : 'opacity-100'
      }`}
    >
      {/* Ambient radial backdrop matching the banner palette */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_center,rgba(245,158,11,0.08)_0%,rgba(14,21,29,0.92)_65%,#090e14_100%)]"
      />

      {/* Main 16:9 media stage */}
      <div className="relative flex flex-1 items-center justify-center px-4 py-14 sm:px-8 sm:py-16">
        <div className="relative flex h-full max-h-[82vh] w-full max-w-7xl items-center justify-center overflow-hidden rounded-2xl border border-white/10 bg-[#111820] shadow-[0_25px_80px_-15px_rgba(0,0,0,0.85)]">
          {!videoFailed && !prefersReducedMotion ? (
            <video
              ref={videoRef}
              src="/media/entry-banner.mp4"
              poster="/media/entry-banner.jpg"
              autoPlay
              muted={muted}
              playsInline
              preload="auto"
              onError={() => setVideoFailed(true)}
              className="h-full w-full object-contain"
            />
          ) : (
            <img
              src="/media/entry-banner.jpg"
              alt="ATC Vision — Refino Secundário do Aço"
              className="h-full w-full object-contain"
            />
          )}

          {/* Subtle top & bottom inner vignette for legibility of floating controls */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/45 via-transparent to-black/30"
          />
        </div>
      </div>

      {/* Top floating header */}
      <header className="pointer-events-none absolute inset-x-0 top-0 z-10 flex items-center justify-between px-5 py-4 sm:px-8">
        <div className="pointer-events-auto inline-flex items-center gap-2.5 rounded-full border border-white/10 bg-black/45 px-3.5 py-1.5 backdrop-blur-md">
          <span className="relative flex size-2">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
            <span className="relative inline-flex size-2 rounded-full bg-emerald-500" />
          </span>
          <ShieldCheck className="size-3.5 text-amber-400" />
          <span className="text-[11px] font-medium tracking-wide text-slate-200">
            ArcelorMittal Tubarão • Aciaria / Refino Secundário
          </span>
        </div>

        <div className="pointer-events-auto flex items-center gap-2">
          {!videoFailed && !prefersReducedMotion && (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={toggleMute}
              aria-label={muted ? 'Ativar áudio' : 'Silenciar áudio'}
              className="size-8 rounded-full border border-white/10 bg-black/45 text-slate-200 hover:bg-white/10 hover:text-white backdrop-blur-md"
            >
              {muted ? <VolumeX className="size-3.5" /> : <Volume2 className="size-3.5" />}
            </Button>
          )}

          <Button
            type="button"
            size="sm"
            onClick={dismiss}
            className="rounded-full border border-amber-500/40 bg-amber-600/90 px-4 text-xs font-medium text-white shadow-lg shadow-amber-950/40 backdrop-blur-md hover:bg-amber-500"
          >
            Acessar Sistema
            <ArrowRight className="ml-1.5 size-3.5" />
          </Button>
        </div>
      </header>

      {/* Bottom status bar + 8-second progress indicator */}
      <footer className="relative z-10 border-t border-white/10 bg-black/55 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-5 py-3 sm:px-8">
          <div className="flex items-center gap-2.5 text-xs text-slate-300">
            <Play className="size-3.5 fill-amber-400 text-amber-400" />
            <span className="font-medium text-white">ATC Vision</span>
            <span className="hidden text-slate-400 sm:inline">
              • Auditoria Visual e Gestão de Confiabilidade SAP PM
            </span>
          </div>

          <div className="flex items-center gap-3">
            <span className="font-mono text-[11px] text-slate-300">
              Entrada automática em <strong className="text-amber-400">{secondsLeft}s</strong>
            </span>
            <button
              type="button"
              onClick={dismiss}
              className="text-[11px] font-medium text-slate-400 underline underline-offset-2 transition-colors hover:text-white"
            >
              Pular (Esc)
            </button>
          </div>
        </div>

        {/* Continuous 8s progress bar */}
        <div className="h-1 w-full bg-white/10">
          <div
            className="h-full bg-gradient-to-r from-amber-600 via-amber-400 to-orange-400 transition-none"
            style={{ width: `${progressPct}%` }}
          />
        </div>
      </footer>
    </div>
  )
}
