const fs = require('fs');
const path = require('path');

const filePath = path.join(__dirname, 'app', 'page.tsx');
let content = fs.readFileSync(filePath, 'utf8');

// 1. Ensure supabase is imported if not already. Actually it's already there on line 34 according to our earlier inspection, but let's be safe.
if (!content.includes('import { supabase } from "@/lib/supabase"')) {
  content = content.replace('import { useState } from "react";', 'import { useState, useEffect } from "react";\nimport { supabase } from "@/lib/supabase";');
} else if (!content.includes('useEffect')) {
  content = content.replace('import { useState } from "react";', 'import { useState, useEffect } from "react";');
}

// 2. Inject user state inside Navigation
const navStateCode = `function Navigation() {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [user, setUser] = useState<any>(null);

  useEffect(() => {
    supabase.auth.getUser().then(({ data }) => {
      if (data?.user) setUser(data.user);
    });
    
    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, session) => {
      setUser(session?.user || null);
    });
    return () => subscription.unsubscribe();
  }, []);`;

content = content.replace(/function Navigation\(\) {\s*const \[mobileMenuOpen, setMobileMenuOpen\] = useState\(false\);/, navStateCode);

// 3. Desktop CTA
const desktopCTARegex = /<div className="hidden items-center gap-3 md:flex">[\s\S]*?<\/div>/;
const desktopCTAReplacement = `<div className="hidden items-center gap-3 md:flex">
            {user ? (
              <>
                <div className="flex items-center gap-2 mr-2">
                  <div className="flex h-9 w-9 items-center justify-center rounded-full bg-primary/20 text-primary font-bold text-sm border border-primary/30">
                    {user.user_metadata?.full_name?.charAt(0).toUpperCase() || user.email?.charAt(0).toUpperCase() || "U"}
                  </div>
                  <div className="flex flex-col">
                    <span className="text-sm font-medium text-foreground">{user.user_metadata?.full_name || "User"}</span>
                  </div>
                </div>
                <Link href="/dashboard">
                  <Button className="bg-primary text-primary-foreground hover:bg-primary/90">
                    Dashboard
                  </Button>
                </Link>
              </>
            ) : (
              <>
                <Link href="/login">
                  <Button
                    variant="ghost"
                    className="text-muted-foreground hover:text-foreground"
                  >
                    Sign In
                  </Button>
                </Link>
                <Link href="/signup">
                  <Button className="bg-primary text-primary-foreground hover:bg-primary/90">
                    Get Started
                  </Button>
                </Link>
              </>
            )}
          </div>`;

content = content.replace(desktopCTARegex, desktopCTAReplacement);

// 4. Mobile CTA
const mobileCTARegex = /<div className="flex flex-col gap-3 pt-4">[\s\S]*?<\/div>\s*<\/div>/;
const mobileCTAReplacement = `<div className="flex flex-col gap-3 pt-4">
              {user ? (
                <>
                  <div className="flex items-center gap-3 px-2 py-1 mb-2">
                    <div className="flex h-10 w-10 items-center justify-center rounded-full bg-primary/20 text-primary font-bold text-md border border-primary/30">
                      {user.user_metadata?.full_name?.charAt(0).toUpperCase() || user.email?.charAt(0).toUpperCase() || "U"}
                    </div>
                    <div>
                      <div className="text-sm font-medium text-foreground">{user.user_metadata?.full_name || "User"}</div>
                      <div className="text-xs text-muted-foreground">{user.email}</div>
                    </div>
                  </div>
                  <Link href="/dashboard" className="w-full">
                    <Button className="w-full bg-primary text-primary-foreground">
                      Dashboard
                    </Button>
                  </Link>
                </>
              ) : (
                <>
                  <Link href="/login" className="w-full">
                    <Button variant="outline" className="w-full">
                      Sign In
                    </Button>
                  </Link>
                  <Link href="/signup" className="w-full">
                    <Button className="w-full bg-primary text-primary-foreground">
                      Get Started
                    </Button>
                  </Link>
                </>
              )}
            </div>
          </div>`;

content = content.replace(mobileCTARegex, mobileCTAReplacement);

fs.writeFileSync(filePath, content);
console.log("Updated page.tsx with user auth state successfully.");
