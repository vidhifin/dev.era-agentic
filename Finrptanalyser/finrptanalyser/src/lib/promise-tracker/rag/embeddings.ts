// ============================================================
// Promise vs Delivery Tracker — Embeddings
// Uses OpenAI text-embedding-3-small (1536 dims, cost-efficient)
// ============================================================
import OpenAI from 'openai';

const MODEL = 'text-embedding-3-small';
const BATCH_SIZE = 100;  // OpenAI allows up to 2048 inputs per request

let _openai: OpenAI | null = null;

function getOpenAI(): OpenAI {
  if (!_openai) {
    const apiKey = process.env.OPENAI_API_KEY;
    if (!apiKey) throw new Error('[Embeddings] OPENAI_API_KEY env var is missing');
    _openai = new OpenAI({ apiKey });
  }
  return _openai;
}

/**
 * Embed a single string. Returns a 1536-dimension float array.
 */
export async function embedText(text: string): Promise<number[]> {
  const clean = text.replace(/\n+/g, ' ').trim();
  if (!clean) return new Array(1536).fill(0);

  const ai = getOpenAI();
  const response = await ai.embeddings.create({
    model: MODEL,
    input: clean,
  });

  return response.data[0].embedding;
}

/**
 * Embed multiple strings in batches.
 * Returns an array of float arrays, same order as input.
 */
export async function embedBatch(texts: string[]): Promise<number[][]> {
  if (!texts.length) return [];

  const cleaned = texts.map(t => t.replace(/\n+/g, ' ').trim() || ' ');
  const results: number[][] = new Array(cleaned.length);

  for (let i = 0; i < cleaned.length; i += BATCH_SIZE) {
    const batch = cleaned.slice(i, i + BATCH_SIZE);
    const ai = getOpenAI();

    const response = await ai.embeddings.create({
      model: MODEL,
      input: batch,
    });

    response.data.forEach((item, j) => {
      results[i + j] = item.embedding;
    });

    // Respect rate limits — short pause between batches
    if (i + BATCH_SIZE < cleaned.length) {
      await sleep(200);
    }
  }

  return results;
}

/** Cosine similarity between two vectors (for offline testing) */
export function cosineSimilarity(a: number[], b: number[]): number {
  if (a.length !== b.length) throw new Error('Vector length mismatch');
  let dot = 0, normA = 0, normB = 0;
  for (let i = 0; i < a.length; i++) {
    dot   += a[i] * b[i];
    normA += a[i] * a[i];
    normB += b[i] * b[i];
  }
  return dot / (Math.sqrt(normA) * Math.sqrt(normB) + 1e-9);
}

function sleep(ms: number) {
  return new Promise(resolve => setTimeout(resolve, ms));
}
