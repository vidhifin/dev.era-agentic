/** @type {import('next').NextConfig} */
const nextConfig = {
  typescript: {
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
        destination: 'http://127.0.0.1:5050/api/:path*' // Proxy to Backend API
      },
      {
        source: '/auth/:path*',
        destination: 'http://127.0.0.1:5050/auth/:path*' // Proxy to Backend Auth Webhooks
      }
    ]
  }
}

export default nextConfig
