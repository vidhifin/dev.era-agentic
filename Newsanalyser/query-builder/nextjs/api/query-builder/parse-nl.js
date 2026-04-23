/**
 * /api/query-builder/parse-nl
 *
 * POST { query: string, useLLM?: boolean }
 * →   { structured, sql, params, explain, confidence, source }
 */

import { parseNLQuery, buildSQL } from '../../lib/queryParser.js';

export const config = { runtime: 'nodejs' };

export default async function handler(req, res) {
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }

  const { query, useLLM = false } = req.body || {};

  if (!query || typeof query !== 'string' || !query.trim()) {
    return res.status(400).json({ error: 'query is required' });
  }

  if (query.length > 2000) {
    return res.status(400).json({ error: 'query too long (max 2000 chars)' });
  }

  try {
    const structured = await parseNLQuery(query.trim(), { useLLM });
    const { sql, params } = buildSQL(structured);

    return res.status(200).json({
      structured,
      sql,
      params,
      explain:    structured.explain,
      confidence: structured.confidence,
      source:     structured.source,
    });
  } catch (err) {
    console.error('[parse-nl] error:', err);
    return res.status(500).json({ error: err.message });
  }
}
