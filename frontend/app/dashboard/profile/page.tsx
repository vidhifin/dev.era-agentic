"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";
import { User, Mail, Calendar, LogOut, Shield, Activity, Edit2, ArrowLeft } from "lucide-react";
import Link from "next/link";

function ProfileContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [user, setUser] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [backInfo, setBackInfo] = useState({ url: "/dashboard", text: "Back to Dashboard" });

  useEffect(() => {
    if (searchParams.get("from") === "home") {
      setBackInfo({ url: "/", text: "Back to Home Page" });
    } else if (document.referrer) {
      try {
        const refUrl = new URL(document.referrer);
        if (refUrl.pathname === "/") {
          setBackInfo({ url: "/", text: "Back to Home Page" });
        }
      } catch (e) {}
    }
  }, [searchParams]);

  useEffect(() => {
    const fetchUser = async () => {
      const token = localStorage.getItem("era_token");
      if (!token) {
        router.push("/login");
        return;
      }
      try {
        const res = await fetch("/api/auth/me", {
          headers: { "Authorization": `Bearer ${token}` }
        });
        if (res.ok) {
          const userData = await res.json();
          setUser(userData);
        } else {
          router.push("/login");
        }
      } catch (e) {
        router.push("/login");
      }
      setLoading(false);
    };
    fetchUser();
  }, [router]);

  const handleLogout = async () => {
    localStorage.removeItem("era_token");
    localStorage.removeItem("user");
    router.push("/login");
  };

  if (loading) {
    return (
      <div className="flex h-[calc(100vh-4rem)] items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-4 border-primary border-t-transparent" />
      </div>
    );
  }

  if (!user) return null;

  return (
    <div className="p-6 max-w-4xl mx-auto space-y-8 animate-in fade-in duration-500">
      <div className="flex flex-col gap-4">
        <Link href={backInfo.url} className="inline-flex items-center gap-2 text-sm text-muted-foreground hover:text-foreground transition-colors w-fit">
          <ArrowLeft className="h-4 w-4" />
          {backInfo.text}
        </Link>
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Your Profile</h1>
          <p className="text-muted-foreground mt-2">
            Manage your personal information and account settings
          </p>
        </div>
      </div>

      <div className="grid gap-6 md:grid-cols-3">
        {/* Profile Card */}
        <div className="md:col-span-1 space-y-6">
          <div className="glass-card p-6 flex flex-col items-center text-center space-y-4 relative overflow-hidden group">
            {/* Background Glow */}
            <div className="absolute inset-0 bg-gradient-to-b from-primary/10 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-500" />
            
            <div className="relative">
              <div className="h-24 w-24 rounded-full bg-primary/20 flex items-center justify-center border-4 border-background shadow-xl">
                <User className="h-10 w-10 text-primary" />
              </div>
              <button className="absolute bottom-0 right-0 p-2 bg-accent text-accent-foreground rounded-full shadow-lg hover:scale-105 transition-transform">
                <Edit2 className="h-3 w-3" />
              </button>
            </div>
            
            <div>
              <h2 className="text-xl font-bold">{user.name || "ERA Investor"}</h2>
              <p className="text-sm text-muted-foreground mt-1 flex items-center justify-center gap-1">
                <Shield className="h-3 w-3 text-emerald-500" />
                Verified Member
              </p>
            </div>
            
            <div className="w-full pt-4 border-t border-border/50">
              <div className="flex justify-between items-center text-sm">
                <span className="text-muted-foreground">Status</span>
                <span className="font-medium text-emerald-500 bg-emerald-500/10 px-2 py-0.5 rounded-full">Active</span>
              </div>
            </div>
          </div>
        </div>

        {/* Details Card */}
        <div className="md:col-span-2 space-y-6">
          <div className="glass-card p-6">
            <h3 className="text-lg font-semibold mb-6 flex items-center gap-2">
              <Activity className="h-5 w-5 text-primary" />
              Account Details
            </h3>
            
            <div className="space-y-6">
              <div className="space-y-2">
                <Label>Full Name</Label>
                <div className="relative">
                  <User className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                  <Input 
                    disabled 
                    value={user.name || "Not provided"} 
                    className="pl-10 bg-secondary/30 border-border/50"
                  />
                </div>
              </div>
              
              <div className="space-y-2">
                <Label>Contact Detail</Label>
                <div className="relative">
                  <Mail className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                  <Input 
                    disabled 
                    value={user.email || user.phone || "Not provided"} 
                    className="pl-10 bg-secondary/30 border-border/50"
                  />
                </div>
              </div>
            </div>

            <div className="mt-8 pt-6 border-t border-border/50 flex justify-end gap-4">
              <Button variant="outline" onClick={handleLogout} className="border-destructive/50 text-destructive hover:bg-destructive hover:text-destructive-foreground">
                <LogOut className="h-4 w-4 mr-2" />
                Sign Out
              </Button>
              <Button className="bg-primary hover:bg-primary/90 text-primary-foreground">
                Save Changes
              </Button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function ProfilePage() {
  return (
    <Suspense
      fallback={
        <div className="flex h-[calc(100vh-4rem)] items-center justify-center">
          <div className="h-8 w-8 animate-spin rounded-full border-4 border-primary border-t-transparent" />
        </div>
      }
    >
      <ProfileContent />
    </Suspense>
  );
}
