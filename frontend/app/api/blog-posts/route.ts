import { NextRequest, NextResponse } from 'next/server'
import { BLOG_POSTS, type BlogPost } from '@/lib/blog-data'

// Set BACKEND_URL in Vercel env vars → points to your EC2 Flask instance
const BACKEND = process.env.BACKEND_URL?.replace(/\/$/, '') ?? ''

async function fetchFromEC2(category?: string): Promise<BlogPost[]> {
  if (!BACKEND) return []
  const url = category
    ? `${BACKEND}/api/blogs?limit=100&category=${encodeURIComponent(category)}`
    : `${BACKEND}/api/blogs?limit=100`
  try {
    const res = await fetch(url, {
      next: { revalidate: 60 },                 // Vercel edge caches for 60 s
      signal: AbortSignal.timeout(5_000),        // don't hang if EC2 is slow
    })
    if (!res.ok) return []
    const data = await res.json()
    return (data.blogs ?? []) as BlogPost[]
  } catch {
    return []
  }
}

export async function GET(req: NextRequest) {
  const { searchParams } = new URL(req.url)
  const category = searchParams.get('category') ?? undefined

  // Primary: EC2 Flask backend (live automated posts)
  const ec2Posts = await fetchFromEC2(category)

  // Fallback: hardcoded static posts (shown when EC2 is unreachable)
  const ec2Slugs = new Set(ec2Posts.map((p) => p.slug))
  const staticFallback = BLOG_POSTS.filter((p) =>
    !ec2Slugs.has(p.slug) && (!category || p.category === category)
  )

  const all = [...ec2Posts, ...staticFallback].sort(
    (a, b) => new Date(b.published_at).getTime() - new Date(a.published_at).getTime()
  )

  return NextResponse.json(
    { blogs: all, total: all.length, limit: all.length, offset: 0 },
    { headers: { 'Cache-Control': 'public, s-maxage=60, stale-while-revalidate=300' } }
  )
}
