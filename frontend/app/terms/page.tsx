"use client";

import { useRef, useState } from "react";
import { motion, useInView, AnimatePresence, type Variants } from "framer-motion";
import { FileText, ChevronRight } from "lucide-react";
import { Navigation, Footer } from "../page";

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 20 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.55, ease: "easeOut" } },
};
const stagger: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.07 } },
};

const SECTIONS = [
  {
    id: "acceptance",
    title: "1. Acceptance of Terms",
    body: `By creating an account or using any part of the Intrynsic platform, you agree to be bound by these Terms of Service. If you do not agree, you must not use the platform.

Intrynsic is provided by Intrynsic Intelligence Technologies Pvt. Ltd., a company incorporated under the Companies Act, 2013, with its registered office in Mumbai, India.`,
  },
  {
    id: "platform",
    title: "2. Nature of the Platform",
    body: `Intrynsic is a market analytics and decision-support platform. It provides AI-generated signals, fundamental data, charting tools, and broker connectivity utilities. Intrynsic does not provide investment advice, portfolio management, or execution services as a SEBI-registered entity.

All signals, scores, and analytical outputs are informational and educational in nature. They do not constitute a solicitation or recommendation to buy or sell any security.`,
  },
  {
    id: "eligibility",
    title: "3. Eligibility",
    body: `You must be at least 18 years of age and a resident of India to use Intrynsic. By using the platform you represent that you meet these requirements and that the information you provide during registration is accurate.

Intrynsic reserves the right to terminate accounts where false information is provided during registration.`,
  },
  {
    id: "subscriptions",
    title: "4. Subscriptions & Billing",
    body: `Intrynsic offers free and paid subscription tiers. Paid subscriptions are billed in advance on a monthly or annual basis. You authorise Intrynsic to charge your payment method on the applicable renewal date.

You may cancel at any time; you will retain access through the end of your current billing period. Intrynsic reserves the right to change subscription pricing with 30 days' notice to existing subscribers.`,
  },
  {
    id: "prohibited",
    title: "5. Prohibited Conduct",
    body: `You agree not to: (a) use Intrynsic signals or data to engage in market manipulation, front-running, or any activity prohibited by SEBI regulations; (b) reverse-engineer, scrape, or reproduce Intrynsic's proprietary model outputs at scale; (c) share your account credentials with third parties; (d) use Intrynsic to build a competing product without a separate licensing agreement.

Violation of these terms may result in immediate account termination without refund.`,
  },
  {
    id: "ip",
    title: "6. Intellectual Property",
    body: `Intrynsic and its licensors retain all intellectual property rights in the platform, underlying models, signal methodologies, and associated software. Your subscription grants you a limited, non-exclusive, non-transferable right to access and use the platform for personal or internal business purposes.

You retain ownership of data you upload to Intrynsic (such as custom portfolios). You grant Intrynsic a limited licence to process this data solely to provide the service.`,
  },
  {
    id: "liability",
    title: "7. Limitation of Liability",
    body: `Intrynsic is provided "as is" without warranty of any kind. To the maximum extent permitted by Indian law, Intrynsic's liability for any claim arising from your use of the platform is limited to the subscription fees you paid in the 3 months immediately preceding the claim.

Intrynsic is not liable for: trading losses, missed opportunities, system downtime, third-party broker failures, or any other consequential or indirect damages arising from use of the platform.`,
  },
  {
    id: "governing-law",
    title: "8. Governing Law & Disputes",
    body: `These Terms are governed by the laws of India. Any dispute arising from these Terms shall first be subject to good-faith negotiation. If unresolved, disputes shall be submitted to binding arbitration under the Arbitration and Conciliation Act, 1996, with proceedings held in Mumbai.

For consumer disputes, you retain the right to approach appropriate consumer courts as provided under Indian law.`,
  },
  {
    id: "changes",
    title: "9. Changes to These Terms",
    body: `Intrynsic may update these Terms from time to time. We will notify you by email at least 14 days before material changes take effect. Your continued use of the platform after the effective date constitutes acceptance.

These Terms were last updated on 1 June 2025.`,
  },
];

function LegalSection({ section }: { section: typeof SECTIONS[0] }) {
  const [open, setOpen] = useState(true);
  return (
    <div id={section.id} className="scroll-mt-28 overflow-hidden rounded-2xl border border-border bg-card/40 shadow-soft backdrop-blur-sm">
      <button onClick={() => setOpen((o) => !o)} className="flex w-full items-center justify-between gap-4 p-6 text-left">
        <h2 className="text-base font-bold">{section.title}</h2>
        <motion.div animate={{ rotate: open ? 90 : 0 }} transition={{ type: "spring", stiffness: 300, damping: 20 }}>
          <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />
        </motion.div>
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div key="body" initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.32, ease: "easeInOut" }} className="overflow-hidden">
            <div className="border-t border-border px-6 pb-6 pt-4">
              {section.body.split("\n\n").map((para, i) => (
                <p key={i} className="mb-3 text-sm leading-relaxed text-muted-foreground last:mb-0">{para}</p>
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function AnimSection({ children, className }: { children: React.ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true, margin: "-8% 0px" });
  return (
    <motion.div ref={ref} initial="hidden" animate={inView ? "visible" : "hidden"} variants={stagger} className={className}>
      {children}
    </motion.div>
  );
}

export default function TermsPage() {
  return (
    <main className="relative min-h-screen overflow-x-hidden bg-background text-foreground">
      <Navigation />

      <section className="mx-auto max-w-3xl px-6 pb-10 pt-32">
        <motion.div initial="hidden" animate="visible" variants={stagger}>
          <motion.div variants={fadeUp} className="mb-6 inline-flex items-center gap-2 rounded-full border border-border bg-card/50 px-4 py-1.5 text-sm text-muted-foreground backdrop-blur-md">
            <FileText className="h-3.5 w-3.5 text-primary" />
            Last updated 1 June 2025
          </motion.div>
          <motion.h1 variants={fadeUp} className="mb-4 text-4xl font-extrabold tracking-tight sm:text-5xl">Terms of Service</motion.h1>
          <motion.p variants={fadeUp} className="text-lg text-muted-foreground">
            Plain-language summary: Intrynsic is an analytics tool, not a broker or advisor. Use it to inform your decisions, not replace them. Full terms below.
          </motion.p>
        </motion.div>
      </section>

      <section className="mx-auto max-w-3xl px-6 pb-28">
        <AnimSection className="flex flex-col gap-4">
          {SECTIONS.map((s) => (
            <motion.div key={s.id} variants={fadeUp}>
              <LegalSection section={s} />
            </motion.div>
          ))}
        </AnimSection>
      </section>

      <Footer />
    </main>
  );
}
