import { AppSidebar } from "@/components/app-sidebar";
import { NewsView } from "@/components/news-view";

export default function NewsPage() {
  return (
    <div className="min-h-screen bg-background">
      <AppSidebar />
      <main className="pl-16 lg:pl-64 p-4 lg:p-6">
        <NewsView />
      </main>
    </div>
  );
}
