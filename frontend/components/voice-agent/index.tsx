'use client'

import { useState, useEffect, useCallback, useRef } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { Mic, X, Loader2, Zap, Volume2 } from 'lucide-react'
import { useRouter, usePathname } from 'next/navigation'
import Vapi from '@vapi-ai/web'
import { getAssistantOverrides } from './config'

// ─── Types ────────────────────────────────────────────────────────────────────

type AgentState = 'idle' | 'open' | 'loading' | 'active' | 'minimized'
type SpeechMode  = 'listening' | 'speaking'

// ─── Constants ────────────────────────────────────────────────────────────────

const BAR_COUNT = 36

const STATE_CONFIG = {
  idle:      { glow: 'rgba(16,185,129,0.35)', ring: '#10b981', label: 'ERA Voice'    },
  open:      { glow: 'rgba(16,185,129,0.25)', ring: '#10b981', label: 'Tap to start' },
  loading:   { glow: 'rgba(139,92,246,0.55)', ring: '#8b5cf6', label: 'Connecting…'  },
  active:    { glow: 'rgba(34,211,238,0.45)', ring: '#22d3ee', label: 'Live'         },
  minimized: { glow: 'rgba(34,211,238,0.20)', ring: '#22d3ee', label: 'Ending…'      },
} as const

const CONNECT_TIMEOUT_MS = 20_000

// ─── Bar helpers ──────────────────────────────────────────────────────────────

function idleBars(t: number): number[] {
  return Array.from({ length: BAR_COUNT }, (_, i) => {
    const phase = i * (Math.PI / (BAR_COUNT / 2))
    return Math.abs(Math.sin(t * 1.2 + phase)) * 8 + 4
  })
}

function activeBars(t: number, vol: number): number[] {
  const center = BAR_COUNT / 2
  return Array.from({ length: BAR_COUNT }, (_, i) => {
    const dist     = Math.abs(i - center) / center
    const envelope = (1 - dist * 0.5) * 42 * vol
    const wave     = Math.sin(t * 3.5 + i * 0.55) * 10 * vol
    return Math.max(4, envelope + wave + 4)
  })
}

// ─── Vapi Singleton ───────────────────────────────────────────────────────────

let vapiInstance: Vapi | null = null

function getVapi(): Vapi | null {
  if (typeof window === 'undefined') return null
  if (!vapiInstance) {
    const key = process.env.NEXT_PUBLIC_VAPI_PUBLIC_KEY
    if (!key) {
      console.error('[VoiceAgent] NEXT_PUBLIC_VAPI_PUBLIC_KEY not set in .env.local')
      return null
    }
    vapiInstance = new Vapi(key)
  }
  return vapiInstance
}

// ─── Component ────────────────────────────────────────────────────────────────

export function VoiceAgent() {
  const router   = useRouter()
  const pathname = usePathname()

  const [state, setState]           = useState<AgentState>('idle')
  const [speechMode, setSpeechMode] = useState<SpeechMode>('listening')
  const [bars, setBars]             = useState<number[]>(Array(BAR_COUNT).fill(4))
  const [volumeLevel, setVolumeLevel] = useState(0)
  const [error, setError]           = useState('')
  const [userText, setUserText]     = useState('')   // live user transcript
  const [aiText, setAiText]         = useState('')   // AI final response text

  const timeoutRef     = useRef<ReturnType<typeof setTimeout> | null>(null)
  const navEndTimerRef   = useRef<NodeJS.Timeout | null>(null)
  
  // ── Local Memory State ──
  const transcriptsRef   = useRef<string[]>([])
  const volumeRef      = useRef(0)

  // Keep volumeRef in sync so animation loop can read it without closure stale-ness
  useEffect(() => { volumeRef.current = volumeLevel }, [volumeLevel])

  // ── Connection timeout guard ─────────────────────────────────────────────────

  const clearConnectTimeout = useCallback(() => {
    if (timeoutRef.current) clearTimeout(timeoutRef.current)
    timeoutRef.current = null
  }, [])

  const startConnectTimeout = useCallback(() => {
    clearConnectTimeout()
    timeoutRef.current = setTimeout(() => {
      // If still loading after timeout, something went wrong
      setState(prev => {
        if (prev === 'loading') {
          getVapi()?.stop()
          setError('Could not connect — mic blocked or voice provider unavailable. Check mic permissions and that MiniMax is configured in your Vapi dashboard.')
          return 'open'
        }
        return prev
      })
    }, CONNECT_TIMEOUT_MS)
  }, [clearConnectTimeout])

  // ── Bar animation loop ───────────────────────────────────────────────────────

  useEffect(() => {
    if (state === 'idle' || state === 'minimized') {
      setBars(Array(BAR_COUNT).fill(4))
      return
    }

    let frame: number
    const animate = () => {
      const t = performance.now() / 1000
      if (state === 'open' || state === 'loading') {
        setBars(idleBars(t))
      } else if (state === 'active') {
        setBars(activeBars(t, volumeRef.current))
      }
      frame = requestAnimationFrame(animate)
    }
    frame = requestAnimationFrame(animate)
    return () => cancelAnimationFrame(frame)
  }, [state])

  // ── Vapi event listeners ─────────────────────────────────────────────────────

  useEffect(() => {
    const vapi = getVapi()
    if (!vapi) return

    const onCallStart = () => {
      clearConnectTimeout()
      setState('active')
      setSpeechMode('listening')
      setError('')
      setUserText('')
      setAiText('')
    }

    const onCallEnd = () => {
      clearConnectTimeout()
      // ── Local Memory System ────────────────────────────────────────────────
      // Save collected user queries to localStorage for persistent context
      if (transcriptsRef.current.length > 0) {
        try {
          const existing = JSON.parse(localStorage.getItem('era_voice_memory') || '[]') as string[]
          // Keep only the last 15 interactions to avoid overloading the context window
          const updated = [...existing, ...transcriptsRef.current].slice(-15)
          localStorage.setItem('era_voice_memory', JSON.stringify(updated))
        } catch (e) {
          console.error('Failed to save memory:', e)
        }
      }
      transcriptsRef.current = [] // reset for next call

      // If we minimized due to navigation, go straight to idle (no re-open)
      setState(prev => prev === 'minimized' ? 'idle' : 'open')
      setVolumeLevel(0)
      setSpeechMode('listening')
      setAiText('')
      setUserText('')
    }

    // AI started speaking → switch label to "Speaking"
    const onSpeechStart = () => setSpeechMode('speaking')

    // AI stopped speaking → switch label back to "Listening"
    const onSpeechEnd = () => setSpeechMode('listening')

    const onVolume = (vol: number) => {
      // Smooth the incoming volume (0–1 from Vapi)
      setVolumeLevel(v => v * 0.35 + vol * 0.65)
    }

    const onError = (e: unknown) => {
      clearConnectTimeout()
      console.error('[VoiceAgent] Vapi error:', e)

      let msg = 'Connection failed. Please try again.'
      if (e && typeof e === 'object') {
        const err = e as Record<string, unknown>
        if (typeof err.message === 'string') msg = err.message
        else if (err.error && typeof err.error === 'object') {
          const inner = err.error as Record<string, unknown>
          if (typeof inner.message === 'string') msg = inner.message
          else if (inner.message && typeof inner.message === 'object') {
            const m = inner.message as Record<string, unknown>
            if (typeof m.msg === 'string') msg = m.msg
          }
        }
      }

      setError(msg)
      setState('open')
    }

    const onMessage = (message: Record<string, unknown>) => {
      // ── Live transcripts ──────────────────────────────────────────────────
      if (message.type === 'transcript') {
        const role       = message.role as string
        const transcript = message.transcript as string
        const isFinal    = message.transcriptType === 'final'

        if (role === 'user') {
          setUserText(transcript)
          if (isFinal && transcript.trim()) {
            transcriptsRef.current.push(transcript.trim())
          }
        } else if (role === 'assistant' && isFinal) {
          setAiText(transcript)
        }
        return
      }

      // ── Client-side tool calls ────────────────────────────────────────────
      // VAPI v2.x emits 'tool-calls'; legacy SDK emits 'function-call'
      if (message.type === 'tool-calls' || message.type === 'function-call') {

        // Normalise to a single tool call object
        let toolCallId   = ''
        let toolName     = ''
        let toolArgs: Record<string, unknown> = {}

        if (message.type === 'tool-calls') {
          const list = message.toolCallList as Array<Record<string, unknown>>
          const tc   = list?.[0]
          if (!tc) return
          toolCallId = tc.id as string
          const fn   = tc.function as Record<string, unknown>
          toolName   = fn?.name as string
          const raw  = fn?.arguments
          toolArgs   = typeof raw === 'string' ? JSON.parse(raw) : (raw as Record<string, unknown>)
        } else {
          // legacy function-call shape
          const fc = message.functionCall as Record<string, unknown>
          toolCallId = (fc?.id ?? fc?.toolCallId ?? '') as string
          toolName   = fc?.name as string
          const raw  = fc?.parameters
          toolArgs   = typeof raw === 'string' ? JSON.parse(raw) : (raw as Record<string, unknown>)
        }

        if (toolName !== 'navigate') return

        const path = toolArgs?.path as string
        if (!path) {
          // Respond with failure so VAPI is not left hanging
          vapi.send({
            type: 'add-message',
            message: { role: 'tool', tool_call_id: toolCallId, name: 'navigate', content: 'Error: no path provided.' },
          } as any)
          return
        }

        // Minimize immediately so the user sees the destination page unobstructed
        setState('minimized')

        // Execute navigation
        console.log('[VoiceAgent] navigate →', path)
        router.push(path)

        // Respond to Vapi so the LLM can say a brief goodbye (don't leave it hanging)
        vapi.send({
          type: 'add-message',
          message: {
            role: 'tool',
            tool_call_id: toolCallId,
            name: 'navigate',
            content: `Navigated to ${path} successfully.`,
          },
        } as any)

        // Auto-end session after ERA finishes its goodbye (~10 s) to reduce costs
        if (navEndTimerRef.current) clearTimeout(navEndTimerRef.current)
        navEndTimerRef.current = setTimeout(() => {
          vapi.stop()
          navEndTimerRef.current = null
        }, 10000)
      }
    }

    vapi.on('call-start',   onCallStart)
    vapi.on('call-end',     onCallEnd)
    vapi.on('speech-start', onSpeechStart)
    vapi.on('speech-end',   onSpeechEnd)
    vapi.on('volume-level', onVolume)
    vapi.on('error',        onError)
    vapi.on('message',      onMessage as Parameters<typeof vapi.on>[1])

    return () => {
      vapi.off('call-start',   onCallStart)
      vapi.off('call-end',     onCallEnd)
      vapi.off('speech-start', onSpeechStart)
      vapi.off('speech-end',   onSpeechEnd)
      vapi.off('volume-level', onVolume)
      vapi.off('error',        onError)
      vapi.off('message',      onMessage as Parameters<typeof vapi.off>[1])
    }
  }, [router, clearConnectTimeout])

  // ── Start / stop call ────────────────────────────────────────────────────────

  const toggleCall = useCallback(async () => {
    const vapi = getVapi()
    if (!vapi) {
      setError('Voice agent is not configured. Missing Vapi Public Key.')
      return
    }

    const assistantId = process.env.NEXT_PUBLIC_VAPI_ASSISTANT_ID
    if (!assistantId) {
      setError('Voice agent is not configured. Set NEXT_PUBLIC_VAPI_ASSISTANT_ID in .env.local.')
      return
    }

    // Stop if already running
    if (state === 'active' || state === 'loading') {
      clearConnectTimeout()
      vapi.stop()
      setState('open')
      return
    }

    setError('')
    setUserText('')
    setAiText('')
    setState('loading')
    startConnectTimeout()

    try {
      // Connects to your dashboard Assistant, but overrides the prompt and injects the navigate tool!
      await vapi.start(assistantId, getAssistantOverrides(pathname) as Parameters<typeof vapi.start>[1])
    } catch (err: unknown) {
      clearConnectTimeout()
      console.error('[VoiceAgent] start() threw:', err)
      setError('Could not start the voice session. Please try again.')
      setState('open')
    }
  }, [state, pathname, clearConnectTimeout, startConnectTimeout])

  // ── Open / close overlay ─────────────────────────────────────────────────────

  const handleOpen = useCallback(() => {
    setError('')
    setState('open')
  }, [])

  const handleClose = useCallback(() => {
    clearConnectTimeout()
    if (navEndTimerRef.current) {
      clearTimeout(navEndTimerRef.current)
      navEndTimerRef.current = null
    }
    const vapi = getVapi()
    if (vapi && (state === 'active' || state === 'loading' || state === 'minimized')) vapi.stop()
    setState('idle')
    setError('')
    setUserText('')
    setAiText('')
    setVolumeLevel(0)
  }, [state, clearConnectTimeout])

  // ── Cleanup on unmount ───────────────────────────────────────────────────────

  useEffect(() => {
    return () => {
      clearConnectTimeout()
      if (navEndTimerRef.current) clearTimeout(navEndTimerRef.current)
      getVapi()?.stop()
    }
  }, [clearConnectTimeout])

  // ─── Derived ─────────────────────────────────────────────────────────────────

  const cfg = STATE_CONFIG[state]

  // Dynamic label shown inside the modal
  const statusLabel =
    state === 'active'
      ? speechMode === 'speaking' ? 'ERA Speaking' : 'Listening…'
      : cfg.label

  const statusColor =
    state === 'active' && speechMode === 'speaking'
      ? '#22d3ee'
      : cfg.ring

  // ─── Render ──────────────────────────────────────────────────────────────────

  return (
    <>
      {/* ── Floating Action Button ─────────────────────────────────────────── */}
      <AnimatePresence>
        {state === 'idle' && (
          <motion.button
            key="fab"
            initial={{ scale: 0, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0, opacity: 0 }}
            transition={{ type: 'spring', stiffness: 400, damping: 25 }}
            onClick={handleOpen}
            aria-label="Open ERA Voice Assistant"
            className="fixed bottom-6 right-6 z-50 flex items-center justify-center w-14 h-14 rounded-full cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400"
            style={{
              background: 'rgba(10,16,18,0.88)',
              border: '1px solid rgba(16,185,129,0.5)',
              backdropFilter: 'blur(16px)',
              boxShadow: '0 8px 32px rgba(0,0,0,0.4)',
            }}
            whileHover={{ scale: 1.08 }}
            whileTap={{ scale: 0.94 }}
          >
            {[1, 2, 3].map(i => (
              <motion.span
                key={i}
                className="absolute inset-0 rounded-full"
                style={{ border: '1.5px solid rgba(16,185,129,0.35)' }}
                animate={{ scale: [1, 1.6 + i * 0.2], opacity: [0.6, 0] }}
                transition={{ duration: 2.4, repeat: Infinity, delay: i * 0.6, ease: 'easeOut' }}
              />
            ))}
            <Mic className="w-5 h-5 text-emerald-400 relative z-10" />
          </motion.button>
        )}
      </AnimatePresence>

      {/* ── Minimized pill (shown briefly after navigation while session ends) ── */}
      <AnimatePresence>
        {state === 'minimized' && (
          <motion.button
            key="minimized-pill"
            initial={{ scale: 0, opacity: 0, y: 8 }}
            animate={{ scale: 1, opacity: 1, y: 0 }}
            exit={{ scale: 0, opacity: 0, y: 8 }}
            transition={{ type: 'spring', stiffness: 420, damping: 28 }}
            onClick={handleClose}
            aria-label="Dismiss ERA Voice Agent"
            className="fixed bottom-6 right-6 z-50 flex items-center gap-2 px-3 py-2 rounded-full cursor-pointer focus:outline-none"
            style={{
              background: 'rgba(10,16,18,0.90)',
              border: '1px solid rgba(34,211,238,0.40)',
              backdropFilter: 'blur(16px)',
              boxShadow: '0 4px 20px rgba(34,211,238,0.15)',
            }}
          >
            <motion.span
              className="w-2 h-2 rounded-full"
              style={{ background: '#22d3ee' }}
              animate={{ opacity: [1, 0.25, 1] }}
              transition={{ duration: 1.1, repeat: Infinity, ease: 'easeInOut' }}
            />
            <span className="text-[11px] font-semibold tracking-wider text-cyan-400 uppercase">
              ERA · Ending
            </span>
          </motion.button>
        )}
      </AnimatePresence>

      {/* ── Overlay ────────────────────────────────────────────────────────── */}
      <AnimatePresence>
        {(state === 'open' || state === 'loading' || state === 'active') && (
          <motion.div
            key="overlay"
            className="fixed inset-0 z-[100] flex items-end sm:items-center justify-center p-4"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.22 }}
          >
            {/* Backdrop */}
            <motion.div
              className="absolute inset-0 bg-black/72"
              style={{ backdropFilter: 'blur(14px)' }}
              onClick={handleClose}
            />

            {/* Panel */}
            <motion.div
              className="relative w-full max-w-md overflow-hidden rounded-3xl"
              initial={{ y: 64, scale: 0.96, opacity: 0 }}
              animate={{ y: 0,   scale: 1,    opacity: 1 }}
              exit={{    y: 64,  scale: 0.96, opacity: 0 }}
              transition={{ type: 'spring', stiffness: 360, damping: 32 }}
              style={{
                background: 'rgba(8,14,16,0.93)',
                border: `1px solid ${cfg.ring}28`,
                backdropFilter: 'blur(28px)',
                boxShadow: `0 0 64px ${cfg.glow}, 0 48px 80px rgba(0,0,0,0.65)`,
                transition: 'border-color 0.5s ease, box-shadow 0.5s ease',
              }}
            >
              {/* Radial gradient header wash */}
              <div
                className="absolute inset-0 pointer-events-none"
                style={{
                  background: `radial-gradient(ellipse at 50% 0%, ${cfg.glow} 0%, transparent 62%)`,
                  transition: 'background 0.6s ease',
                }}
              />

              <div className="relative z-10 flex flex-col items-center px-8 pt-7 pb-8 gap-5">

                {/* ── Header ──────────────────────────────────────────────── */}
                <div className="flex w-full items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Zap className="w-4 h-4 text-emerald-400" />
                    <span className="text-xs font-semibold tracking-widest text-emerald-400 uppercase">
                      ERA Voice Agent
                    </span>
                  </div>
                  <button
                    onClick={handleClose}
                    className="flex items-center justify-center w-7 h-7 rounded-full text-white/40 hover:text-white/80 hover:bg-white/10 transition-colors"
                    aria-label="Close voice agent"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>

                {/* ── Orb ─────────────────────────────────────────────────── */}
                <div
                  className="relative flex items-center justify-center my-1"
                  style={{ width: 180, height: 180 }}
                >
                  {/* Atmospheric glow */}
                  <motion.div
                    className="absolute rounded-full pointer-events-none"
                    style={{
                      width: 180, height: 180,
                      background: `radial-gradient(circle, ${cfg.glow} 0%, transparent 70%)`,
                    }}
                    animate={{
                      scale:   state === 'active' ? 1 + volumeLevel * 0.28 : 1,
                      opacity: state === 'active' ? 0.55 + volumeLevel * 0.45 : 0.4,
                    }}
                    transition={{ duration: 0.08 }}
                  />

                  {/* Ring 3 */}
                  <motion.div
                    className="absolute rounded-full pointer-events-none"
                    style={{ width: 148, height: 148, border: `1px solid ${cfg.ring}55` }}
                    animate={{ scale: state === 'active' ? 1 + volumeLevel * 0.14 : 1 }}
                    transition={{ duration: 0.08 }}
                  />

                  {/* Ring 2 */}
                  <motion.div
                    className="absolute rounded-full pointer-events-none"
                    style={{ width: 114, height: 114, border: `1.5px solid ${cfg.ring}88` }}
                    animate={{ scale: state === 'active' ? 1 + volumeLevel * 0.09 : 1 }}
                    transition={{ duration: 0.08 }}
                  />

                  {/* Main orb — clickable */}
                  <motion.div
                    className="absolute rounded-full overflow-hidden cursor-pointer shadow-2xl"
                    style={{ width: 82, height: 82 }}
                    onClick={toggleCall}
                    animate={{ scale: state === 'active' ? 1 + volumeLevel * 0.07 : 1 }}
                    whileHover={{ scale: state === 'active' ? undefined : 1.06 }}
                    whileTap={{ scale: 0.93 }}
                    transition={{ duration: 0.08 }}
                  >
                    {/* Spinner ring for loading state */}
                    {state === 'loading' && (
                      <motion.div
                        className="absolute inset-0 rounded-full"
                        style={{
                          background:
                            'conic-gradient(from 0deg, #8b5cf6 0%, #c084fc 35%, #8b5cf6 60%, transparent 100%)',
                        }}
                        animate={{ rotate: 360 }}
                        transition={{ duration: 1.5, repeat: Infinity, ease: 'linear' }}
                      />
                    )}

                    {/* Orb fill gradient — colour shifts by state */}
                    <div
                      className="absolute rounded-full"
                      style={{
                        inset: state === 'loading' ? 3 : 0,
                        background:
                          state === 'active'
                            ? speechMode === 'speaking'
                              ? 'radial-gradient(circle at 38% 35%, #cffafe 0%, #22d3ee 45%, #0e7490 100%)'
                              : 'radial-gradient(circle at 38% 35%, #d1fae5 0%, #10b981 42%, #065f46 100%)'
                            : state === 'loading'
                            ? 'radial-gradient(circle at 38% 35%, #ede9fe 0%, #8b5cf6 45%, #4c1d95 100%)'
                            : 'radial-gradient(circle at 38% 35%, #d1fae5 0%, #10b981 45%, #064e3b 100%)',
                        transition: 'background 0.45s ease, inset 0.3s ease',
                      }}
                    />

                    {/* Icon */}
                    <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
                      {state === 'loading' && (
                        <Loader2 className="w-6 h-6 text-white/90 animate-spin" />
                      )}
                      {state === 'active' && speechMode === 'speaking' && (
                        <Volume2 className="w-6 h-6 text-white drop-shadow" />
                      )}
                      {state === 'active' && speechMode === 'listening' && (
                        <Mic className="w-6 h-6 text-white drop-shadow" />
                      )}
                      {state === 'open' && (
                        <Mic className="w-6 h-6 text-white/75" />
                      )}
                    </div>
                  </motion.div>

                  {/* Orbiting particles — active + loading states */}
                  <AnimatePresence>
                    {(state === 'active' || state === 'loading') &&
                      [0, 1, 2, 3, 4].map(i => (
                        <motion.div
                          key={i}
                          className="absolute rounded-full pointer-events-none"
                          style={{
                            width: 5, height: 5,
                            background: cfg.ring,
                            opacity: 0.65,
                            top: '50%', left: '50%',
                            transformOrigin: '-46px 0px',
                            marginTop: -2.5, marginLeft: -2.5,
                          }}
                          initial={{ rotate: i * 72, scale: 0 }}
                          animate={{ rotate: i * 72 + 360, scale: [0.6, 1, 0.6] }}
                          exit={{ scale: 0, opacity: 0 }}
                          transition={{
                            rotate: { duration: 4 + i * 0.45, repeat: Infinity, ease: 'linear' },
                            scale:  { duration: 2,            repeat: Infinity, delay: i * 0.4  },
                          }}
                        />
                      ))
                    }
                  </AnimatePresence>
                </div>

                {/* ── Status label ─────────────────────────────────────────── */}
                <motion.p
                  key={statusLabel}
                  initial={{ opacity: 0, y: 5 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="text-xs font-semibold tracking-widest uppercase -mt-2"
                  style={{ color: statusColor, transition: 'color 0.4s ease' }}
                >
                  {statusLabel}
                </motion.p>

                {/* ── Waveform bars ────────────────────────────────────────── */}
                <div
                  className="flex items-end justify-center gap-[2.5px] w-full"
                  style={{ height: 52 }}
                >
                  {bars.map((h, i) => (
                    <motion.div
                      key={i}
                      className="flex-shrink-0 rounded-full"
                      style={{
                        width: 3,
                        minHeight: 4,
                        height: h,
                        background: state === 'open' ? 'rgba(16,185,129,0.32)' : cfg.ring,
                        opacity: state === 'open' ? 0.45 : 0.82,
                        transition: 'background 0.45s ease, opacity 0.45s ease',
                      }}
                      animate={{ height: h }}
                      transition={{ duration: 0.07, ease: 'linear' }}
                    />
                  ))}
                </div>

                {/* ── Live transcripts (active only) ───────────────────────── */}
                <AnimatePresence>
                  {state === 'active' && (userText || aiText) && (
                    <motion.div
                      initial={{ opacity: 0, y: 8 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0 }}
                      className="w-full flex flex-col gap-2"
                    >
                      {userText && (
                        <div
                          className="w-full rounded-xl px-4 py-3"
                          style={{
                            background: 'rgba(16,185,129,0.06)',
                            border: '1px solid rgba(16,185,129,0.18)',
                          }}
                        >
                          <p className="text-[10px] font-semibold uppercase tracking-wider text-emerald-400/60 mb-1">
                            You
                          </p>
                          <p className="text-sm text-white/80 leading-relaxed">{userText}</p>
                        </div>
                      )}
                      {aiText && (
                        <div
                          className="w-full rounded-xl px-4 py-3"
                          style={{
                            background: 'rgba(34,211,238,0.06)',
                            border: '1px solid rgba(34,211,238,0.18)',
                          }}
                        >
                          <p className="text-[10px] font-semibold uppercase tracking-wider text-cyan-400/60 mb-1">
                            ERA
                          </p>
                          <p className="text-sm text-white/85 leading-relaxed">{aiText}</p>
                        </div>
                      )}
                    </motion.div>
                  )}
                </AnimatePresence>

                {/* ── Error ────────────────────────────────────────────────── */}
                <AnimatePresence>
                  {error && (
                    <motion.div
                      initial={{ opacity: 0, y: 8 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0 }}
                      className="w-full rounded-xl px-4 py-3 border border-red-500/20 bg-red-500/08 text-center"
                    >
                      <p className="text-sm text-red-400">{error}</p>
                    </motion.div>
                  )}
                </AnimatePresence>

                {/* ── Start / stop button ──────────────────────────────────── */}
                {(state === 'open' || state === 'active') && (
                  <motion.button
                    className="w-full flex items-center justify-center gap-2 py-2.5 rounded-xl text-sm font-medium transition-all"
                    style={
                      state === 'active'
                        ? {
                            color: '#f87171',
                            background: 'rgba(239,68,68,0.08)',
                            border: '1px solid rgba(239,68,68,0.25)',
                          }
                        : {
                            color: '#34d399',
                            background: 'rgba(16,185,129,0.10)',
                            border: '1px solid rgba(16,185,129,0.30)',
                          }
                    }
                    whileHover={{ scale: 1.02 }}
                    whileTap={{ scale: 0.97 }}
                    onClick={toggleCall}
                  >
                    {state === 'active' ? (
                      <>
                        <X className="w-4 h-4" />
                        End Session
                      </>
                    ) : (
                      <>
                        <Mic className="w-4 h-4" />
                        Start Talking
                      </>
                    )}
                  </motion.button>
                )}

              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  )
}
