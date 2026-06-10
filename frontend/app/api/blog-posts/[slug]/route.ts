import { NextRequest, NextResponse } from 'next/server'
import { BLOG_POSTS } from '@/lib/blog-data'

const BACKEND = process.env.BACKEND_URL?.replace(/\/$/, '') ?? ''

async function fetchFromEC2(slug: string) {
  if (!BACKEND) return null
  try {
    const res = await fetch(`${BACKEND}/api/blogs/${encodeURIComponent(slug)}`, {
      next: { revalidate: 3600 },
      signal: AbortSignal.timeout(5_000),
    })
    if (!res.ok) return null
    return res.json()
  } catch {
    return null
  }
}

// Next.js 15+: params is a Promise — must be awaited
export async function GET(
  _req: NextRequest,
  { params }: { params: Promise<{ slug: string }> }
) {
  const { slug } = await params

  // 1. Try EC2 backend (live posts from automation)
  const ec2Post = await fetchFromEC2(slug)
  if (ec2Post) {
    return NextResponse.json(ec2Post, {
      headers: { 'Cache-Control': 'public, s-maxage=3600, stale-while-revalidate=86400' },
    })
  }

  // 2. Fall back to static hardcoded posts
  const post = BLOG_POSTS.find((p) => p.slug === slug)
  if (!post) {
    return NextResponse.json({ error: 'Post not found' }, { status: 404 })
  }
  return NextResponse.json(post, {
    headers: { 'Cache-Control': 'public, s-maxage=3600, stale-while-revalidate=86400' },
  })
}
