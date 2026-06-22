'use client'

import { useState, useEffect, useCallback, useRef } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { Mic, X, Loader2 } from 'lucide-react'
import { useRouter, usePathname } from 'next/navigation'
import Vapi from '@vapi-ai/web'
import { getAssistantOverrides } from './config'

// ─── Types ────────────────────────────────────────────────────────────────────

type AgentState = 'idle' | 'open' | 'loading' | 'active' | 'minimized'
type SpeechMode  = 'listening' | 'speaking'

// ─── Constants ────────────────────────────────────────────────────────────────

const BAR_COUNT = 56

// Audio-Intercept palette: emerald = you (PRIMARY ASSET), gold = Intrynsic (ANALOG INTERFACE)
const EMER = '#34d399'
const GOLD = '#f0b429'

const STATE_CONFIG = {
  idle:      { glow: 'rgba(52,211,153,0.30)', ring: EMER,      label: 'STANDBY'      },
  open:      { glow: 'rgba(52,211,153,0.25)', ring: EMER,      label: 'CHANNEL OPEN' },
  loading:   { glow: 'rgba(240,180,41,0.45)', ring: GOLD,      label: 'LINKING…'     },
  active:    { glow: 'rgba(240,180,41,0.40)', ring: GOLD,      label: 'LIVE'         },
  minimized: { glow: 'rgba(240,180,41,0.20)', ring: GOLD,      label: 'ENDING…'      },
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
    // POI "intercept" envelope — louder at the edges, dip through the middle
    const envelope = (0.35 + 0.65 * Math.pow(dist, 1.5)) * 44 * vol
    const wave     = Math.sin(t * 3.5 + i * 0.55) * 9 * vol
    return Math.max(3, envelope + wave + 3)
  })
}

// ─── Vapi Singleton ───────────────────────────────────────────────────────────

let vapiInstance: Vapi | null = null

// The public key is resolved at RUNTIME (see /api/config/voice) and passed in,
// so it never needs to be baked into the build. Once instantiated, later calls
// can omit the key and reuse the singleton.
function getVapi(publicKey = ''): Vapi | null {
  if (typeof window === 'undefined') return null
  if (!vapiInstance) {
    if (!publicKey) return null
    vapiInstance = new Vapi(publicKey)
  }
  return vapiInstance
}

// Generic, partner-agnostic message shown to users. The specific reason
// (missing key, provider error, etc.) is only ever logged to the console.
const VOICE_UNAVAILABLE = 'Voice agent is temporarily unavailable. Please try again later.'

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
  const [firstName, setFirstName]   = useState('YOU') // PRIMARY ASSET label = user's first name
  const [authed, setAuthed]         = useState(false) // voice agent only shows once logged in
  // Voice public key + assistant id, fetched at runtime (build-independent).
  const [voiceCfg, setVoiceCfg]     = useState<{ publicKey: string; assistantId: string } | null>(null)

  // Detect login state from localStorage; re-check on every route change
  // (covers login redirect → dashboard and logout → public pages)
  useEffect(() => {
    try {
      const u = JSON.parse(localStorage.getItem('user') || 'null')
      const loggedIn = !!(u && (u.email || u.phone || u.name || u.id))
      setAuthed(loggedIn)
      const n = String(u?.name || '').trim().split(/\s+/)[0]
      if (n) setFirstName(n.toUpperCase())
    } catch {
      setAuthed(false)
    }
  }, [pathname])

  // Fetch the voice config at runtime (once logged in). Keeps provider keys out
  // of the build; failures are logged, never surfaced with a partner name.
  useEffect(() => {
    if (!authed || voiceCfg) return
    let cancelled = false
    fetch('/api/config/voice')
      .then(r => r.json())
      .then(d => {
        if (cancelled) return
        if (d?.public_key && d?.assistant_id) {
          setVoiceCfg({ publicKey: d.public_key, assistantId: d.assistant_id })
        } else {
          console.error('[VoiceAgent] voice config incomplete — missing public key or assistant id')
        }
      })
      .catch(e => console.error('[VoiceAgent] failed to load voice config:', e))
    return () => { cancelled = true }
  }, [authed, voiceCfg])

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
          console.error('[VoiceAgent] connect timeout — mic blocked or voice provider unavailable')
          setError('Could not connect. Please check your microphone permissions and try again.')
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
    if (!voiceCfg) return
    const vapi = getVapi(voiceCfg.publicKey)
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
      // Log the full provider error for debugging; show the user a generic,
      // partner-agnostic message (never leak the provider name).
      console.error('[VoiceAgent] voice session error:', e)
      setError('Something went wrong with the voice session. Please try again.')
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

        // Auto-end session after Intrynsic finishes its goodbye (~10 s) to reduce costs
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
  }, [router, clearConnectTimeout, voiceCfg])

  // ── Start / stop call ────────────────────────────────────────────────────────

  const toggleCall = useCallback(async () => {
    if (!voiceCfg || !voiceCfg.publicKey || !voiceCfg.assistantId) {
      console.error('[VoiceAgent] voice config not available (public key / assistant id missing)')
      setError(VOICE_UNAVAILABLE)
      return
    }

    const vapi = getVapi(voiceCfg.publicKey)
    if (!vapi) {
      console.error('[VoiceAgent] failed to initialise voice client')
      setError(VOICE_UNAVAILABLE)
      return
    }

    const assistantId = voiceCfg.assistantId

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
  }, [state, pathname, clearConnectTimeout, startConnectTimeout, voiceCfg])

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
      ? speechMode === 'speaking' ? 'Intrynsic Speaking' : 'Listening…'
      : cfg.label

  // Gold is the panel accent everywhere; green is reserved for the live status dot only
  const speaking = state === 'active' && speechMode === 'speaking'
  const liveColor = GOLD

  // ─── Render ──────────────────────────────────────────────────────────────────

  // Voice assistant is gated to logged-in users only — render nothing on public/auth pages
  if (!authed) return null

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
            aria-label="Open Intrynsic Voice Assistant"
            className="fixed bottom-6 left-6 z-50 flex items-center justify-center w-14 h-14 rounded-full cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400"
            style={{
              background: 'rgba(10,16,18,0.88)',
              border: `1px solid ${GOLD}88`,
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
                style={{ border: `1.5px solid ${GOLD}59` }}
                animate={{ scale: [1, 1.6 + i * 0.2], opacity: [0.6, 0] }}
                transition={{ duration: 2.4, repeat: Infinity, delay: i * 0.6, ease: 'easeOut' }}
              />
            ))}
            <Mic className="w-5 h-5 relative z-10" style={{ color: GOLD }} />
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
            aria-label="Dismiss Intrynsic Voice Agent"
            className="fixed bottom-6 left-6 z-50 flex items-center gap-2 px-3 py-2 rounded-full cursor-pointer focus:outline-none"
            style={{
              background: 'rgba(10,16,18,0.90)',
              border: '1px solid rgba(240,180,41,0.40)',
              backdropFilter: 'blur(16px)',
              boxShadow: '0 4px 20px rgba(240,180,41,0.15)',
            }}
          >
            <motion.span
              className="w-2 h-2 rounded-full"
              style={{ background: EMER }}
              animate={{ opacity: [1, 0.25, 1] }}
              transition={{ duration: 1.1, repeat: Infinity, ease: 'easeInOut' }}
            />
            <span className="text-[11px] font-semibold tracking-wider uppercase" style={{ color: GOLD }}>
              Intrynsic · Ending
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

            {/* Panel — AUDIO INTERCEPT */}
            <motion.div
              className="relative w-full max-w-lg overflow-hidden"
              initial={{ y: 56, scale: 0.97, opacity: 0 }}
              animate={{ y: 0,  scale: 1,    opacity: 1 }}
              exit={{    y: 56, scale: 0.97, opacity: 0 }}
              transition={{ type: 'spring', stiffness: 360, damping: 32 }}
              style={{
                background: 'rgba(5,9,11,0.94)',
                border: `1px solid ${liveColor}55`,
                backdropFilter: 'blur(22px)',
                boxShadow: `0 0 60px ${cfg.glow}, 0 40px 80px rgba(0,0,0,0.72)`,
                fontFamily: '"SF Mono", ui-monospace, Menlo, Consolas, monospace',
                transition: 'border-color 0.5s ease, box-shadow 0.5s ease',
              }}
            >
              {/* corner ticks */}
              {[
                { top: -1, left: -1, borderRight: 0, borderBottom: 0 },
                { top: -1, right: -1, borderLeft: 0, borderBottom: 0 },
                { bottom: -1, left: -1, borderRight: 0, borderTop: 0 },
                { bottom: -1, right: -1, borderLeft: 0, borderTop: 0 },
              ].map((pos, i) => (
                <span key={i} className="absolute pointer-events-none"
                  style={{ width: 13, height: 13, border: `1px solid ${liveColor}`, opacity: 0.8, ...pos }} />
              ))}

              {/* scanline wash */}
              <div className="absolute inset-0 pointer-events-none" style={{
                background: 'repeating-linear-gradient(to bottom, transparent 0 2px, rgba(0,0,0,0.18) 2px 3px)',
                opacity: 0.25,
              }} />

              <div className="relative z-10">

                {/* ── Header ──────────────────────────────────────────────── */}
                <div className="flex w-full items-center justify-between px-4 py-3"
                     style={{ borderBottom: `1px solid ${liveColor}33` }}>
                  <span className="text-sm font-semibold text-white" style={{ letterSpacing: '0.34em' }}>
                    AUDIO INTERCEPT
                  </span>
                  <div className="flex items-center gap-3">
                    <span className="flex items-center gap-2 text-[11px]" style={{ color: 'rgba(255,255,255,0.5)', letterSpacing: '0.18em' }}>
                      <motion.span style={{ width: 8, height: 8, borderRadius: '50%', background: EMER, boxShadow: `0 0 9px ${EMER}` }}
                        animate={{ opacity: [1, 0.25, 1] }} transition={{ duration: 1.3, repeat: Infinity }} />
                      {statusLabel} · CH&nbsp;01
                    </span>
                    <button onClick={handleClose}
                      className="flex items-center justify-center w-6 h-6 text-white/40 hover:text-white/80 transition-colors"
                      aria-label="Close voice agent">
                      <X className="w-4 h-4" />
                    </button>
                  </div>
                </div>

                {/* ── Subjects ────────────────────────────────────────────── */}
                <div className="flex items-center gap-2 px-4 py-2.5" style={{ borderBottom: '1px solid rgba(210,225,220,0.10)' }}>
                  <span className="text-[11px]" style={{ color: 'rgba(255,255,255,0.4)', letterSpacing: '0.2em' }}>SUBJECTS:</span>
                  {[
                    { label: firstName,          on: state === 'active' && !speaking, color: GOLD },
                    { label: 'ANALOG INTERFACE', on: speaking,                         color: GOLD },
                  ].map((s, i) => (
                    <span key={i}>
                      {i === 1 && <span className="mx-1" style={{ color: 'rgba(210,225,220,0.2)' }}>—</span>}
                      <span className="text-[12px] px-3 py-1"
                        style={{
                          letterSpacing: '0.14em',
                          color: s.on ? '#08120d' : 'rgba(255,255,255,0.4)',
                          background: s.on ? s.color : 'transparent',
                          border: `1px solid ${s.on ? s.color : 'rgba(210,225,220,0.14)'}`,
                          fontWeight: s.on ? 600 : 400,
                          boxShadow: s.on ? `0 0 14px ${s.color}66` : 'none',
                          transition: 'all 0.25s ease',
                        }}>
                        {s.label}
                      </span>
                    </span>
                  ))}
                </div>

                {/* ── Waveform ────────────────────────────────────────────── */}
                <div className="relative px-4 pt-5 pb-2">
                  <span className="absolute left-4 top-3 text-[11px]" style={{ color: 'rgba(255,255,255,0.35)', letterSpacing: '0.22em' }}>
                    CONVERSATION ANALYSIS
                  </span>
                  <div className="flex items-center justify-center gap-[2px] w-full" style={{ height: 120 }}>
                    {bars.map((h, i) => (
                      <motion.div key={i} className="flex-shrink-0"
                        style={{
                          width: 3,
                          minHeight: 3,
                          height: h,
                          background: state === 'open' || state === 'loading' ? `${liveColor}55` : liveColor,
                          boxShadow: state === 'active' ? `0 0 5px ${liveColor}77` : 'none',
                          transition: 'background 0.4s ease',
                        }}
                        animate={{ height: h }}
                        transition={{ duration: 0.07, ease: 'linear' }} />
                    ))}
                  </div>
                </div>

                {/* ── Transcript ──────────────────────────────────────────── */}
                <div className="px-4 pb-3" style={{ minHeight: 78 }}>
                  <AnimatePresence mode="wait">
                    {state === 'active' && (userText || aiText) ? (
                      <motion.div key={speaking ? 'ai' : 'you'}
                        initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
                        <p className="text-[11px] mb-1.5" style={{ color: GOLD, letterSpacing: '0.2em' }}>
                          {speaking ? 'ANALOG INTERFACE' : firstName}
                        </p>
                        <p className="text-white leading-snug" style={{ fontSize: 18 }}>
                          {speaking ? (aiText || userText) : (userText || aiText)}
                          <span className="inline-block align-middle ml-1"
                            style={{ width: 8, height: 18, background: GOLD, animation: 'eraBlink 1s steps(1) infinite' }} />
                        </p>
                      </motion.div>
                    ) : (
                      <p className="text-[13px] pt-4" style={{ color: 'rgba(255,255,255,0.35)', letterSpacing: '0.06em' }}>
                        {state === 'loading' ? 'Establishing secure link…'
                          : state === 'active' ? 'Listening — ask about any company, valuation, or screen.'
                          : 'Tap START to open the channel.'}
                      </p>
                    )}
                  </AnimatePresence>
                </div>

                {/* ── Error ───────────────────────────────────────────────── */}
                {error && (
                  <div className="mx-4 mb-3 px-3 py-2 text-center"
                       style={{ border: '1px solid rgba(239,68,68,0.3)', background: 'rgba(239,68,68,0.08)' }}>
                    <p className="text-[13px]" style={{ color: '#f87171' }}>{error}</p>
                  </div>
                )}

                {/* ── Footer / control ────────────────────────────────────── */}
                <div className="flex items-center justify-between px-4 py-3" style={{ borderTop: '1px solid rgba(210,225,220,0.10)' }}>
                  <span className="text-[11px]" style={{ color: 'rgba(255,255,255,0.4)', letterSpacing: '0.16em' }}>
                    Intrynsic · 2026 · SECURE
                  </span>
                  {(state === 'open' || state === 'active' || state === 'loading') && (
                    <motion.button
                      className="flex items-center gap-2 px-4 py-2 text-[11px] uppercase"
                      style={
                        state === 'active'
                          ? { color: '#f87171', border: '1px solid rgba(239,68,68,0.4)', letterSpacing: '0.16em' }
                          : { color: GOLD,      border: `1px solid ${GOLD}66`,            letterSpacing: '0.16em' }
                      }
                      whileHover={{ scale: 1.03 }} whileTap={{ scale: 0.97 }}
                      onClick={toggleCall} disabled={state === 'loading'}
                    >
                      {state === 'loading' ? (
                        <><Loader2 className="w-4 h-4 animate-spin" /> Linking…</>
                      ) : state === 'active' ? (
                        <><X className="w-4 h-4" /> End</>
                      ) : (
                        <><Mic className="w-4 h-4" /> Start</>
                      )}
                    </motion.button>
                  )}
                </div>

              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  )
}
