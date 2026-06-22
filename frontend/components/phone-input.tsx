"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { COUNTRIES, flagEmoji, countryByIso, localeCountryIso } from "@/lib/countries";

const GOLD = "oklch(0.80 0.155 82)";
const STORE_KEY = "era_phone_country"; // last-selected ISO; supersedes locale

/**
 * International phone entry: a country-code selector (flag + ISO + dial code)
 * plus a NUMERIC national-number field. The user only types digits; we assemble
 * the full E.164 string and report it via onChange.
 *
 * Country default = last selected (localStorage) → else browser locale → IN.
 * The field is type="tel" inputMode="tel" (mobile shows the number pad) and is
 * marked to suppress password-manager popups.
 */
export function PhoneInput({
  value,
  onChange,
  autoFocus,
  onEnter,
}: {
  value?: string;                 // current E.164 (used only to detect a reset to "")
  onChange: (e164: string) => void;
  autoFocus?: boolean;
  onEnter?: () => void;
}) {
  const [iso, setIso] = useState<string>("IN");
  const [national, setNational] = useState("");
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [focused, setFocused] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  // Resolve the initial country once on mount: stored choice wins over locale.
  useEffect(() => {
    let initial = "IN";
    try {
      const stored = localStorage.getItem(STORE_KEY);
      if (stored && countryByIso(stored)) initial = stored.toUpperCase();
      else initial = localeCountryIso() || "IN";
    } catch {
      initial = localeCountryIso() || "IN";
    }
    setIso(initial);
    if (autoFocus) inputRef.current?.focus();
  }, [autoFocus]);

  const country = countryByIso(iso) || COUNTRIES[0];

  // Report the assembled E.164 (empty while no digits typed, so the parent can
  // treat it as "not provided" without HTML required).
  useEffect(() => {
    onChange(national ? country.dial + national : "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [iso, national]);

  // Parent reset (value -> "") clears the typed digits.
  useEffect(() => {
    if (value === "" && national !== "") setNational("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  // Close the dropdown on outside click.
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return COUNTRIES;
    return COUNTRIES.filter(
      (c) => c.name.toLowerCase().includes(q) || c.iso.toLowerCase().includes(q) || c.dial.includes(q)
    );
  }, [query]);

  function selectCountry(nextIso: string) {
    setIso(nextIso);
    try { localStorage.setItem(STORE_KEY, nextIso); } catch { /* ignore */ }
    setOpen(false);
    setQuery("");
    inputRef.current?.focus();
  }

  return (
    <div ref={rootRef} style={{ position: "relative" }}>
      <div
        style={{
          display: "flex",
          alignItems: "stretch",
          background: focused ? "oklch(0.80 0.155 82 / 0.08)" : "var(--input)",
          border: `1px solid ${focused ? "oklch(0.80 0.155 82 / 0.5)" : "var(--border)"}`,
          borderRadius: "8px",
          overflow: "hidden",
          transition: "all 0.2s",
          boxShadow: focused ? "0 0 0 3px oklch(0.80 0.155 82 / 0.06)" : "none",
        }}
      >
        {/* Country selector */}
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          style={{
            display: "flex",
            alignItems: "center",
            gap: "6px",
            padding: "0 10px",
            background: "transparent",
            border: "none",
            borderRight: "1px solid var(--border)",
            color: "var(--foreground)",
            cursor: "pointer",
            fontFamily: "'DM Mono', monospace",
            fontSize: "13px",
            whiteSpace: "nowrap",
          }}
          aria-label={`Country code: ${country.name} ${country.dial}`}
        >
          <span style={{ fontSize: "16px", lineHeight: 1 }}>{flagEmoji(country.iso)}</span>
          <span style={{ fontWeight: 600 }}>{country.iso}</span>
          <span style={{ color: "var(--muted-foreground)" }}>{country.dial}</span>
          <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" style={{ opacity: 0.5 }}>
            <polyline points="6 9 12 15 18 9" />
          </svg>
        </button>

        {/* National number — digits only */}
        <input
          ref={inputRef}
          type="tel"
          inputMode="tel"
          autoComplete="tel-national"
          name="tel-national"
          data-lpignore="true"
          data-1p-ignore="true"
          value={national}
          placeholder="98765 43210"
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          onChange={(e) => setNational(e.target.value.replace(/\D/g, ""))}
          onKeyDown={(e) => { if (e.key === "Enter" && onEnter) onEnter(); }}
          style={{
            flex: 1,
            minWidth: 0,
            background: "transparent",
            border: "none",
            outline: "none",
            padding: "13px 16px",
            fontFamily: "'DM Mono', monospace",
            fontSize: "13px",
            color: "var(--foreground)",
            caretColor: GOLD,
          }}
        />
      </div>

      {/* Dropdown */}
      {open && (
        <div
          style={{
            position: "absolute",
            top: "calc(100% + 6px)",
            left: 0,
            right: 0,
            zIndex: 60,
            background: "var(--card)",
            border: "1px solid var(--border)",
            borderRadius: "10px",
            boxShadow: "0 16px 40px rgba(0,0,0,0.4)",
            overflow: "hidden",
          }}
        >
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search country or code…"
            style={{
              width: "100%",
              padding: "10px 12px",
              background: "var(--input)",
              border: "none",
              borderBottom: "1px solid var(--border)",
              outline: "none",
              color: "var(--foreground)",
              fontFamily: "'DM Sans', sans-serif",
              fontSize: "13px",
            }}
          />
          <div style={{ maxHeight: "220px", overflowY: "auto" }}>
            {filtered.length === 0 && (
              <div style={{ padding: "12px", color: "var(--muted-foreground)", fontSize: "12px" }}>No match</div>
            )}
            {filtered.map((c) => (
              <button
                key={c.iso}
                type="button"
                onClick={() => selectCountry(c.iso)}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "10px",
                  width: "100%",
                  padding: "9px 12px",
                  background: c.iso === country.iso ? "oklch(0.80 0.155 82 / 0.1)" : "transparent",
                  border: "none",
                  cursor: "pointer",
                  textAlign: "left",
                  color: "var(--foreground)",
                  fontFamily: "'DM Sans', sans-serif",
                  fontSize: "13px",
                }}
                onMouseEnter={(e) => (e.currentTarget.style.background = "oklch(0.80 0.155 82 / 0.07)")}
                onMouseLeave={(e) => (e.currentTarget.style.background = c.iso === country.iso ? "oklch(0.80 0.155 82 / 0.1)" : "transparent")}
              >
                <span style={{ fontSize: "16px" }}>{flagEmoji(c.iso)}</span>
                <span style={{ fontWeight: 600, width: "28px" }}>{c.iso}</span>
                <span style={{ flex: 1, color: "var(--muted-foreground)" }}>{c.name}</span>
                <span style={{ fontFamily: "'DM Mono', monospace", color: "var(--muted-foreground)" }}>{c.dial}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
