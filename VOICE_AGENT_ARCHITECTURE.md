# ERA Voice Agent — Pipeline Architecture

## The One-Line Summary

User speaks → Browser mic → VAPI cloud (STT → LLM → TTS) → ERA frontend (navigation + transcript display)

---

## Full Pipeline — End to End

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              USER'S BROWSER                                  │
│                                                                               │
│   [Mic Hardware]                                                              │
│        │                                                                      │
│        ▼                                                                      │
│   WebRTC Audio Stream ──────────────────────────────────────────────────┐   │
│                                                                           │   │
│   ┌──────────────────────────────────────────────────────────────────┐  │   │
│   │                    @vapi-ai/web SDK                               │  │   │
│   │   • Opens WebRTC connection to VAPI cloud                         │  │   │
│   │   • Streams raw audio out                                          │  │   │
│   │   • Receives audio response back                                   │  │   │
│   │   • Fires events: call-start, volume-level, message, speech-*     │  │   │
│   └──────────────────────────────────────────────────────────────────┘  │   │
│        │  events                                                           │   │
│        ▼                                                                  │   │
│   ┌──────────────────────────────────────────────────────────────────┐  │   │
│   │              VoiceAgent React Component                           │  │   │
│   │              (components/voice-agent/index.tsx)                   │  │   │
│   │                                                                    │  │   │
│   │   State machine:  idle → open → loading → active                  │  │   │
│   │   Handles:  transcripts, tool calls, navigation, UI animations    │  │   │
│   └──────────────────────────────────────────────────────────────────┘  │   │
│        │                                                                  │   │
│        │  router.push(path)                                               │   │
│        ▼                                                                  │   │
│   Next.js App Router  (next/navigation)                                   │   │
│        │                                                                  │   │
│        ▼                                                                  │   │
│   [ ERA Page Changes: /screener, /valuation, /dashboard … ]               │   │
└───────────────────────────────────────────────────────────────────────────┘
                              │  WebRTC (audio up + audio down)
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           VAPI CLOUD                                          │
│                                                                               │
│   ┌─────────────┐    ┌──────────────────┐    ┌────────────────────────┐     │
│   │     STT      │    │       LLM         │    │          TTS            │     │
│   │  (Deepgram)  │───▶│  OpenAI           │───▶│  Azure Neural TTS       │     │
│   │             │    │  gpt-4o-mini      │    │  en-IN-NeerjaNeural     │     │
│   │ Transcribes │    │                   │    │  (Indian English ♀)     │     │
│   │ user speech │    │  Reads system     │    │                         │     │
│   │ in real-time│    │  prompt + decides │    │  Converts AI text       │     │
│   └─────────────┘    │  whether to call  │    │  to audio stream        │     │
│                       │  navigate tool    │    └────────────────────────┘     │
│                       └──────────────────┘                                    │
│                                │                                               │
│                     Tool call? │                                               │
│                                ▼                                               │
│                       Fires 'message' event                                    │
│                       type: 'tool-calls'                                       │
│                       { toolCallId, function: { name:'navigate', path } }      │
│                                                                               │
│                       Waits for client to send back:                           │
│                       { role:'tool', toolCallId, content: '…' }               │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Layer-by-Layer Breakdown

### Layer 1 — Transport: WebRTC (handled by VAPI SDK)

| What | Detail |
|------|--------|
| Protocol | WebRTC (peer-to-peer audio streaming) |
| Who manages it | `@vapi-ai/web` SDK entirely — you never touch WebRTC directly |
| What flows over it | Raw PCM audio (mic → VAPI), synthesised audio (VAPI → speaker) |
| Latency | ~200–400 ms round-trip (STT + LLM + TTS pipeline) |

---

### Layer 2 — Speech-to-Text: Deepgram (inside VAPI)

| What | Detail |
|------|--------|
| Provider | Deepgram Nova-2 (VAPI's default STT) |
| How we use it | We don't call it directly — VAPI routes the WebRTC audio to Deepgram |
| What we receive | `message` events with `type: 'transcript'`, `role: 'user'`, live partial + final text |
| Why Deepgram | Handles Indian-accented English, background noise, fast speech — far better than `webkitSpeechRecognition` |

---

### Layer 3 — LLM Brain: GPT-4o-mini (inside VAPI)

| What | Detail |
|------|--------|
| Provider | OpenAI `gpt-4o-mini` via VAPI |
| System prompt | `components/voice-agent/prompt.ts` — defines ERA's personality, platform knowledge, navigation paths |
| Tool defined | `navigate(path: string)` — the only tool in the config |
| Decision logic | LLM reads the transcript and decides: answer verbally OR call `navigate` tool OR both |
| Why gpt-4o-mini | Fast enough for real-time voice (< 300 ms to first token), tool calling is reliable |

---

### Layer 4 — Tool Calling: Client-Side Navigate

This is the "magic" layer. VAPI lets the LLM call a function that runs **inside your browser** instead of a server.

```
LLM decides to navigate
        │
        ▼
VAPI emits JS event:
{
  type: 'tool-calls',
  toolCallList: [{
    id: 'call_abc123',
    function: {
      name: 'navigate',
      arguments: '{ "path": "/screener" }'
    }
  }]
}
        │
        ▼
Our onMessage handler in index.tsx:
  1. Parses the path
  2. Calls router.push('/screener')   ← Next.js navigation
  3. Sends tool result back to VAPI:
     {
       type: 'add-message',
       message: {
         role: 'tool',             ← CRITICAL: must be 'tool' not 'system'
         toolCallId: 'call_abc123', ← must match the incoming id
         name: 'navigate',
         content: 'Navigated to /screener successfully.'
       }
     }
        │
        ▼
LLM unblocks, continues speaking:
"Taking you to the screener now!"
```

**Why it was stuck before:** The old code sent `role: 'system'` with no `toolCallId`. VAPI's LLM never received a valid tool result, so it waited indefinitely — causing the "stuck in connecting" symptom.

---

### Layer 5 — Text-to-Speech: Azure Neural TTS (inside VAPI)

| What | Detail |
|------|--------|
| Provider | Microsoft Azure TTS via VAPI |
| Voice | `en-IN-NeerjaNeural` — Indian English female, natural prosody |
| How we use it | Declared in `config.ts` voice block; VAPI handles it entirely |
| What we receive | Audio stream back over WebRTC, `speech-start` / `speech-end` events |
| Why Azure | Built into VAPI's platform tier — no extra API key, reliable, good Indian English accent |

---

### Layer 6 — UI: React Component State Machine

```
                    ┌──────────────────────────────────────┐
                    │           STATE MACHINE               │
                    │                                        │
   click FAB        │  idle ──► open ──► loading ──► active │
                    │             │                   │      │
                    │          click X          call-end     │
                    │             │                   │      │
                    │             └──────────────────►│      │
                    │                              back to   │
                    │                              'open'    │
                    └──────────────────────────────────────┘

   Animations driven by:
   - Framer Motion  → orb scale/glow, bar heights, panel spring-in
   - requestAnimationFrame → sine wave (open state) + volume-reactive bars (active)
   - volumeLevel state  → updated from VAPI's volume-level events (0–1 float)

   Sub-states within 'active':
   - speechMode: 'listening'  → Mic icon, green orb, "Listening…" label
   - speechMode: 'speaking'   → Volume2 icon, cyan orb, "ERA Speaking" label
     (driven by speech-start / speech-end events from VAPI)
```

---

## Config Files

### `components/voice-agent/config.ts`
Assembles the inline VAPI assistant config sent with every `vapi.start()` call.

```
vapiAssistantConfig = {
  firstMessage: "...",        ← what ERA says on call connect
  model: {
    provider: 'openai',
    model: 'gpt-4o-mini',
    messages: [system prompt],
    tools: [navigate tool]    ← defines the function signature VAPI gives to the LLM
  },
  voice: {
    provider: 'azure',
    voiceId: 'en-IN-NeerjaNeural'
  }
}
```

This entire object is sent to VAPI's API when `vapi.start(config)` is called. VAPI spins up a temporary assistant session using these parameters.

### `components/voice-agent/prompt.ts`
The system prompt injected into the LLM at the start of every session. Covers:
- ERA platform personality
- Conciseness rules (1–2 sentences max — important for voice UX)
- Full navigation path map
- Strict instruction to call the `navigate` tool (not just say "you can go to X")

---

## Environment Variables

| Variable | Where | Purpose |
|----------|--------|---------|
| `NEXT_PUBLIC_VAPI_PUBLIC_KEY` | `.env.local` | Client-side VAPI auth — safe to expose (public key, not secret) |

No OpenAI key needed in the frontend — VAPI calls OpenAI internally using its own credentials billed to your VAPI account.

---

## What VAPI Manages vs What We Manage

| Concern | VAPI handles | We handle |
|---------|-------------|-----------|
| WebRTC connection | ✅ | |
| Mic capture + streaming | ✅ | |
| STT (Deepgram) | ✅ | |
| LLM call (GPT-4o-mini) | ✅ | |
| TTS (Azure Neerja) | ✅ | |
| Audio playback | ✅ | |
| Connection retries | ✅ | |
| System prompt | | ✅ `prompt.ts` |
| Tool definition | | ✅ `config.ts` |
| Tool execution (navigation) | | ✅ `onMessage` handler |
| Tool result response | | ✅ `vapi.send(role:'tool')` |
| UI state machine | | ✅ `index.tsx` |
| Page routing | | ✅ `router.push()` |
| Transcript display | | ✅ React state |
| 15s timeout guard | | ✅ `startConnectTimeout` |

---

## Data Flow Summary (One Conversation Turn)

```
1. User clicks FAB
      → handleOpen() → setState('open')

2. User clicks orb / "Start Talking"
      → toggleCall() → vapi.start(config) → setState('loading')
      → VAPI establishes WebRTC + starts session

3. VAPI fires 'call-start'
      → setState('active'), setSpeechMode('listening')

4. User speaks: "Take me to the screener"
      → VAPI streams audio to Deepgram
      → Deepgram sends partial transcripts back
      → VAPI fires 'message' { type:'transcript', role:'user', transcript:'Take me…' }
      → React: setUserText('Take me to the screener')

5. User stops speaking
      → Deepgram fires final transcript to VAPI
      → VAPI sends transcript to GPT-4o-mini

6. GPT-4o-mini decides to call navigate('/screener')
      → VAPI fires 'message' { type:'tool-calls', toolCallList:[{ id, function:{name:'navigate', arguments:'{"path":"/screener"}'} }] }
      → VAPI also plays the request-start audio: "On it, taking you there now"
      → setSpeechMode('speaking')

7. Our onMessage handler
      → Parses path = '/screener'
      → router.push('/screener')   ← page changes NOW
      → vapi.send({ role:'tool', toolCallId, content:'Navigated to /screener successfully.' })

8. LLM unblocks, generates final spoken response
      → Azure TTS converts to audio → plays over WebRTC
      → VAPI fires 'speech-start' → setSpeechMode('speaking')
      → VAPI fires 'message' { type:'transcript', role:'assistant', transcript:'…' }
      → React: setAiText('Taking you to the screener now!')
      → VAPI fires 'speech-end' → setSpeechMode('listening')

9. Ready for next command (loop back to step 4)

10. User clicks X or "End Session"
       → vapi.stop() → 'call-end' fires → setState('open')
```

---

## Cost Per Voice Interaction

| Component | Provider | Cost |
|-----------|----------|------|
| STT | Deepgram (via VAPI) | bundled in VAPI/min |
| LLM | GPT-4o-mini (via VAPI) | bundled in VAPI/min |
| TTS | Azure Neerja (via VAPI) | bundled in VAPI/min |
| VAPI platform | VAPI | ~$0.05/min |
| **Total** | | **~$0.08–0.12 / minute** |

A typical navigation command (10–15 seconds): **~$0.015–0.03 per interaction**

See `VOICE_AI_COST_ANALYSIS.md` for the full breakdown vs the browser-native alternative.
