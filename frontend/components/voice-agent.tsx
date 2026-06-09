'use client'

import { useState, useEffect, useRef, useCallback } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { Mic, X, Volume2, Loader2, Zap } from 'lucide-react'
import { useRouter } from 'next/navigation'

// ─── Types ────────────────────────────────────────────────────────────────────

type AgentState = 'idle' | 'open' | 'listening' | 'processing' | 'speaking'

interface VoiceResponse {
  spoken_response: string
  redirect_url?: string
}

// ─── Constants ────────────────────────────────────────────────────────────────

const BAR_COUNT = 36

// Per-state visual config: glow color, ring color, label
const STATE_CONFIG = {
  idle:       { glow: 'rgba(16,185,129,0.35)',  ring: '#10b981', label: 'ERA Voice'       },
  open:       { glow: 'rgba(16,185,129,0.25)',  ring: '#10b981', label: 'Tap to speak'    },
  listening:  { glow: 'rgba(52,211,153,0.55)',  ring: '#34d399', label: 'Listening…'      },
  processing: { glow: 'rgba(139,92,246,0.55)',  ring: '#8b5cf6', label: 'Thinking…'       },
  speaking:   { glow: 'rgba(34,211,238,0.45)',  ring: '#22d3ee', label: 'Speaking…'       },
} as const

// ─── Helpers ──────────────────────────────────────────────────────────────────

/** Smooth sine-wave bars for the open/idle state */
function idleBars(t: number): number[] {
  return Array.from({ length: BAR_COUNT }, (_, i) => {
    const phase = i * (Math.PI / (BAR_COUNT / 2))
    return Math.abs(Math.sin(t * 1.2 + phase)) * 8 + 4
  })
}

/** Natural-looking speech waveform: center-heavy, sinusoidal */
function speakingBars(t: number): number[] {
  const center = BAR_COUNT / 2
  return Array.from({ length: BAR_COUNT }, (_, i) => {
    const distFromCenter = Math.abs(i - center) / center
    const envelope = (1 - distFromCenter * 0.5) * 36
    const wave = Math.sin(t * 3.5 + i * 0.55) * 14 + Math.sin(t * 1.8 + i * 0.3) * 10
    return Math.max(4, envelope + wave)
  })
}

/** Real-time mic bars from AnalyserNode frequency data */
function analyserBars(data: Uint8Array): number[] {
  return Array.from({ length: BAR_COUNT }, (_, i) => {
    const idx = Math.floor(i * data.length / BAR_COUNT)
    return Math.max(4, (data[idx] / 255) * 56)
  })
}

// ─── Component ────────────────────────────────────────────────────────────────

export function VoiceAgent() {
  const router = useRouter()

  const [state, setState]           = useState<AgentState>('idle')
  const [transcript, setTranscript] = useState('')
  const [response, setResponse]     = useState('')
  const [bars, setBars]             = useState<number[]>(Array(BAR_COUNT).fill(4))
  const [error, setError]           = useState('')

  // Mutable refs (don't trigger re-renders)
  const recognitionRef  = useRef<SpeechRecognition | null>(null)
  const transcriptRef   = useRef('')
  const stateRef        = useRef<AgentState>('idle')

  // Keep stateRef in sync
  useEffect(() => { stateRef.current = state }, [state])

  // ── Bar animation loop ──────────────────────────────────────────────────────

  useEffect(() => {
    if (state === 'idle') {
      setBars(Array(BAR_COUNT).fill(4))
      return
    }

    if (state === 'open') {
      let frame: number
      const animate = () => {
        setBars(idleBars(performance.now() / 1000))
        frame = requestAnimationFrame(animate)
      }
      frame = requestAnimationFrame(animate)
      return () => cancelAnimationFrame(frame)
    }

    if (state === 'speaking') {
      let frame: number
      const animate = () => {
        setBars(speakingBars(performance.now() / 1000))
        frame = requestAnimationFrame(animate)
      }
      frame = requestAnimationFrame(animate)
      return () => cancelAnimationFrame(frame)
    }
  }, [state])

  // ── Real mic visualization during listening ─────────────────────────────────

  useEffect(() => {
    if (state !== 'listening') return

    let frame: number
    let audioCtx: AudioContext | null = null
    let stream: MediaStream | null = null

    ;(async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false })
        audioCtx = new AudioContext()
        const analyser = audioCtx.createAnalyser()
        analyser.fftSize = 128
        audioCtx.createMediaStreamSource(stream).connect(analyser)

        const data = new Uint8Array(analyser.frequencyBinCount)
        const tick = () => {
          analyser.getByteFrequencyData(data)
          setBars(analyserBars(data))
          frame = requestAnimationFrame(tick)
        }
        tick()
      } catch {
        // Permission denied or no mic — bars stay at idle sine wave
        const animate = () => {
          setBars(idleBars(performance.now() / 1000))
          frame = requestAnimationFrame(animate)
        }
        frame = requestAnimationFrame(animate)
      }
    })()

    return () => {
      cancelAnimationFrame(frame)
      stream?.getTracks().forEach(t => t.stop())
      audioCtx?.close()
    }
  }, [state])

  // ── TTS ─────────────────────────────────────────────────────────────────────

  const speakText = useCallback((text: string) => {
    setState('speaking')
    window.speechSynthesis.cancel()

    const utterance = new SpeechSynthesisUtterance(text)
    utterance.rate  = 1.0
    utterance.pitch = 1.0
    utterance.volume = 1.0

    const assignVoice = () => {
      const voices = window.speechSynthesis.getVoices()
      const preferred = voices.find(v =>
        (v.lang.startsWith('en') && v.name.toLowerCase().includes('google')) ||
        v.name.includes('Samantha') ||
        v.name.includes('Alex') ||
        (v.lang.startsWith('en-US') && v.localService)
      )
      if (preferred) utterance.voice = preferred
    }

    if (window.speechSynthesis.getVoices().length) {
      assignVoice()
    } else {
      window.speechSynthesis.onvoiceschanged = assignVoice
    }

    utterance.onend = () => {
      if (stateRef.current === 'speaking') setState('open')
    }
    utterance.onerror = () => {
      if (stateRef.current === 'speaking') setState('open')
    }

    window.speechSynthesis.speak(utterance)
  }, [])

  // ── API call ────────────────────────────────────────────────────────────────

  const processInput = useCallback(async (text: string) => {
    setState('processing')
    setError('')

    try {
      const res = await fetch('/api/voice-agent', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text }),
      })

      if (!res.ok) throw new Error(`HTTP ${res.status}`)

      const data: VoiceResponse = await res.json()
      setResponse(data.spoken_response)

      // Navigate first (non-blocking), then speak
      if (data.redirect_url) {
        router.push(data.redirect_url)
      }

      speakText(data.spoken_response)
    } catch (err) {
      console.error('[VoiceAgent]', err)
      const fallback = 'Sorry, I ran into an issue. Please try again.'
      setResponse(fallback)
      speakText(fallback)
    }
  }, [router, speakText])

  // ── Speech recognition ──────────────────────────────────────────────────────

  const startListening = useCallback(() => {
    if (typeof window === 'undefined') return

    const SR =
      (window as typeof window & { SpeechRecognition?: typeof SpeechRecognition })
        .SpeechRecognition ??
      (window as typeof window & { webkitSpeechRecognition?: typeof SpeechRecognition })
        .webkitSpeechRecognition

    if (!SR) {
      setError('Speech recognition requires Chrome or Edge.')
      return
    }

    transcriptRef.current = ''
    setTranscript('')
    setResponse('')
    setError('')
    setState('listening')

    const recognition = new SR()
    recognitionRef.current = recognition
    recognition.continuous      = false
    recognition.interimResults  = true
    recognition.lang            = 'en-US'

    recognition.onresult = (event: SpeechRecognitionEvent) => {
      const text = Array.from(event.results)
        .map(r => r[0].transcript)
        .join('')
      transcriptRef.current = text
      setTranscript(text)
    }

    recognition.onerror = (event: SpeechRecognitionErrorEvent) => {
      if (event.error !== 'no-speech' && event.error !== 'aborted') {
        setError(`Mic error: ${event.error}`)
      }
      setState('open')
    }

    recognition.onend = () => {
      const final = transcriptRef.current.trim()
      if (final) {
        processInput(final)
      } else {
        setState('open')
      }
    }

    recognition.start()
  }, [processInput])

  // ── Open / close ─────────────────────────────────────────────────────────────

  const handleOpen = useCallback(() => {
    setTranscript('')
    setResponse('')
    setError('')
    setState('open')
    // Auto-start listening after the open animation settles
    setTimeout(startListening, 600)
  }, [startListening])

  const handleClose = useCallback(() => {
    recognitionRef.current?.abort()
    window.speechSynthesis.cancel()
    setBars(Array(BAR_COUNT).fill(4))
    setState('idle')
    setTranscript('')
    setResponse('')
    setError('')
  }, [])

  // ── Cleanup on unmount ───────────────────────────────────────────────────────

  useEffect(() => {
    return () => {
      recognitionRef.current?.abort()
      if (typeof window !== 'undefined') window.speechSynthesis?.cancel()
    }
  }, [])

  // ─── Derived ─────────────────────────────────────────────────────────────────

  const cfg = STATE_CONFIG[state]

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
              background: 'rgba(10, 16, 18, 0.85)',
              border: '1px solid rgba(16, 185, 129, 0.5)',
              backdropFilter: 'blur(16px)',
              boxShadow: '0 0 0 0 rgba(16,185,129,0.4), 0 8px 32px rgba(0,0,0,0.4)',
            }}
            whileHover={{ scale: 1.08 }}
            whileTap={{ scale: 0.94 }}
          >
            {/* Pulse rings */}
            {[1, 2, 3].map(i => (
              <motion.span
                key={i}
                className="absolute inset-0 rounded-full"
                style={{ border: '1.5px solid rgba(16,185,129,0.35)' }}
                animate={{ scale: [1, 1.6 + i * 0.2], opacity: [0.6, 0] }}
                transition={{
                  duration: 2.4,
                  repeat: Infinity,
                  delay: i * 0.6,
                  ease: 'easeOut',
                }}
              />
            ))}
            <Mic className="w-5 h-5 text-emerald-400 relative z-10" />
          </motion.button>
        )}
      </AnimatePresence>

      {/* ── Full Overlay ───────────────────────────────────────────────────── */}
      <AnimatePresence>
        {state !== 'idle' && (
          <motion.div
            key="overlay"
            className="fixed inset-0 z-50 flex items-end sm:items-center justify-center p-4"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.25 }}
          >
            {/* Backdrop */}
            <motion.div
              className="absolute inset-0 bg-black/70"
              style={{ backdropFilter: 'blur(12px)' }}
              onClick={handleClose}
            />

            {/* Panel */}
            <motion.div
              className="relative w-full max-w-md overflow-hidden rounded-3xl"
              initial={{ y: 60, scale: 0.96, opacity: 0 }}
              animate={{ y: 0,  scale: 1,    opacity: 1 }}
              exit={{    y: 60, scale: 0.96, opacity: 0 }}
              transition={{ type: 'spring', stiffness: 360, damping: 32 }}
              style={{
                background: 'rgba(8, 14, 16, 0.92)',
                border: `1px solid ${cfg.ring}30`,
                backdropFilter: 'blur(24px)',
                boxShadow: `0 0 60px ${cfg.glow}, 0 40px 80px rgba(0,0,0,0.6)`,
              }}
            >
              {/* Subtle gradient overlay inside panel */}
              <div
                className="absolute inset-0 pointer-events-none"
                style={{
                  background: `radial-gradient(ellipse at 50% 0%, ${cfg.glow} 0%, transparent 60%)`,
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
                    aria-label="Close"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>

                {/* ── Orb ─────────────────────────────────────────────────── */}
                <div className="relative flex items-center justify-center my-2" style={{ width: 180, height: 180 }}>

                  {/* Outer atmospheric glow */}
                  <motion.div
                    className="absolute rounded-full"
                    style={{
                      width: 180, height: 180,
                      background: `radial-gradient(circle, ${cfg.glow} 0%, transparent 70%)`,
                    }}
                    animate={
                      state === 'listening'
                        ? { scale: [1, 1.25, 1], opacity: [0.6, 0.3, 0.6] }
                        : state === 'speaking'
                        ? { scale: [1, 1.15, 1], opacity: [0.5, 0.25, 0.5] }
                        : { scale: 1, opacity: 0.4 }
                    }
                    transition={{ duration: state === 'listening' ? 0.9 : 1.8, repeat: Infinity, ease: 'easeInOut' }}
                  />

                  {/* Ring 3 — outermost */}
                  <motion.div
                    className="absolute rounded-full"
                    style={{ width: 148, height: 148, border: `1px solid ${cfg.ring}` }}
                    animate={
                      state === 'listening'
                        ? { scale: [1, 1.12, 1], opacity: [0.25, 0.08, 0.25] }
                        : { scale: 1, opacity: 0.15 }
                    }
                    transition={{ duration: 1.4, repeat: Infinity, delay: 0.1 }}
                  />

                  {/* Ring 2 */}
                  <motion.div
                    className="absolute rounded-full"
                    style={{ width: 114, height: 114, border: `1.5px solid ${cfg.ring}` }}
                    animate={
                      state === 'listening'
                        ? { scale: [1, 1.1, 1], opacity: [0.45, 0.15, 0.45] }
                        : state === 'speaking'
                        ? { scale: [1, 1.06, 1], opacity: [0.35, 0.15, 0.35] }
                        : { scale: 1, opacity: 0.25 }
                    }
                    transition={{ duration: 1.1, repeat: Infinity, delay: 0.25 }}
                  />

                  {/* Main orb body */}
                  <motion.div
                    className="absolute rounded-full overflow-hidden"
                    style={{ width: 80, height: 80 }}
                    animate={
                      state === 'listening'
                        ? { scale: [1, 1.06, 0.98, 1.04, 1] }
                        : state === 'speaking'
                        ? { scale: [1, 1.05, 0.97, 1.03, 1] }
                        : { scale: 1 }
                    }
                    transition={{
                      duration: state === 'listening' ? 0.7 : 1.2,
                      repeat: Infinity,
                      ease: 'easeInOut',
                    }}
                  >
                    {/* Processing spin ring */}
                    {state === 'processing' && (
                      <motion.div
                        className="absolute inset-0 rounded-full"
                        style={{
                          background: 'conic-gradient(from 0deg, #8b5cf6 0%, #c084fc 40%, #8b5cf6 60%, transparent 100%)',
                        }}
                        animate={{ rotate: 360 }}
                        transition={{ duration: 1.6, repeat: Infinity, ease: 'linear' }}
                      />
                    )}

                    {/* Core gradient */}
                    <div
                      className="absolute rounded-full"
                      style={{
                        inset: state === 'processing' ? 3 : 0,
                        background:
                          state === 'listening'
                            ? 'radial-gradient(circle at 38% 35%, #a7f3d0 0%, #34d399 45%, #059669 100%)'
                            : state === 'processing'
                            ? 'radial-gradient(circle at 38% 35%, #ede9fe 0%, #8b5cf6 45%, #5b21b6 100%)'
                            : state === 'speaking'
                            ? 'radial-gradient(circle at 38% 35%, #cffafe 0%, #22d3ee 45%, #0e7490 100%)'
                            : 'radial-gradient(circle at 38% 35%, #d1fae5 0%, #10b981 45%, #064e3b 100%)',
                        transition: 'background 0.5s ease, inset 0.3s ease',
                      }}
                    />

                    {/* Icon overlay */}
                    <div className="absolute inset-0 flex items-center justify-center">
                      {state === 'listening'  && <Mic      className="w-6 h-6 text-white drop-shadow-lg" />}
                      {state === 'processing' && <Loader2  className="w-6 h-6 text-white animate-spin" />}
                      {state === 'speaking'   && <Volume2  className="w-6 h-6 text-white drop-shadow-lg" />}
                      {state === 'open'       && <Mic      className="w-6 h-6 text-white/80" />}
                    </div>
                  </motion.div>

                  {/* Orbiting particles (listening + speaking) */}
                  <AnimatePresence>
                    {(state === 'listening' || state === 'speaking') &&
                      [0, 1, 2, 3, 4].map(i => (
                        <motion.div
                          key={i}
                          className="absolute rounded-full"
                          style={{
                            width: 5,
                            height: 5,
                            background: cfg.ring,
                            opacity: 0.7,
                            top: '50%',
                            left: '50%',
                            transformOrigin: '-45px 0px',
                            marginTop: -2.5,
                            marginLeft: -2.5,
                          }}
                          initial={{ rotate: i * 72, scale: 0 }}
                          animate={{ rotate: i * 72 + 360, scale: [0.6, 1, 0.6] }}
                          exit={{ scale: 0, opacity: 0 }}
                          transition={{
                            rotate: { duration: 4 + i * 0.4, repeat: Infinity, ease: 'linear' },
                            scale:  { duration: 2, repeat: Infinity, delay: i * 0.4 },
                          }}
                        />
                      ))
                    }
                  </AnimatePresence>
                </div>

                {/* ── Status label ─────────────────────────────────────────── */}
                <motion.p
                  key={state}
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="text-xs font-semibold tracking-widest uppercase"
                  style={{ color: cfg.ring }}
                >
                  {cfg.label}
                </motion.p>

                {/* ── Waveform bars ────────────────────────────────────────── */}
                <div className="flex items-end justify-center gap-[2.5px] w-full" style={{ height: 52 }}>
                  {bars.map((h, i) => (
                    <motion.div
                      key={i}
                      className="flex-shrink-0 rounded-full"
                      style={{
                        width: 3,
                        minHeight: 4,
                        height: h,
                        background:
                          state === 'idle' || state === 'open'
                            ? `rgba(16,185,129,0.35)`
                            : cfg.ring,
                        opacity: state === 'open' ? 0.5 : 0.85,
                        transition: 'background 0.4s ease, opacity 0.4s ease',
                      }}
                      animate={{ height: h }}
                      transition={{ duration: 0.07, ease: 'linear' }}
                    />
                  ))}
                </div>

                {/* ── Transcript ───────────────────────────────────────────── */}
                <AnimatePresence>
                  {transcript && (
                    <motion.div
                      initial={{ opacity: 0, y: 8 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0 }}
                      className="w-full rounded-xl px-4 py-3"
                      style={{
                        background: 'rgba(16,185,129,0.06)',
                        border: '1px solid rgba(16,185,129,0.18)',
                      }}
                    >
                      <p className="text-[11px] font-medium text-emerald-400/70 uppercase tracking-wider mb-1">
                        You said
                      </p>
                      <p className="text-sm text-white/80 leading-relaxed">
                        {transcript}
                        {state === 'listening' && (
                          <motion.span
                            className="inline-block w-0.5 h-3.5 ml-0.5 bg-emerald-400 align-middle"
                            animate={{ opacity: [1, 0, 1] }}
                            transition={{ duration: 0.8, repeat: Infinity }}
                          />
                        )}
                      </p>
                    </motion.div>
                  )}
                </AnimatePresence>

                {/* ── AI Response ──────────────────────────────────────────── */}
                <AnimatePresence>
                  {response && (
                    <motion.div
                      initial={{ opacity: 0, y: 8 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0 }}
                      className="w-full rounded-xl px-4 py-3"
                      style={{
                        background: `${cfg.ring}0d`,
                        border: `1px solid ${cfg.ring}25`,
                      }}
                    >
                      <p className="text-[11px] font-medium uppercase tracking-wider mb-1" style={{ color: `${cfg.ring}aa` }}>
                        ERA
                      </p>
                      <p className="text-sm text-white/90 leading-relaxed">{response}</p>
                    </motion.div>
                  )}
                </AnimatePresence>

                {/* ── Error ────────────────────────────────────────────────── */}
                <AnimatePresence>
                  {error && (
                    <motion.p
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      exit={{ opacity: 0 }}
                      className="text-xs text-red-400/80 text-center"
                    >
                      {error}
                    </motion.p>
                  )}
                </AnimatePresence>

                {/* ── Bottom controls ──────────────────────────────────────── */}
                <div className="flex items-center gap-3 w-full mt-1">
                  {state === 'open' && (
                    <motion.button
                      className="flex-1 flex items-center justify-center gap-2 py-2.5 rounded-xl text-sm font-medium text-emerald-300 transition-colors"
                      style={{
                        background: 'rgba(16,185,129,0.1)',
                        border: '1px solid rgba(16,185,129,0.3)',
                      }}
                      whileHover={{ scale: 1.02, backgroundColor: 'rgba(16,185,129,0.18)' }}
                      whileTap={{ scale: 0.97 }}
                      onClick={startListening}
                    >
                      <Mic className="w-4 h-4" />
                      Ask Again
                    </motion.button>
                  )}

                  {state === 'speaking' && (
                    <motion.button
                      className="flex-1 flex items-center justify-center gap-2 py-2.5 rounded-xl text-sm font-medium transition-colors"
                      style={{
                        color: '#22d3ee',
                        background: 'rgba(34,211,238,0.08)',
                        border: '1px solid rgba(34,211,238,0.25)',
                      }}
                      whileHover={{ scale: 1.02 }}
                      whileTap={{ scale: 0.97 }}
                      onClick={() => {
                        window.speechSynthesis.cancel()
                        setState('open')
                      }}
                    >
                      Stop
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
