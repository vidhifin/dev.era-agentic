# Promise vs Delivery Tracker — Integration Guide
## FinRptAnalyser | Full-Stack Integration Manual

---

## Architecture Overview

```
Your Existing Project (Next.js 15 + Supabase)
│
├── app/
│   ├── bharatwealth/              ← existing
│   ├── stock-news/                ← existing
│   ├── query-builder/             ← existing
│   ├── networth/                  ← existing
│   └── promise-tracker/  ← NEW MODULE (copy from this package)
│       └── page.tsx
│
├── components/
│   └── promise-tracker/  ← NEW (copy entire directory)
│
├── lib/
│   └── promise-tracker/  ← NEW (copy entire directory)
│
└── app/api/
    └── promise-tracker/  ← NEW (copy entire directory)
```

---

## Step 1: Copy Module Files

Copy the following directories into your existing Next.js project root:

```bash
# From this package root:
cp -r src/app/promise-tracker        your-project/app/
cp -r src/app/api/promise-tracker    your-project/app/api/
cp -r src/components/promise-tracker your-project/components/
cp -r src/lib/promise-tracker        your-project/lib/
```

---

## Step 2: Install Dependencies

Run in your project root:

```bash
npm install \
  @anthropic-ai/sdk \
  openai \
  @supabase/supabase-js \
  pdf-parse \
  react-dropzone \
  recharts \
  jspdf \
  jspdf-autotable

# Type definitions
npm install --save-dev \
  @types/pdf-parse \
  @types/jspdf
```

You likely already have: `@supabase/supabase-js`, `recharts`, shadcn/ui components.

---

## Step 3: Supabase Database Setup

### 3a. Run the schema migration

In your Supabase SQL editor, run the complete schema file:

```
database/schema.sql
```

Make sure these PostgreSQL extensions are enabled first:
```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
```

### 3b. Enable pgvector
In Supabase dashboard → Database → Extensions → Search "vector" → Enable

### 3c. Verify tables were created
```sql
SELECT table_name FROM information_schema.tables 
WHERE table_schema = 'public' 
AND table_name LIKE 'pvd_%'
ORDER BY table_name;
```

Expected tables:
- pvd_companies
- pvd_documents
- pvd_document_chunks
- pvd_promises
- pvd_actuals
- pvd_promise_actuals
- pvd_auditor_comments
- pvd_related_party_transactions
- pvd_unusual_events
- pvd_credibility_scores
- pvd_chat_sessions
- pvd_chat_messages
- pvd_ingestion_jobs

---

## Step 4: Environment Variables

Add to your `.env.local`:

```env
# Already in your project (verify these exist):
NEXT_PUBLIC_SUPABASE_URL=https://your-project.supabase.co
NEXT_PUBLIC_SUPABASE_ANON_KEY=eyJ...
SUPABASE_SERVICE_ROLE_KEY=eyJ...   # Required for server-side ops

# New additions:
OPENAI_API_KEY=sk-...               # For text-embedding-3-small embeddings
ANTHROPIC_API_KEY=sk-ant-...        # For Claude Opus analysis chains
```

**Important:** The module uses:
- OpenAI for embeddings (text-embedding-3-small, cheapest option: ~$0.02/1M tokens)
- Anthropic Claude Opus for the 4 analysis chains (promise extraction, auditor analysis, RPT analysis, insight generation)

You can swap to other models by editing the chain files in `lib/promise-tracker/chains/`.

---

## Step 5: Verify shadcn/ui Components

This module uses these shadcn/ui components. Install any missing ones:

```bash
npx shadcn@latest add \
  tabs \
  card \
  badge \
  button \
  input \
  select \
  progress \
  scroll-area \
  separator
```

---

## Step 6: Add Navigation Link

Add a navigation link to your existing sidebar/navbar:

```tsx
// In your main navigation component
import { TrendingUp } from 'lucide-react';

// Add this nav item:
{
  href:  '/promise-tracker',
  label: 'Promise Tracker',
  icon:  TrendingUp,
  description: 'Management credibility & governance analysis',
}
```

---

## Step 7: Verify Import Paths

The module uses these import aliases — verify they match your `tsconfig.json`:

```json
// tsconfig.json — should have:
{
  "compilerOptions": {
    "paths": {
      "@/*": ["./src/*"]  // or "./*" depending on your structure
    }
  }
}
```

If your project uses a different alias (e.g., `~/`), do a find-and-replace:
```bash
find src/lib/promise-tracker src/components/promise-tracker src/app/api/promise-tracker \
  -name "*.ts" -o -name "*.tsx" | \
  xargs sed -i 's|@/lib/promise-tracker|~/lib/promise-tracker|g'
```

---

## Step 8: Test the Integration

### 8a. Start dev server
```bash
npm run dev
```

### 8b. Navigate to the module
```
http://localhost:3000/promise-tracker
```

### 8c. Test document ingestion
Use the Documents tab to paste a sample earnings call transcript text.

### 8d. Test chat
After ingestion, go to Chat tab and ask:
*"What did management say about revenue guidance?"*

### 8e. Test API directly
```bash
curl -X POST http://localhost:3000/api/promise-tracker/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "test", "company_symbol": "TCS"}'
```

---

## Step 9: Production Considerations

### 9a. Ingestion job queue (recommended)
For large document ingestion, move to an async queue:
- Use Supabase Edge Functions triggered by the `pvd_ingestion_jobs` table insert
- Or use a background worker (e.g., BullMQ on Redis)

The current implementation is synchronous (fine for files <50 pages).

### 9b. Supabase RLS (Row Level Security)
Enable RLS in production. Add policies like:
```sql
-- Example: users can only see their own company analyses
CREATE POLICY "Users see all pvd_companies" ON pvd_companies
  FOR SELECT USING (true);  -- or restrict to authenticated users
```

### 9c. Cost optimization
- Embeddings: Cache embeddings, never re-embed the same chunk
- LLM calls: The 4 chains run per document ingest. For large documents, consider batching
- Estimated cost per document: ~$0.05-0.20 depending on document length

### 9d. Recharts SSR
Add dynamic import to avoid SSR issues with Recharts:
```tsx
// In DashboardTab.tsx, if you get hydration errors:
const DashboardTab = dynamic(() => import('./tabs/DashboardTab'), { ssr: false });
```

### 9e. React Dropzone
`react-dropzone` requires client-side rendering. The `'use client'` directive in DocumentsTab handles this.

---

## Module File Structure (Complete)

```
promise-vs-delivery-tracker/
├── INTEGRATION.md                          ← This file
├── database/
│   └── schema.sql                          ← Run in Supabase
├── test-cases/
│   └── sample-queries.md                   ← 10 test queries
└── src/
    ├── lib/
    │   └── promise-tracker/
    │       ├── types.ts                    ← All TypeScript types
    │       ├── supabase-client.ts          ← DB helpers
    │       ├── rag/
    │       │   ├── embeddings.ts           ← OpenAI embeddings
    │       │   ├── ingestion.ts            ← Full RAG pipeline
    │       │   └── retrieval.ts            ← Vector search + context builder
    │       └── chains/
    │           ├── promise-extractor.ts    ← Chain 1: Extract guidance
    │           ├── auditor-analyzer.ts     ← Chain 2: Analyse auditor reports
    │           ├── rpt-extractor.ts        ← Chain 3: Extract & score RPTs
    │           └── insight-generator.ts   ← Chain 4: Generate insights + scoring
    ├── app/
    │   ├── promise-tracker/
    │   │   └── page.tsx                   ← Main page (5-tab layout)
    │   └── api/promise-tracker/
    │       ├── chat/route.ts              ← POST /api/promise-tracker/chat
    │       ├── ingest/route.ts            ← POST /api/promise-tracker/ingest
    │       ├── dashboard/route.ts         ← GET /api/promise-tracker/dashboard
    │       ├── documents/route.ts         ← GET /api/promise-tracker/documents
    │       └── export/route.ts            ← GET /api/promise-tracker/export
    └── components/promise-tracker/
        └── tabs/
            ├── ChatTab.tsx               ← RAG chat with source citations
            ├── DashboardTab.tsx          ← Scores, charts, insights
            ├── TimelineTab.tsx           ← Quarter-by-quarter timeline
            ├── RedFlagsTab.tsx           ← Auditor/RPT/Unusual events
            └── DocumentsTab.tsx         ← Ingest + view documents
```

---

## Extending the Module

### Add a new company
Companies are auto-created on first ingest. Just ingest a document with the company symbol.

### Add actual financial results
After ingesting a quarterly press release, the system automatically:
1. Extracts promises from MD&A guidance sections
2. Maps them to prior period promises
3. Computes delivery scores
4. Updates credibility scores

### Add BSE/NSE auto-pull
Extend `DocumentsTab.tsx` to auto-fetch filings from:
- BSE API: `https://api.bseindia.com/BseIndiaAPI/api/AnnGetData/w`
- NSE bulk download: `https://www.nseindia.com/api/corporates-financial-results`

### Integrate with existing BharatWealth
Pass the `companyId` or `symbol` from your existing stock pages to the Promise Tracker:
```tsx
// In your stock detail page
import { ChatTab } from '@/components/promise-tracker/tabs/ChatTab';

// Embed the chat directly in your existing stock page
<ChatTab symbol={ticker} companyName={companyName} />
```

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `vector extension not found` | Enable pgvector in Supabase Dashboard → Database → Extensions |
| `OPENAI_API_KEY missing` | Add to `.env.local` and restart dev server |
| `Embeddings dimension mismatch` | Delete old chunks if you changed embedding model |
| `Chat returns empty sources` | Ensure documents are ingested with status='completed' first |
| `PDF parsing fails` | Install `pdf-parse`: `npm install pdf-parse` |
| `react-dropzone SSR error` | Ensure `'use client'` is at top of DocumentsTab.tsx |
| `Recharts SSR warning` | Wrap chart components in `dynamic(() => ..., { ssr: false })` |

---

*Built for FinRptAnalyser — India's most powerful equity research & governance analysis platform.*
