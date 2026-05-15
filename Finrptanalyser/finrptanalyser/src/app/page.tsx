import Link from "next/link";

export default function Home() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-[#f5f6f8] text-[#1a1f36]">
      <div className="text-center max-w-2xl px-6">
        <div className="mb-6 flex justify-center">
          <div className="flex h-20 w-20 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-purple-600 text-4xl shadow-sm">
            📊
          </div>
        </div>
        <h1 className="mb-3 text-4xl font-bold tracking-tight">FinRptAnalyser</h1>
        <p className="mb-8 text-lg text-[#6e7891]">
          India&apos;s most powerful management credibility &amp; governance analysis platform for listed companies.
        </p>
        <div className="flex flex-col sm:flex-row gap-4 justify-center">
          <Link
            href="/promise-tracker"
            className="rounded-xl bg-indigo-600 px-8 py-3 font-semibold text-white hover:bg-indigo-700 transition-colors shadow-sm"
          >
            🚀 Open Promise vs Delivery Tracker
          </Link>
        </div>
        <p className="mt-8 text-sm text-[#9ca3af]">
          Add your API keys to <code className="text-indigo-500 bg-white border border-[#e1e4e8] px-1.5 py-0.5 rounded text-xs">.env.local</code> and run the Supabase schema to get started.
        </p>
      </div>
    </div>
  );
}
