import type { Metadata, Viewport } from 'next'
import { Jost, Geist_Mono } from 'next/font/google'
import { Analytics } from '@vercel/analytics/next'
import { ThemeProvider } from '@/components/theme-provider'
import { ViewModeProvider } from '@/components/view-mode-provider'
import { VoiceAgent } from '@/components/voice-agent'
import { DisclaimerBar } from '@/components/disclaimer-bar'
import { GuestBanner } from '@/components/guest-banner'
import './globals.css'

// Jost = open-source geometric sans modelled on Futura (free; Futura itself is
// a commercial typeface we can't embed). Exposed as --font-jost and used for the
// primary sans + large display numbers across the app.
const jost = Jost({
  subsets: ["latin"],
  variable: '--font-jost'
});

const geistMono = Geist_Mono({
  subsets: ["latin"],
  variable: '--font-geist-mono'
});

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || 'https://intrynsic.ai'
const SITE_DESC = 'Bloomberg-terminal alternative for retail investors. Deep quantitative data mixed with qualitative AI research over Annual Reports, Earnings Calls, and Corporate Announcements.'

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: 'Intrynsic | Next-Gen Indian Stock Analytics',
    template: '%s | Intrynsic',
  },
  description: SITE_DESC,
  applicationName: 'Intrynsic',
  generator: 'v0.app',
  alternates: { canonical: '/' },
  openGraph: {
    type: 'website',
    siteName: 'Intrynsic',
    title: 'Intrynsic | Next-Gen Indian Stock Analytics',
    description: SITE_DESC,
    url: SITE_URL,
  },
  twitter: {
    card: 'summary_large_image',
    title: 'Intrynsic | Next-Gen Indian Stock Analytics',
    description: SITE_DESC,
  },
  icons: {
    // Intrynsic logo (green square + Activity pulse). SVG for modern browsers (crisp at
    // any size); PNG raster fallback for WebKit/Safari which doesn't render SVG
    // favicons (was showing the default "L" letter).
    icon: [
      { url: '/icon.png', type: 'image/png', sizes: '48x48' },
      { url: '/icon.svg', type: 'image/svg+xml' },
    ],
    shortcut: '/favicon.ico',
    apple: '/apple-icon.png',
  },
}

export const viewport: Viewport = {
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: '#ffffff' },
    { media: '(prefers-color-scheme: dark)', color: '#0a0a0f' },
  ],
  width: 'device-width',
  initialScale: 1,
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className={`${jost.variable} ${geistMono.variable} font-sans antialiased bg-background`}>
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{
            __html: JSON.stringify({
              "@context": "https://schema.org",
              "@type": "Organization",
              name: "Intrynsic",
              url: SITE_URL,
              description: SITE_DESC,
              applicationCategory: "FinanceApplication",
            }),
          }}
        />
        <ThemeProvider
          attribute="class"
          defaultTheme="dark"
          enableSystem={false}
          disableTransitionOnChange
        >
          <ViewModeProvider defaultMode="pro">
            <GuestBanner />
            {children}
            <VoiceAgent />
            <DisclaimerBar />
          </ViewModeProvider>
          {process.env.NODE_ENV === 'production' && <Analytics />}
        </ThemeProvider>
      </body>
    </html>
  )
}
