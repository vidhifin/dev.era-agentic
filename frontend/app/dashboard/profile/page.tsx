"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { motion, AnimatePresence, type Variants } from "framer-motion";
import {
  User, Mail, Phone, Shield, ShieldCheck, LogOut, ArrowLeft,
  Edit3, Check, X, Lock, Trash2, Eye, EyeOff, CheckCircle2,
  XCircle, Zap, Key, AlertTriangle, Copy, ChevronRight,
  Calendar, Activity,
} from "lucide-react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { startRegistration } from "@simplewebauthn/browser";

// ─── Variants ──────────────────────────────────────────────────────────────

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 20 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.5, ease: "easeOut" } },
};
const stagger: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.08, delayChildren: 0.05 } },
};

// ─── Helpers ──────────────────────────────────────────────────────────────

function authHeaders() {
  const token = typeof window !== "undefined" ? localStorage.getItem("era_token") : null;
  return { "Content-Type": "application/json", Authorization: `Bearer ${token}` };
}

function pwStrength(pw: string): { score: number; label: string; color: string } {
  let s = 0;
  if (pw.length >= 8) s++;
  if (pw.length >= 12) s++;
  if (/[A-Z]/.test(pw)) s++;
  if (/[0-9]/.test(pw)) s++;
  if (/[^A-Za-z0-9]/.test(pw)) s++;
  const map = [
    { label: "", color: "bg-border" },
    { label: "Weak", color: "bg-destructive" },
    { label: "Fair", color: "bg-amber-500" },
    { label: "Good", color: "bg-yellow-400" },
    { label: "Strong", color: "bg-primary" },
    { label: "Very strong", color: "bg-emerald-500" },
  ];
  return { score: s, ...map[Math.min(s, 5)] };
}

// ─── Toast ────────────────────────────────────────────────────────────────

interface Toast { id: number; message: string; type: "success" | "error" }

function ToastStack({ toasts, dismiss }: { toasts: Toast[]; dismiss: (id: number) => void }) {
  return (
    <div className="fixed bottom-6 right-6 z-50 flex flex-col gap-2">
      <AnimatePresence>
        {toasts.map((t) => (
          <motion.div
            key={t.id}
            initial={{ opacity: 0, y: 16, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, x: 40, scale: 0.96 }}
            transition={{ duration: 0.3, ease: "easeOut" }}
            className={cn(
              "flex items-center gap-3 rounded-2xl border px-4 py-3 shadow-float backdrop-blur-xl text-sm font-medium",
              t.type === "success"
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                : "border-destructive/30 bg-destructive/10 text-destructive"
            )}
          >
            {t.type === "success" ? <CheckCircle2 className="h-4 w-4 shrink-0" /> : <XCircle className="h-4 w-4 shrink-0" />}
            {t.message}
            <button onClick={() => dismiss(t.id)} className="ml-2 opacity-60 hover:opacity-100"><X className="h-3.5 w-3.5" /></button>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}

function useToast() {
  const [toasts, setToasts] = useState<Toast[]>([]);
  let counter = useRef(0);
  const add = (message: string, type: Toast["type"] = "success") => {
    const id = ++counter.current;
    setToasts((t) => [...t, { id, message, type }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4000);
  };
  const dismiss = (id: number) => setToasts((t) => t.filter((x) => x.id !== id));
  return { toasts, toast: add, dismiss };
}

// ─── Inline editable field ────────────────────────────────────────────────

function EditableField({
  label, value, icon: Icon, onSave, disabled,
}: {
  label: string; value: string; icon: React.ComponentType<{ className?: string }>;
  onSave?: (v: string) => Promise<void>; disabled?: boolean;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const [saving, setSaving] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => { if (editing) inputRef.current?.focus(); }, [editing]);
  useEffect(() => { setDraft(value); }, [value]);

  async function save() {
    if (!onSave || draft.trim() === value) { setEditing(false); return; }
    setSaving(true);
    await onSave(draft.trim());
    setSaving(false);
    setEditing(false);
  }

  return (
    <div className="space-y-1.5">
      <label className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{label}</label>
      <div className={cn("group flex items-center gap-2 rounded-xl border bg-card/40 px-4 py-3 transition-all duration-200", editing ? "border-primary/50 bg-card/70 shadow-soft" : "border-border hover:border-border/80")}>
        <Icon className="h-4 w-4 shrink-0 text-muted-foreground" />
        {editing ? (
          <input ref={inputRef} value={draft} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") save(); if (e.key === "Escape") setEditing(false); }}
            className="flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground" />
        ) : (
          <span className={cn("flex-1 text-sm", value ? "text-foreground" : "text-muted-foreground")}>{value || "Not set"}</span>
        )}
        {!disabled && onSave && (
          editing ? (
            <div className="flex gap-1">
              <button onClick={save} disabled={saving} className="flex h-6 w-6 items-center justify-center rounded-lg bg-primary text-primary-foreground hover:opacity-90 transition-opacity disabled:opacity-50">
                {saving ? <div className="h-3 w-3 animate-spin rounded-full border-2 border-white border-t-transparent" /> : <Check className="h-3.5 w-3.5" />}
              </button>
              <button onClick={() => { setEditing(false); setDraft(value); }} className="flex h-6 w-6 items-center justify-center rounded-lg border border-border text-muted-foreground hover:text-foreground">
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            <button onClick={() => setEditing(true)} className="opacity-0 group-hover:opacity-100 flex h-6 w-6 items-center justify-center rounded-lg border border-border text-muted-foreground hover:text-foreground transition-all">
              <Edit3 className="h-3 w-3" />
            </button>
          )
        )}
        {disabled && <Lock className="h-3.5 w-3.5 text-muted-foreground/50" />}
      </div>
    </div>
  );
}

// ─── Password change panel ────────────────────────────────────────────────

function ChangePasswordPanel({ onSuccess, onError }: { onSuccess: (m: string) => void; onError: (m: string) => void }) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ current: "", next: "", confirm: "" });
  const [show, setShow] = useState({ current: false, next: false });
  const [loading, setLoading] = useState(false);
  const strength = pwStrength(form.next);
  const match = form.next === form.confirm;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!match) { onError("Passwords do not match"); return; }
    if (form.next.length < 8) { onError("New password must be at least 8 characters"); return; }
    setLoading(true);
    try {
      const res = await fetch("/api/auth/change-password", {
        method: "PUT", headers: authHeaders(),
        body: JSON.stringify({ current_password: form.current, new_password: form.next }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to change password");
      onSuccess("Password changed successfully");
      setForm({ current: "", next: "", confirm: "" });
      setOpen(false);
    } catch (err: unknown) {
      onError(err instanceof Error ? err.message : "An error occurred");
    } finally { setLoading(false); }
  }

  return (
    <div className="overflow-hidden rounded-2xl border border-border bg-card/40 shadow-soft backdrop-blur-sm">
      <button onClick={() => setOpen((o) => !o)} className="flex w-full items-center justify-between p-5 text-left">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-primary/10 text-primary"><Key className="h-4 w-4" /></div>
          <div>
            <p className="font-semibold">Change Password</p>
            <p className="text-xs text-muted-foreground">Update your account password</p>
          </div>
        </div>
        <motion.div animate={{ rotate: open ? 90 : 0 }} transition={{ type: "spring", stiffness: 300, damping: 22 }}>
          <ChevronRight className="h-4 w-4 text-muted-foreground" />
        </motion.div>
      </button>

      <AnimatePresence initial={false}>
        {open && (
          <motion.div key="pw-panel" initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.32, ease: "easeInOut" }} className="overflow-hidden">
            <form onSubmit={submit} className="border-t border-border px-5 pb-5 pt-4 space-y-4">
              {[
                { field: "current" as const, label: "Current Password", showKey: "current" as const },
                { field: "next" as const, label: "New Password", showKey: "next" as const },
              ].map(({ field, label, showKey }) => (
                <div key={field} className="space-y-1.5">
                  <label className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{label}</label>
                  <div className="relative">
                    <Lock className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                    <input
                      type={show[showKey] ? "text" : "password"} required value={form[field]}
                      onChange={(e) => setForm((f) => ({ ...f, [field]: e.target.value }))}
                      className="w-full rounded-xl border border-border bg-background px-10 py-2.5 text-sm outline-none focus:border-primary/50 focus:ring-2 focus:ring-primary/10"
                    />
                    <button type="button" onClick={() => setShow((s) => ({ ...s, [showKey]: !s[showKey] }))} className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground">
                      {show[showKey] ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    </button>
                  </div>
                  {field === "next" && form.next && (
                    <div className="space-y-1 pt-0.5">
                      <div className="flex gap-1">
                        {[1, 2, 3, 4, 5].map((i) => (
                          <div key={i} className={cn("h-1 flex-1 rounded-full transition-all duration-300", i <= strength.score ? strength.color : "bg-border")} />
                        ))}
                      </div>
                      {strength.label && <p className="text-[11px] text-muted-foreground">{strength.label} password</p>}
                    </div>
                  )}
                </div>
              ))}

              <div className="space-y-1.5">
                <label className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Confirm New Password</label>
                <div className="relative">
                  <Lock className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                  <input
                    type="password" required value={form.confirm}
                    onChange={(e) => setForm((f) => ({ ...f, confirm: e.target.value }))}
                    className={cn("w-full rounded-xl border bg-background px-10 py-2.5 text-sm outline-none focus:ring-2 focus:ring-primary/10", form.confirm ? (match ? "border-primary/50" : "border-destructive/60") : "border-border")}
                  />
                  {form.confirm && (
                    <div className="absolute right-3 top-1/2 -translate-y-1/2">
                      {match ? <CheckCircle2 className="h-4 w-4 text-primary" /> : <XCircle className="h-4 w-4 text-destructive" />}
                    </div>
                  )}
                </div>
              </div>

              <div className="flex gap-3 pt-1">
                <button type="submit" disabled={loading} className="flex-1 rounded-xl bg-primary py-2.5 text-sm font-bold text-primary-foreground transition-all hover:opacity-90 disabled:opacity-50">
                  {loading ? "Saving…" : "Update Password"}
                </button>
                <button type="button" onClick={() => setOpen(false)} className="rounded-xl border border-border px-4 py-2.5 text-sm font-medium text-muted-foreground hover:text-foreground transition-colors">
                  Cancel
                </button>
              </div>
            </form>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

// ─── Delete account modal ─────────────────────────────────────────────────

function DeleteAccountModal({ onClose, onDeleted }: { onClose: () => void; onDeleted: () => void }) {
  const [confirm, setConfirm] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const required = "delete my account";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (confirm !== required) return;
    setLoading(true);
    try {
      const res = await fetch("/api/auth/account", { method: "DELETE", headers: authHeaders() });
      if (!res.ok) { const d = await res.json(); throw new Error(d.detail || "Failed"); }
      localStorage.removeItem("era_token");
      localStorage.removeItem("user");
      onDeleted();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "An error occurred");
      setLoading(false);
    }
  }

  return (
    <motion.div
      initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-background/80 backdrop-blur-md p-4"
      onClick={onClose}
    >
      <motion.div
        initial={{ scale: 0.94, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.94, opacity: 0 }}
        transition={{ type: "spring", stiffness: 300, damping: 24 }}
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md overflow-hidden rounded-3xl border border-destructive/30 bg-card shadow-float"
      >
        <div className="p-6">
          <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-destructive/10 text-destructive">
            <AlertTriangle className="h-6 w-6" />
          </div>
          <h2 className="mb-1 text-xl font-bold">Delete your account?</h2>
          <p className="text-sm text-muted-foreground mb-5">
            This is permanent. Your profile, watchlists, alerts, and all connected broker sessions will be deleted immediately. This cannot be undone.
          </p>

          <form onSubmit={submit} className="space-y-4">
            <div className="rounded-xl border border-border bg-background/60 p-4 text-xs text-muted-foreground">
              Type <span className="font-mono font-semibold text-foreground">{required}</span> to confirm:
            </div>
            <input
              value={confirm} onChange={(e) => setConfirm(e.target.value)} placeholder={required}
              className="w-full rounded-xl border border-border bg-background px-4 py-3 text-sm outline-none focus:border-destructive/50 focus:ring-2 focus:ring-destructive/10"
            />
            {error && <p className="text-xs text-destructive">{error}</p>}
            <div className="flex gap-3">
              <button type="button" onClick={onClose} className="flex-1 rounded-xl border border-border py-2.5 text-sm font-medium text-muted-foreground hover:text-foreground transition-colors">
                Cancel
              </button>
              <button type="submit" disabled={confirm !== required || loading}
                className="flex-1 rounded-xl bg-destructive py-2.5 text-sm font-bold text-white transition-all hover:opacity-90 disabled:opacity-40">
                {loading ? "Deleting…" : "Delete Account"}
              </button>
            </div>
          </form>
        </div>
      </motion.div>
    </motion.div>
  );
}

// ─── Avatar ───────────────────────────────────────────────────────────────

function Avatar({ name }: { name: string }) {
  const initials = name ? name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase() : "?";
  return (
    <div className="relative">
      <div className="h-24 w-24 rounded-3xl bg-gradient-to-br from-primary to-accent flex items-center justify-center text-3xl font-black text-white shadow-float">
        {initials}
      </div>
      <div className="absolute -bottom-1 -right-1 flex h-7 w-7 items-center justify-center rounded-xl bg-emerald-500 shadow-soft">
        <ShieldCheck className="h-3.5 w-3.5 text-white" />
      </div>
    </div>
  );
}

// ─── Copy button ─────────────────────────────────────────────────────────

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const copy = () => { navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 2000); };
  return (
    <button onClick={copy} className="flex h-7 w-7 items-center justify-center rounded-lg border border-border text-muted-foreground transition-colors hover:text-foreground">
      {copied ? <Check className="h-3.5 w-3.5 text-primary" /> : <Copy className="h-3.5 w-3.5" />}
    </button>
  );
}

// ─── Add Phone field ─────────────────────────────────────────────────────

function PhoneField({
  phone,
  onSave,
}: {
  phone: string | null;
  onSave: (v: string) => Promise<void>;
}) {
  const [mode, setMode] = useState<"idle" | "editing">("idle");
  const [value, setValue] = useState("");
  const [saving, setSaving] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => { if (mode === "editing") inputRef.current?.focus(); }, [mode]);

  async function save() {
    if (!value.trim()) return;
    setSaving(true);
    await onSave(value.trim());
    setSaving(false);
    setMode("idle");
    setValue("");
  }

  // ── Phone already set — locked display ──
  if (phone) {
    return (
      <div className="space-y-1.5">
        <label className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Phone Number</label>
        <div className="flex items-center gap-2 rounded-xl border border-border bg-card/40 px-4 py-3">
          <Phone className="h-4 w-4 shrink-0 text-muted-foreground" />
          <span className="flex-1 text-sm">{phone}</span>
          <div className="flex items-center gap-1.5 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5">
            <ShieldCheck className="h-3 w-3 text-emerald-500" />
            <span className="text-[10px] font-semibold text-emerald-600 dark:text-emerald-400">Verified</span>
          </div>
          <Lock className="h-3.5 w-3.5 text-muted-foreground/50" />
        </div>
      </div>
    );
  }

  // ── No phone — CTA or input ──
  return (
    <div className="space-y-1.5">
      <label className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Phone Number</label>

      <AnimatePresence mode="wait" initial={false}>
        {mode === "idle" ? (
          <motion.button
            key="cta"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.2 }}
            onClick={() => setMode("editing")}
            className="group flex w-full items-center gap-3 rounded-xl border border-dashed border-primary/40 bg-primary/5 px-4 py-3 text-left transition-all hover:border-primary/70 hover:bg-primary/10"
          >
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary transition-colors group-hover:bg-primary/20">
              <Phone className="h-3.5 w-3.5" />
            </div>
            <div className="flex-1">
              <p className="text-sm font-semibold text-primary">Add phone number</p>
              <p className="text-[11px] text-muted-foreground">Enable WhatsApp OTP login and account recovery</p>
            </div>
            <ChevronRight className="h-4 w-4 text-primary/60 transition-transform group-hover:translate-x-0.5" />
          </motion.button>
        ) : (
          <motion.div
            key="input"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.2 }}
            className="rounded-xl border border-primary/50 bg-card/70 shadow-soft"
          >
            <div className="flex items-center gap-2 px-4 py-3">
              <Phone className="h-4 w-4 shrink-0 text-primary" />
              <span className="text-sm font-mono text-muted-foreground select-none">+91</span>
              <input
                ref={inputRef}
                type="tel"
                value={value}
                placeholder="98765 43210"
                onChange={(e) => setValue(e.target.value.replace(/[^0-9+\s]/g, ""))}
                onKeyDown={(e) => { if (e.key === "Enter") save(); if (e.key === "Escape") { setMode("idle"); setValue(""); } }}
                className="flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground/50"
              />
              <div className="flex gap-1.5">
                <button
                  onClick={save}
                  disabled={saving || !value.trim()}
                  className="flex h-7 w-7 items-center justify-center rounded-lg bg-primary text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-40"
                >
                  {saving
                    ? <div className="h-3 w-3 animate-spin rounded-full border-2 border-white border-t-transparent" />
                    : <Check className="h-3.5 w-3.5" />}
                </button>
                <button
                  onClick={() => { setMode("idle"); setValue(""); }}
                  className="flex h-7 w-7 items-center justify-center rounded-lg border border-border text-muted-foreground transition-colors hover:text-foreground"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
            <div className="border-t border-border/60 px-4 py-2">
              <p className="text-[11px] text-muted-foreground">
                Include country code or we&apos;ll add <span className="font-semibold text-foreground">+91</span> automatically. Press <kbd className="rounded border border-border bg-background px-1 py-0.5 text-[10px]">Enter</kbd> to save.
              </p>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

// ─── Main content ─────────────────────────────────────────────────────────

interface UserData {
  id: string;
  name: string;
  email: string | null;
  phone: string | null;
  created_at?: number | null;
  has_passkey?: boolean;
}

function ProfileContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [user, setUser] = useState<UserData | null>(null);
  const [loading, setLoading] = useState(true);
  const [showDelete, setShowDelete] = useState(false);
  const { toasts, toast, dismiss } = useToast();

  const backHref = searchParams.get("from") === "home" ? "/" : "/dashboard";
  const backLabel = searchParams.get("from") === "home" ? "Home" : "Dashboard";

  useEffect(() => {
    const token = localStorage.getItem("era_token");
    if (!token) { router.push("/login"); return; }
    fetch("/api/auth/me", { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => { if (!r.ok) throw new Error(); return r.json(); })
      .then((d) => { setUser(d); setLoading(false); })
      .catch(() => { router.push("/login"); });
  }, [router]);

  async function saveName(name: string) {
    try {
      const res = await fetch("/api/auth/profile", {
        method: "PUT", headers: authHeaders(), body: JSON.stringify({ name }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to update name");
      setUser((u) => u ? { ...u, name } : u);
      const stored = localStorage.getItem("user");
      if (stored) { try { localStorage.setItem("user", JSON.stringify({ ...JSON.parse(stored), name })); } catch {} }
      toast("Name updated successfully");
    } catch (err: unknown) {
      toast(err instanceof Error ? err.message : "Failed to update name", "error");
    }
  }

  async function savePhone(phone: string) {
    // Normalise: prepend +91 if no country code
    let normalised = phone.trim().replace(/\s/g, "");
    if (normalised && !normalised.startsWith("+")) {
      normalised = "+91" + normalised.replace(/^0+/, "");
    }
    try {
      const res = await fetch("/api/auth/profile", {
        method: "PUT", headers: authHeaders(), body: JSON.stringify({ phone: normalised }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to add phone number");
      const savedPhone = data.user?.phone ?? normalised;
      setUser((u) => u ? { ...u, phone: savedPhone } : u);
      const stored = localStorage.getItem("user");
      if (stored) { try { localStorage.setItem("user", JSON.stringify({ ...JSON.parse(stored), phone: savedPhone })); } catch {} }
      toast("Phone number added successfully");
    } catch (err: unknown) {
      toast(err instanceof Error ? err.message : "Failed to add phone number", "error");
    }
  }

  async function registerBiometric() {
    try {
      // 1. Get options from server
      const resp = await fetch("/api/auth/webauthn/register/options", {
        headers: authHeaders(),
      });
      if (!resp.ok) {
        const d = await resp.json();
        throw new Error(d.detail || "Failed to start biometric registration");
      }
      const options = await resp.json();

      // 2. Call browser API
      let attResp;
      try {
        attResp = await startRegistration({ optionsJSON: options });
      } catch (error: any) {
        if (error.name === "NotAllowedError") {
          throw new Error("Biometric registration was cancelled or denied.");
        }
        throw error;
      }

      // 3. Send response back to server
      const verificationResp = await fetch("/api/auth/webauthn/register/verify", {
        method: "POST",
        headers: authHeaders(),
        body: JSON.stringify(attResp),
      });

      if (!verificationResp.ok) {
        const d = await verificationResp.json();
        throw new Error(d.detail || "Failed to verify biometric");
      }

      setUser((u) => u ? { ...u, has_passkey: true } : u);
      toast("Biometric device successfully linked!");
    } catch (err: unknown) {
      toast(err instanceof Error ? err.message : "Biometric error", "error");
    }
  }

  const handleLogout = () => {
    localStorage.removeItem("era_token");
    localStorage.removeItem("user");
    router.push("/login");
  };

  const memberSince = user?.created_at
    ? new Date(user.created_at * 1000).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" })
    : "—";

  if (loading) {
    return (
      <div className="flex h-[70vh] items-center justify-center">
        <div className="flex flex-col items-center gap-3">
          <div className="h-8 w-8 animate-spin rounded-full border-4 border-primary border-t-transparent" />
          <p className="text-sm text-muted-foreground">Loading your profile…</p>
        </div>
      </div>
    );
  }

  if (!user) return null;

  return (
    <>
      <ToastStack toasts={toasts} dismiss={dismiss} />
      <AnimatePresence>{showDelete && <DeleteAccountModal onClose={() => setShowDelete(false)} onDeleted={() => router.push("/")} />}</AnimatePresence>

      <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
        {/* Back link */}
        <motion.div initial={{ opacity: 0, x: -12 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.4 }}>
          <Link href={backHref} className="inline-flex items-center gap-2 rounded-xl border border-border bg-card/40 px-4 py-2 text-sm text-muted-foreground transition-all hover:border-primary/30 hover:text-foreground">
            <ArrowLeft className="h-3.5 w-3.5" /> {backLabel}
          </Link>
        </motion.div>

        <motion.div initial="hidden" animate="visible" variants={stagger} className="mt-8 space-y-6">

          {/* ── Profile hero card ── */}
          <motion.div variants={fadeUp} className="relative overflow-hidden rounded-3xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-sm sm:p-8">
            {/* Ambient gradient */}
            <div className="pointer-events-none absolute right-0 top-0 h-48 w-72 opacity-[0.07]" style={{ background: "radial-gradient(ellipse at 80% 0%, var(--primary), transparent 70%)", filter: "blur(32px)" }} />

            <div className="relative flex flex-col gap-6 sm:flex-row sm:items-start">
              <Avatar name={user.name || ""} />
              <div className="flex-1">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h1 className="text-2xl font-extrabold tracking-tight">{user.name || "ERA Investor"}</h1>
                    <p className="mt-1 text-sm text-muted-foreground">{user.email || user.phone}</p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <span className="inline-flex items-center gap-1.5 rounded-xl border border-primary/30 bg-primary/10 px-3 py-1 text-xs font-semibold text-primary">
                      <Zap className="h-3 w-3" /> Pro Plan
                    </span>
                    <span className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-semibold text-emerald-600 dark:text-emerald-400">
                      <Activity className="h-3 w-3" /> Active
                    </span>
                  </div>
                </div>

                <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
                  {[
                    { icon: Shield, label: "Verified", value: user.email ? "Email" : "Phone" },
                    { icon: Calendar, label: "Member since", value: memberSince },
                    { icon: Key, label: "User ID", value: user.id.slice(0, 8) + "…", copy: user.id },
                  ].map(({ icon: Icon, label, value, copy }) => (
                    <div key={label} className="rounded-xl border border-border bg-background/40 px-3 py-2.5">
                      <div className="flex items-center gap-1.5 text-muted-foreground">
                        <Icon className="h-3 w-3" />
                        <span className="text-[10px] font-semibold uppercase tracking-wider">{label}</span>
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-2">
                        <span className="text-sm font-medium truncate">{value}</span>
                        {copy && <CopyButton text={copy} />}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </motion.div>

          {/* ── Personal information ── */}
          <motion.div variants={fadeUp} className="rounded-3xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-sm">
            <div className="mb-5 flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-primary/10 text-primary"><User className="h-4 w-4" /></div>
              <div>
                <h2 className="font-bold">Personal Information</h2>
                <p className="text-xs text-muted-foreground">Click a field to edit</p>
              </div>
            </div>
            <div className="space-y-4">
              <EditableField label="Full Name" value={user.name || ""} icon={User} onSave={saveName} />
              <EditableField label="Email Address" value={user.email || "—"} icon={Mail} disabled />
              <PhoneField phone={user.phone} onSave={savePhone} />
            </div>
            <p className="mt-3 text-[11px] text-muted-foreground">
              Contact <a href="mailto:support@erainvest.ai" className="text-primary underline-offset-2 hover:underline">support@erainvest.ai</a> to change locked details.
            </p>
          </motion.div>

          {/* ── Security ── */}
          <motion.div variants={fadeUp} className="space-y-3">
            <div className="px-1">
              <h2 className="font-bold">Security</h2>
              <p className="text-xs text-muted-foreground">Manage authentication and access</p>
            </div>
            <ChangePasswordPanel
              onSuccess={(m) => toast(m)}
              onError={(m) => toast(m, "error")}
            />

            {/* Biometric Passkey setup */}
            <div className="flex items-center justify-between rounded-2xl border border-border bg-card/40 p-5 shadow-soft backdrop-blur-sm">
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-primary/10 text-primary">
                  <ShieldCheck className="h-4 w-4" />
                </div>
                <div>
                  <p className="font-semibold">Biometric Login</p>
                  <p className="text-xs text-muted-foreground">Log in with Face ID or Touch ID</p>
                </div>
              </div>
              {user.has_passkey ? (
                <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-sm font-semibold text-emerald-600 dark:text-emerald-400">
                  <Check className="h-4 w-4" /> Enabled
                </div>
              ) : (
                <button onClick={registerBiometric} className="flex items-center gap-2 rounded-xl border border-primary/30 bg-primary/10 px-4 py-2 text-sm font-semibold text-primary transition-all hover:bg-primary hover:text-primary-foreground">
                  Enable Passkey
                </button>
              )}
            </div>

            {/* Session info */}
            <div className="flex items-center justify-between rounded-2xl border border-border bg-card/40 p-5 shadow-soft backdrop-blur-sm">
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-primary/10 text-primary"><Activity className="h-4 w-4" /></div>
                <div>
                  <p className="font-semibold">Active Session</p>
                  <p className="text-xs text-muted-foreground">JWT · 48-hour window · this device</p>
                </div>
              </div>
              <button onClick={handleLogout} className="flex items-center gap-2 rounded-xl border border-border px-4 py-2 text-sm font-medium text-muted-foreground transition-all hover:border-destructive/40 hover:text-destructive">
                <LogOut className="h-3.5 w-3.5" /> Sign out
              </button>
            </div>
          </motion.div>

          {/* ── Danger zone ── */}
          <motion.div variants={fadeUp} className="overflow-hidden rounded-3xl border border-destructive/30 bg-destructive/5 p-6 shadow-soft">
            <div className="mb-4 flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-destructive/10 text-destructive"><AlertTriangle className="h-4 w-4" /></div>
              <div>
                <h2 className="font-bold text-destructive">Danger Zone</h2>
                <p className="text-xs text-muted-foreground">Irreversible actions</p>
              </div>
            </div>
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <p className="text-sm font-medium">Delete Account</p>
                <p className="text-xs text-muted-foreground">Permanently removes your account, data, and broker connections. Cannot be undone.</p>
              </div>
              <button onClick={() => setShowDelete(true)} className="flex shrink-0 items-center gap-2 rounded-xl border border-destructive/40 bg-destructive/10 px-4 py-2.5 text-sm font-semibold text-destructive transition-all hover:bg-destructive hover:text-white">
                <Trash2 className="h-3.5 w-3.5" /> Delete Account
              </button>
            </div>
          </motion.div>

        </motion.div>
      </div>
    </>
  );
}

// ─── Page export ──────────────────────────────────────────────────────────

export default function ProfilePage() {
  return (
    <Suspense fallback={
      <div className="flex h-[70vh] items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-4 border-primary border-t-transparent" />
      </div>
    }>
      <ProfileContent />
    </Suspense>
  );
}
