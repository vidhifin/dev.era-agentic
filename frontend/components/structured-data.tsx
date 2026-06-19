// Site-wide JSON-LD structured data. Helps search engines and AI answer engines
// (Google AI Overviews, ChatGPT/Perplexity/Gemini retrieval) understand what
// Intrynsic is as an *entity* — what it does, who makes it, and how to search it.
// Rendered once in the root layout. Server-safe (no client APIs).

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://intrynsic.ai";

const ORG_ID = `${SITE_URL}/#organization`;
const SITE_ID = `${SITE_URL}/#website`;
const APP_ID = `${SITE_URL}/#software`;

const DESC =
  "AI-driven equity research for the Indian stock market (NSE & BSE). Transparent intrinsic-value models, an AI research agent over annual reports and earnings calls, screening, and portfolio intelligence for 5,000+ companies.";

const graph = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "Organization",
      "@id": ORG_ID,
      name: "Intrynsic",
      alternateName: ["Intrynsic.ai", "Fintervue"],
      url: SITE_URL,
      logo: `${SITE_URL}/icon.png`,
      description: DESC,
      foundingLocation: { "@type": "Place", address: { "@type": "PostalAddress", addressCountry: "IN" } },
      areaServed: { "@type": "Country", name: "India" },
      sameAs: [
        "https://www.instagram.com/fintervue/",
        "https://in.linkedin.com/company/fintervue",
        "https://www.youtube.com/@Fintervue",
      ],
    },
    {
      "@type": "WebSite",
      "@id": SITE_ID,
      url: SITE_URL,
      name: "Intrynsic",
      description: DESC,
      publisher: { "@id": ORG_ID },
      inLanguage: "en-IN",
    },
    {
      "@type": "SoftwareApplication",
      "@id": APP_ID,
      name: "Intrynsic",
      applicationCategory: "FinanceApplication",
      operatingSystem: "Web",
      url: SITE_URL,
      description: DESC,
      publisher: { "@id": ORG_ID },
      featureList: [
        "Intrinsic value (DCF, DDM, P/E, P/B, EV/EBITDA, SOTP, Reverse DCF)",
        "AI research agent over annual reports, earnings calls and filings with citations",
        "Stock screening across 5,000+ NSE & BSE companies",
        "Portfolio and macro/sector intelligence",
        "Excel export of the full valuation trace",
      ],
      offers: {
        "@type": "Offer",
        price: "0",
        priceCurrency: "INR",
        description: "Free during private beta.",
      },
      audience: { "@type": "Audience", audienceType: "Retail and professional equity investors in India" },
    },
  ],
};

export function StructuredData() {
  return (
    <script
      type="application/ld+json"
      // JSON.stringify output is safe to inject; no user data is interpolated.
      dangerouslySetInnerHTML={{ __html: JSON.stringify(graph) }}
    />
  );
}
