/** @type {import('next').NextConfig} */

// Backend origin the /api and /auth proxies forward to. Override per environment
// with BACKEND_URL (e.g. http://127.0.0.1:5050 locally / same-box on EC2, or the
// internal service URL if frontend and backend run on different hosts).
const BACKEND_URL = process.env.BACKEND_URL || 'http://127.0.0.1:5050'

const nextConfig = {
  typescript: {
    // TODO: set to false once the landing-page components shared across ~13
    // routes are extracted out of app/page.tsx (route files can't be component
    // libraries — that's the one outstanding strict-type error).
    ignoreBuildErrors: true,
  },
  images: {
    unoptimized: true,
  },
  allowedDevOrigins: ['spur-buckskin-agreeable.ngrok-free.dev'],
  async rewrites() {
    return [
      {
        source: '/api/:path*',
        destination: `${BACKEND_URL}/api/:path*` // Proxy to Backend API
      },
      {
        source: '/auth/:path*',
        destination: `${BACKEND_URL}/auth/:path*` // Proxy to Backend Auth Webhooks
      },
      {
        source: '/promise-score/:path*',
        destination: `${BACKEND_URL}/promise-score/:path*` // Promise Score (un-prefixed backend route)
      }
    ]
  }
}

export default nextConfig
