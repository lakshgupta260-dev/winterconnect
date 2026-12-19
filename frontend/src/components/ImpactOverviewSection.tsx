import {
  Bot,
  Boxes,
  CheckCircle2,
  HeartHandshake,
  MessageSquare,
  PhoneCall,
  ShieldCheck,
  Sparkles,
  Truck,
} from "lucide-react";
import { ParallaxLayer, RevealBlock } from "./ScrollReveal";

const BENEFITS = [
  {
    eyebrow: "Inclusive & Accessible",
    title: "Zero-Barrier Relief Intake & Tracking",
    desc: "Anyone can submit a winter-relief request without signing in—and volunteers or citizens can register needs on behalf of people without smartphones.",
    tag: "No Login Needed",
    icon: HeartHandshake,
    iconCls: "bg-sky-50 text-sky-700 dark:bg-sky-950/70 dark:text-sky-300",
  },
  {
    eyebrow: "AI-Powered Intelligence",
    title: "Instant Urgency Triage & Duplicate Checks",
    desc: "Amazon Bedrock analyzes unstructured emergency descriptions, estimates supply quantities, and flags duplicate shelter reports automatically.",
    tag: "Amazon Bedrock",
    icon: Bot,
    iconCls: "bg-violet-50 text-violet-700 dark:bg-violet-950/70 dark:text-violet-300",
  },
  {
    eyebrow: "Zero Stock Drift",
    title: "Explainable Allocation & 6-Bucket Ledger",
    desc: "Ranked warehouse recommendations reserve blankets and essentials inside atomic DynamoDB transactions—preventing double-allocation or negative stock.",
    tag: "ACID Inventory",
    icon: Boxes,
    iconCls: "bg-indigo-50 text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300",
  },
  {
    eyebrow: "Last-Mile Accountability",
    title: "Verified Delivery & Confirmation Codes",
    desc: "Volunteers update delivery stages with optional S3 photo proof while recipients independently confirm handover using a private confirmation code.",
    tag: "Proof of Delivery",
    icon: Truck,
    iconCls: "bg-amber-50 text-amber-700 dark:bg-amber-950/70 dark:text-amber-300",
  },
  {
    eyebrow: "Field Outreach",
    title: "WhatsApp Task Menu & Bilingual Voice AI",
    desc: "Volunteers link WhatsApp via zero-OTP confirmation for live task lookups or trigger read-only Vapi voice briefings in English, Hindi, and Hinglish.",
    tag: "WhatsApp + Vapi AI",
    icon: PhoneCall,
    iconCls: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/70 dark:text-emerald-300",
  },
  {
    eyebrow: "Organised Governance",
    title: "Role & Multi-NGO Access Control",
    desc: "Amazon Cognito isolates Admin, Coordinator, and Volunteer permissions—keeping new coordinator signups pending until verified by an Administrator.",
    tag: "Cognito RBAC",
    icon: ShieldCheck,
    iconCls: "bg-rose-50 text-rose-700 dark:bg-rose-950/70 dark:text-rose-300",
  },
];

const PILLARS = [
  { label: "Accessible", note: "No smartphone or login needed for people in need", icon: HeartHandshake },
  { label: "Organised", note: "AI triage, explainable matching & NGO isolation", icon: Sparkles },
  { label: "Accountable", note: "6-bucket stock ledger, proof photos & receipt codes", icon: CheckCircle2 },
  { label: "Connected", note: "Web consoles synced with WhatsApp & Hindi/English voice", icon: MessageSquare },
];

export function ImpactOverviewSection() {
  return (
    <section
      aria-labelledby="winterconnect-impact-heading"
      className="mt-16 border-t border-slate-200/80 pt-14 dark:border-slate-800/80"
    >
      {/* Header */}
      <RevealBlock distancePx={20} durationMs={700}>
        <div className="mx-auto max-w-3xl text-center">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-sky-200 bg-sky-50 px-3.5 py-1 text-xs font-bold uppercase tracking-wider text-sky-800 dark:border-sky-800 dark:bg-sky-950/70 dark:text-sky-300">
            <Sparkles className="h-3.5 w-3.5" />
            Platform Impact &amp; Capabilities
          </span>
          <h2
            id="winterconnect-impact-heading"
            className="mt-3 text-3xl font-extrabold tracking-tight text-slate-900 dark:text-white sm:text-4xl"
          >
            Built for Accessible, Organised &amp; Accountable Winter Relief
          </h2>
          <p className="mt-3 text-base leading-relaxed text-slate-600 dark:text-slate-300">
            From intelligent request analysis to resource allocation and multilingual voice assistance,
            WinterConnect brings every part of winter-relief coordination together.
          </p>
        </div>
      </RevealBlock>

      {/* 4 Core Impact Pillars */}
      <div className="mt-8 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {PILLARS.map((pillar, index) => {
          const Icon = pillar.icon;
          return (
            <RevealBlock key={pillar.label} className="h-full" delayMs={index * 75} distancePx={20} durationMs={660}>
              <div className="h-full rounded-2xl border border-sky-200/80 bg-sky-50/50 p-4 transition-all duration-200 hover:-translate-y-0.5 hover:border-sky-300 hover:bg-white hover:shadow-sm dark:border-sky-900/50 dark:bg-sky-950/20 dark:hover:bg-slate-900">
                <div className="flex items-center gap-2.5">
                  <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-600 text-white dark:bg-sky-500">
                    <Icon className="h-4 w-4" />
                  </span>
                  <span className="text-sm font-extrabold text-slate-900 dark:text-white">
                    {pillar.label}
                  </span>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                  {pillar.note}
                </p>
              </div>
            </RevealBlock>
          );
        })}
      </div>

      {/* 6 Benefit & Feature Cards */}
      <div className="mt-6 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        {BENEFITS.map((item, index) => {
          const Icon = item.icon;
          return (
            <RevealBlock key={item.title} className="h-full" delayMs={(index % 3) * 85} distancePx={24} durationMs={700} scaleFrom={0.985}>
              <div className="group h-full rounded-2xl border border-slate-200/90 bg-white p-5 shadow-sm transition-all duration-200 hover:-translate-y-0.5 hover:border-sky-300 hover:shadow-md dark:border-slate-800 dark:bg-slate-900 dark:hover:border-sky-700">
                <div className="flex items-center justify-between gap-2">
                  <span
                    className={`flex h-10 w-10 items-center justify-center rounded-xl transition-transform duration-200 group-hover:scale-105 ${item.iconCls}`}
                  >
                    <Icon className="h-5 w-5" />
                  </span>
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                    {item.tag}
                  </span>
                </div>
                <div className="mt-3.5 text-[11px] font-bold uppercase tracking-wider text-sky-700 dark:text-sky-400">
                  {item.eyebrow}
                </div>
                <h3 className="mt-1 text-base font-extrabold text-slate-900 dark:text-white">
                  {item.title}
                </h3>
                <p className="mt-1.5 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
                  {item.desc}
                </p>
              </div>
            </RevealBlock>
          );
        })}
      </div>

      {/* Closing Outro Banner */}
      <ParallaxLayer maxOffsetPx={8}>
        <RevealBlock distancePx={22} durationMs={740} scaleFrom={0.985}>
          <div className="mt-8 rounded-3xl border border-sky-200 bg-gradient-to-r from-sky-50 via-white to-sky-50 px-6 py-8 text-center shadow-sm dark:border-sky-800/80 dark:from-sky-950/40 dark:via-slate-900 dark:to-sky-950/40 sm:px-10">
            <div className="text-xs font-bold uppercase tracking-widest text-sky-700 dark:text-sky-400">
              Built on AWS
            </div>
            <h3 className="mt-2 text-2xl font-extrabold tracking-tight text-slate-900 dark:text-white sm:text-3xl">
              WinterConnect — One Platform. Connected Relief. Warmer Communities.
            </h3>
            <p className="mx-auto mt-3 max-w-3xl text-sm leading-relaxed text-slate-600 dark:text-slate-300 sm:text-base">
              From intelligent request analysis to resource allocation and multilingual voice
              assistance, WinterConnect makes winter relief more accessible, organised and accountable.
            </p>
          </div>
        </RevealBlock>
      </ParallaxLayer>
    </section>
  );
}
