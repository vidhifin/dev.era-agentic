import { SYSTEM_PROMPT, buildSystemPrompt } from './prompt'

const NAVIGATE_TOOL = {
  type: 'function',
  async: false, // CRITICAL: Tells Vapi this is a client-side tool, not a server webhook
  // Only request-start — empty request-complete causes VAPI to stall
  messages: [
    { type: 'request-start', content: 'On it, taking you there now.' },
  ],
  function: {
    name: 'navigate',
    description:
      'Navigates the user to a specific page on the Intrynsic platform. Call this whenever the user asks to go somewhere, open a page, or access a feature.',
    parameters: {
      type: 'object',
      properties: {
        path: {
          type: 'string',
          description:
            'Exact URL path to navigate to. Must be one of: /, /dashboard, /screener, /valuation, /market-signals, /portfolio, /sector-hub, /ai-research, /macro, /learn, /news',
        },
      },
      required: ['path'],
    },
  },
}

// We only export the overrides now! The voice and model are handled in the Vapi Dashboard.
export function getAssistantOverrides(currentPath: string) {
  let memoryContext = ''
  if (typeof window !== 'undefined') {
    try {
      const memory = JSON.parse(localStorage.getItem('era_voice_memory') || '[]') as string[]
      if (memory.length > 0) {
        memoryContext = `\n\n## PAST MEMORY CONTEXT\nThe user has previously asked about or stated the following things in past sessions. Use this to personalize your answers:\n${memory.map(m => `- ${m}`).join('\n')}`
      }
    } catch (e) {
      console.error('Failed to load memory:', e)
    }
  }

  return {
    model: {
      // Forcefully correct invalid dashboard models (like "gpt-4.1")
      provider: 'openai',
      model: 'gpt-4o',
      // Overrides the dashboard prompt to inject the current page context AND past memory
      messages: [{ role: 'system' as const, content: buildSystemPrompt(currentPath) + memoryContext }],
      // Injects our locally coded navigation tool into the dashboard assistant
      tools: [NAVIGATE_TOOL],
    },
  }
}
