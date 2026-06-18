import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { COMPETITORS, getCompetitor } from "@/lib/comparison-data";
import { CompareView } from "@/components/compare-view";

export function generateStaticParams() {
  return COMPETITORS.map((c) => ({ slug: c.slug }));
}

export async function generateMetadata(
  { params }: { params: Promise<{ slug: string }> }
): Promise<Metadata> {
  const { slug } = await params;
  const c = getCompetitor(slug);
  if (!c) return { title: "Compare | Intrynsic" };
  return {
    title: c.metaTitle,
    description: c.metaDescription,
    alternates: { canonical: `/compare/${c.slug}` },
    openGraph: {
      title: c.metaTitle,
      description: c.metaDescription,
      url: `/compare/${c.slug}`,
    },
  };
}

export default async function ComparePage(
  { params }: { params: Promise<{ slug: string }> }
) {
  const { slug } = await params;
  const c = getCompetitor(slug);
  if (!c) notFound();
  return <CompareView c={c} />;
}
