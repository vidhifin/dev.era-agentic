"use client";

import { useEffect } from "react";

// Root error boundary. Catches unhandled errors that bubble past every nested
// boundary (it replaces Next's built-in "This page couldn't load" screen).
//
// The most common error here is a ChunkLoadError after a fresh deploy: a browser
// holding the previous build's HTML requests JS chunk filenames that no longer
// exist, so a dynamic import 404s. The page is fine — it just needs the new
// chunks. We auto-reload ONCE (guarded by sessionStorage so a genuinely broken
// build can't trigger an infinite reload loop) to recover silently.
function isChunkLoadError(err?: Error): boolean {
  const s = `${err?.name ?? ""} ${err?.message ?? ""}`;
  return /ChunkLoadError|Loading chunk [\d]+ failed|Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed/i.test(
    s,
  );
}

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    if (isChunkLoadError(error) && typeof window !== "undefined") {
      // Time-boxed guard: auto-reload once, but if we *just* reloaded and still
      // hit a chunk error (< 10s ago) the build is genuinely broken — stop
      // looping and show the UI. A later deploy in the same session recovers.
      const KEY = "era_chunk_reload_at";
      const last = Number(sessionStorage.getItem(KEY) || "0");
      if (Date.now() - last > 10_000) {
        sessionStorage.setItem(KEY, String(Date.now()));
        window.location.reload();
      }
    }
  }, [error]);

  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          minHeight: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          fontFamily:
            "ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif",
          background: "#0b0f17",
          color: "#e5e7eb",
          padding: "24px",
        }}
      >
        <div
          style={{
            maxWidth: 420,
            width: "100%",
            textAlign: "center",
            background: "#111827",
            border: "1px solid #1f2937",
            borderRadius: 16,
            padding: "40px 28px",
          }}
        >
          <div
            style={{
              width: 52,
              height: 52,
              margin: "0 auto 16px",
              borderRadius: "9999px",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              background: "rgba(239,68,68,0.12)",
              color: "#f87171",
              fontSize: 26,
            }}
            aria-hidden="true"
          >
            !
          </div>
          <h1 style={{ fontSize: 18, fontWeight: 600, margin: "0 0 8px" }}>
            Something went wrong
          </h1>
          <p style={{ fontSize: 14, color: "#9ca3af", margin: "0 0 24px", lineHeight: 1.5 }}>
            {isChunkLoadError(error)
              ? "The app was updated. Reloading to get the latest version…"
              : "An unexpected error occurred while loading this page."}
          </p>
          <div style={{ display: "flex", gap: 12, justifyContent: "center" }}>
            <button
              onClick={() => {
                if (typeof window !== "undefined")
                  sessionStorage.removeItem("era_chunk_reload_at");
                reset();
              }}
              style={{
                cursor: "pointer",
                fontSize: 14,
                fontWeight: 500,
                color: "#93c5fd",
                background: "rgba(59,130,246,0.12)",
                border: "1px solid rgba(59,130,246,0.3)",
                borderRadius: 10,
                padding: "10px 18px",
              }}
            >
              Try again
            </button>
            <button
              onClick={() => {
                if (typeof window !== "undefined") window.location.href = "/";
              }}
              style={{
                cursor: "pointer",
                fontSize: 14,
                fontWeight: 500,
                color: "#e5e7eb",
                background: "transparent",
                border: "1px solid #374151",
                borderRadius: 10,
                padding: "10px 18px",
              }}
            >
              Go home
            </button>
          </div>
        </div>
      </body>
    </html>
  );
}
