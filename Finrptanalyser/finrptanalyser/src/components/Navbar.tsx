'use client';

// ============================================================
// Shared Navigation Bar — FinRptAnalyser
// Used on the /learn route and its sub-pages.
// Promise Tracker retains its own inline header.
// ============================================================
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { TrendingUp, BookOpen, BarChart2 } from 'lucide-react';

export function Navbar() {
  const pathname = usePathname();

  const linkClass = (prefix: string) =>
    `text-sm font-medium transition-colors ${
      pathname.startsWith(prefix)
        ? 'text-indigo-600'
        : 'text-gray-500 hover:text-indigo-600'
    }`;

  return (
    <nav className="border-b border-[#e1e4e8] bg-white shadow-sm sticky top-0 z-20">
      <div className="mx-auto max-w-7xl px-4 py-3 flex items-center justify-between">
        {/* Brand */}
        <Link href="/" className="flex items-center gap-2 group">
          <div className="w-8 h-8 bg-indigo-600 rounded-lg flex items-center justify-center shadow-sm group-hover:bg-indigo-700 transition-colors">
            <TrendingUp className="w-4 h-4 text-white" />
          </div>
          <span className="font-semibold text-[#1a1f36] text-sm tracking-tight">
            FinRptAnalyser
          </span>
        </Link>

        {/* Nav links */}
        <div className="flex items-center gap-6">
          <Link
            href="/promise-tracker"
            className={`${linkClass('/promise-tracker')} flex items-center gap-1.5`}
          >
            <BarChart2 className="w-4 h-4" />
            Promise Tracker
          </Link>

          <Link
            href="/learn"
            className={`${linkClass('/learn')} flex items-center gap-1.5`}
          >
            <BookOpen className="w-4 h-4" />
            Learn
          </Link>
        </div>
      </div>
    </nav>
  );
}
