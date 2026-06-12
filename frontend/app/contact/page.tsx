"use client";

import { Navigation, Footer } from "../page";
import { Mail, LifeBuoy, Newspaper, Linkedin, Instagram, Youtube } from "lucide-react";

const EMAIL = "support@intrynsic.ai";

const CARDS = [
  {
    icon: LifeBuoy,
    title: "Support & feedback",
    body: "Need a hand using Intrynsic, hit a bug, or have an idea to make it better? We read every message.",
    action: `mailto:${EMAIL}?subject=Intrynsic%20Support`,
    actionLabel: EMAIL,
  },
  {
    icon: Newspaper,
    title: "Press & partnerships",
    body: "Media enquiries, collaborations, or anything business — we'd love to hear from you.",
    action: `mailto:${EMAIL}?subject=Intrynsic%20Press%20%26%20Partnerships`,
    actionLabel: EMAIL,
  },
];

const SOCIALS = [
  { icon: Linkedin, label: "LinkedIn", href: "https://in.linkedin.com/company/fintervue" },
  { icon: Instagram, label: "Instagram", href: "https://www.instagram.com/fintervue/" },
  { icon: Youtube, label: "YouTube", href: "https://www.youtube.com/@Fintervue" },
];

export default function ContactPage() {
  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <Navigation />

      {/* Hero */}
      <section className="mx-auto max-w-3xl px-6 pb-12 pt-32 text-center">
        <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-border bg-card/50 px-4 py-1.5 text-sm text-muted-foreground backdrop-blur-md">
          <Mail className="h-3.5 w-3.5 text-primary" />
          We&apos;re here to help
        </div>
        <h1 className="text-5xl font-extrabold tracking-tight sm:text-6xl">
          Get in{" "}
          <span
            className="bg-clip-text text-transparent"
            style={{ backgroundImage: "linear-gradient(135deg, var(--primary), var(--accent))" }}
          >
            touch.
          </span>
        </h1>
        <p className="mx-auto mt-6 max-w-xl text-lg leading-relaxed text-muted-foreground">
          Questions, feedback, or need a hand with your research? Drop us a line — we&apos;re a small
          team and we read everything.
        </p>
      </section>

      {/* Contact cards */}
      <section className="mx-auto max-w-4xl px-6 pb-10">
        <div className="grid gap-6 sm:grid-cols-2">
          {CARDS.map(({ icon: Icon, title, body, action, actionLabel }) => (
            <div
              key={title}
              className="flex flex-col rounded-2xl border border-border bg-card/40 p-6 shadow-soft backdrop-blur-sm"
            >
              <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary">
                <Icon className="h-6 w-6" />
              </div>
              <h2 className="mb-2 text-lg font-bold">{title}</h2>
              <p className="mb-5 flex-1 text-sm leading-relaxed text-muted-foreground">{body}</p>
              <a
                href={action}
                className="inline-flex items-center gap-2 self-start rounded-xl border border-primary/40 bg-primary/10 px-4 py-2.5 text-sm font-semibold text-primary transition-colors hover:bg-primary/15"
              >
                <Mail className="h-4 w-4" />
                {actionLabel}
              </a>
            </div>
          ))}
        </div>

        {/* Socials */}
        <div className="mt-10 flex flex-col items-center gap-4 text-center">
          <p className="text-xs font-semibold uppercase tracking-widest text-muted-foreground">
            Or find us on
          </p>
          <div className="flex items-center gap-3">
            {SOCIALS.map(({ icon: Icon, label, href }) => (
              <a
                key={label}
                href={href}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={label}
                className="flex h-10 w-10 items-center justify-center rounded-xl border border-border text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
              >
                <Icon className="h-4 w-4" />
              </a>
            ))}
          </div>
        </div>

        <p className="mx-auto mt-12 max-w-lg text-center text-xs leading-relaxed text-muted-foreground/70">
          Intrynsic is a research and analysis platform — its outputs are model estimates, not investment
          advice. For informational purposes only.
        </p>
      </section>

      <Footer />
    </main>
  );
}
