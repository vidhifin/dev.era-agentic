/**
 * db.js — PostgreSQL connection pool (singleton)
 *
 * Reads DATABASE_URL from environment.
 * Falls back gracefully in development if no DB is configured.
 */

import { Pool } from 'pg';

let _pool = null;

export function getPool() {
  if (_pool) return _pool;

  const connectionString = process.env.DATABASE_URL;

  if (!connectionString) {
    throw new Error(
      'DATABASE_URL is not set. Add it to .env.local.\n' +
      'Example: DATABASE_URL=postgresql://user:pass@localhost:5432/bharatwealth'
    );
  }

  _pool = new Pool({
    connectionString,
    max: 10,               // max connections in pool
    idleTimeoutMillis: 30000,
    connectionTimeoutMillis: 5000,
    ssl: process.env.DB_SSL === 'true'
      ? { rejectUnauthorized: false }
      : undefined,
  });

  _pool.on('error', (err) => {
    console.error('[db] Unexpected pool error:', err);
  });

  return _pool;
}
