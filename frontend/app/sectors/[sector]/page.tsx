import { SectorDetailView } from "@/components/sector-detail-view";

export default async function SectorPage({ params }: { params: Promise<{ sector: string }> }) {
  const resolvedParams = await params;
  return <SectorDetailView sectorSlug={resolvedParams.sector} />;
}
