# Voice AI: Cost Analysis & VAPI Comparison

## 1. Current Implementation Cost (What We Built)

The current stack uses **three APIs**: GPT-4o-mini for the brain, and two **free browser-native APIs** for voice.

| Component | API Used | Cost |
|-----------|----------|------|
| Speech-to-Text | `webkitSpeechRecognition` (browser) | **$0.00** |
| AI Brain | OpenAI `gpt-4o-mini` | Pay-per-token |
| Text-to-Speech | `window.speechSynthesis` (browser) | **$0.00** |

### GPT-4o-mini Pricing
| | Rate |
|--|--|
| Input tokens | $0.150 / 1M tokens |
| Output tokens | $0.600 / 1M tokens |

### Cost Per Voice Query (estimated)

Each query sends: ~450 tokens (system prompt) + ~20 tokens (user voice) + ~75 tokens response.

> **≈ $0.00013 per query** (~0.013 cents)

### Monthly Cost at Scale

| Monthly Queries | Monthly Cost |
|----------------|-------------|
| 1,000 | **$0.13** |
| 10,000 | **$1.30** |
| 50,000 | **$6.50** |
| 100,000 | **$13.00** |

**Bottom line: essentially free at any realistic scale for ERA.**

---

## 2. VAPI — What It Is

[VAPI](https://vapi.ai) is a managed Voice AI platform. Instead of stitching together browser APIs, you hand everything to VAPI: it handles STT, LLM, TTS, real-time streaming, and conversation management over a WebSocket connection. Think of it as "Twilio for Voice AI."

### VAPI Pricing Model

VAPI bills **per minute of conversation** (not per query). The bill has four layers:

| Layer | Provider | Cost / Minute |
|-------|----------|--------------|
| VAPI Platform fee | VAPI | ~$0.05 |
| Speech-to-Text | Deepgram Nova-2 | ~$0.006 |
| LLM | GPT-4o-mini | ~$0.003 |
| Text-to-Speech | ElevenLabs / Cartesia | ~$0.05–$0.15 |
| **Total** | | **~$0.11–$0.21 / min** |

### Cost Per Interaction

A typical voice query takes 30–45 seconds (user speaks 5s, AI responds 15s, dead air).

| Interaction Length | Cost |
|-------------------|------|
| 30 seconds | ~$0.06–$0.11 |
| 60 seconds | ~$0.11–$0.21 |

### Monthly Cost at Scale (VAPI)

Assuming avg. 45-second interactions:

| Monthly Queries | Monthly Cost |
|----------------|-------------|
| 1,000 | **~$75–$160** |
| 10,000 | **~$750–$1,600** |
| 50,000 | **~$3,750–$8,000** |
| 100,000 | **~$7,500–$16,000** |

---

## 3. Head-to-Head Comparison

| Feature | Our Build | VAPI |
|---------|-----------|------|
| **Cost / query** | ~$0.00013 | ~$0.08–$0.15 |
| **Cost at 10k/mo** | ~$1.30 | ~$750–$1,600 |
| **Setup complexity** | Low | Medium (WebSocket + SDK) |
| **Vendor lock-in** | None | High |
| **STT quality** | Browser-dependent (Chrome: good, Safari: broken) | Deepgram — excellent |
| **TTS voice quality** | Robotic OS voice | ElevenLabs / Cartesia — natural, expressive |
| **Latency (first word)** | 800ms–1.5s | 300–600ms (streaming) |
| **Multi-turn memory** | No (single query) | Yes (full conversation context) |
| **Interruption handling** | No | Yes (barge-in detection) |
| **Background noise** | Poor | Good (Deepgram VAD) |
| **Phone call support** | No | Yes |
| **Browser support** | Chrome / Edge only | All browsers |
| **Audio privacy** | 100% local | Audio sent to VAPI/Deepgram |
| **Offline capable** | STT/TTS yes, LLM no | No |
| **Analytics / transcripts** | Manual | Built-in dashboard |
| **Custom wake word** | No | No |

---

## 4. VAPI Pros & Cons

### ✅ Pros

- **Streaming latency** — sub-400ms first-word response using WebSocket streaming; feels conversational
- **Natural TTS voices** — ElevenLabs, Cartesia, and PlayHT integrations sound human, not robotic
- **Production-grade STT** — Deepgram Nova-2 handles accents, noise, and fast speech far better than Chrome's built-in
- **Multi-turn conversations** — VAPI maintains context across the entire call; our build resets each query
- **Barge-in / interruption** — user can cut the AI off mid-sentence; our build doesn't support this
- **All browsers** — works in Safari, Firefox, mobile; our `webkitSpeechRecognition` breaks on all of these
- **Phone numbers** — can assign a real phone number that calls your AI agent
- **Built-in dashboard** — call logs, transcripts, latency metrics, error rates
- **Managed infra** — no AudioContext or MediaStream management in your code; all that complexity disappears
- **Easy voice switching** — swap ElevenLabs voice IDs without code changes

### ❌ Cons

- **Cost** — ~600–1,000× more expensive than our current build at the same query volume
- **Vendor lock-in** — your entire voice layer depends on VAPI's uptime, pricing, and API stability
- **Audio leaves the browser** — raw mic audio goes to VAPI → Deepgram servers; relevant for financial data privacy
- **Integration complexity** — requires a VAPI SDK, WebSocket event handling, and server-side secret management
- **Overkill for a nav assistant** — VAPI's strengths (phone calls, multi-turn, noise handling) don't matter for "take me to the screener"
- **No offline mode** — entirely cloud-dependent
- **Minimum monthly spend** — VAPI has a free tier cap; real usage gets expensive fast
- **Less control** — can't tune the STT model, tweak audio processing, or own the pipeline

---

## 5. Verdict for ERA

| Scenario | Recommendation |
|----------|---------------|
| Current ERA navigation assistant | **Keep our build** — it does the job at near-zero cost |
| ERA wants natural AI conversation (e.g. full research Q&A voice mode) | Consider VAPI |
| ERA goes B2B / phone-based advisory | VAPI is the right call |
| ERA hits Safari/Firefox STT issues | VAPI solves it; or use Whisper via API as a drop-in STT upgrade |

### The cheapest STT upgrade path (if needed)

If browser STT quality becomes an issue, replace `webkitSpeechRecognition` with **OpenAI Whisper** (`whisper-1`):

- Cost: **$0.006 / minute** of audio
- A 10-second voice query costs **$0.001**
- Full stack cost with Whisper: ~$0.0012 per query — still 100× cheaper than VAPI
- Works in all browsers (you send an audio blob to your own API route)
