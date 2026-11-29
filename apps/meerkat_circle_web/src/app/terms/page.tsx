import type { Metadata } from "next";
import Link from "next/link";
import { ArrowLeft, Compass, FileText, ShieldAlert } from "lucide-react";

export const metadata: Metadata = {
  title: "Terms of Service — Meerkat Circle",
  description:
    "Plain-English Terms of Service for Meerkat Circle. Consent-only location sharing, 1-payer family plans, and driving/SOS safety terms.",
};

const EFFECTIVE_DATE = "November 28, 2026";

export default function TermsOfServicePage() {
  return (
    <main className="min-h-screen bg-[#070b14] px-6 py-8 text-slate-100">
      <div className="mx-auto max-w-3xl space-y-8">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-5">
          <Link href="/" className="flex items-center gap-2 text-sm font-bold text-white">
            <Compass className="h-5 w-5 text-emerald-400" />
            Meerkat Circle
          </Link>
          <div className="flex items-center gap-3 text-xs font-medium">
            <Link href="/privacy" className="text-slate-300 hover:text-emerald-400">
              Privacy Policy
            </Link>
            <Link
              href="/"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300 hover:bg-slate-800 hover:text-white"
            >
              <ArrowLeft className="h-3.5 w-3.5" /> Back to Map
            </Link>
          </div>
        </header>

        <section className="space-y-3">
          <p className="text-xs font-semibold uppercase tracking-wider text-emerald-400">
            Effective {EFFECTIVE_DATE}
          </p>
          <h1 className="text-3xl font-extrabold tracking-tight text-white sm:text-4xl">
            Terms of Service
          </h1>
          <p className="text-sm leading-relaxed text-slate-300">
            Welcome to Meerkat Circle (operated by OpenMeerkat at{" "}
            <span className="text-slate-100">meerkatcircle.app</span> and{" "}
            <span className="text-slate-100">meerkatcircle.com</span> and on iOS, Android, and
            desktop). By creating an account or joining a Circle, you agree to these simple, fair
            terms.
          </p>
        </section>

        {/* Consent & Safety Summary Box */}
        <section className="rounded-2xl border border-amber-500/35 bg-amber-500/10 p-5">
          <div className="flex items-center gap-2 text-amber-300">
            <ShieldAlert className="h-5 w-5" />
            <h2 className="text-base font-bold text-white">Key Rules in Plain English</h2>
          </div>
          <ul className="mt-3 space-y-2 text-sm leading-relaxed text-slate-200">
            <li>
              <strong className="text-white">Consent Only — Never Secret Tracking:</strong> Only
              share locations with people who know and agree to be in your Circle (or your minor
              children / dependents under your legal care). Secretly installing Meerkat Circle on
              someone else&apos;s phone is strictly forbidden.
            </li>
            <li>
              <strong className="text-white">Your Data Stays Yours:</strong> We only show your
              location to the Circle(s) you choose, and we never sell or broker your data (see our{" "}
              <Link href="/privacy" className="text-emerald-300 underline hover:text-emerald-200">
                Privacy Policy
              </Link>
              ).
            </li>
            <li>
              <strong className="text-white">Not a 911 or Legal Speedometer Replacement:</strong>{" "}
              Emergency SOS alerts your Circle members — it does <strong>not</strong> call 911 or
              dispatch emergency responders. Always follow posted road signs and call local
              emergency services in an emergency.
            </li>
          </ul>
        </section>

        <article className="space-y-6 text-sm leading-relaxed text-slate-300">
          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">1. Eligibility &amp; Consent</h2>
            <p>
              You must be at least 13 years old (or the minimum age required in your country) to
              create an account, or use the app with a parent or legal guardian&apos;s permission as
              part of a family Circle.
            </p>
            <p>
              You agree that every adult whose device joins your Circle has knowingly consented to
              sharing their location, and you will never use Meerkat Circle for stalking,
              harassment, unauthorized surveillance, or unlawful monitoring. We reserve the right to
              suspend or terminate any account that violates this rule.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">
              2. Private Circles &amp; Location Sharing Control
            </h2>
            <p>
              Meerkat Circle only shares your location with the specific Circle(s) you create or
              join using an invite code. Every member can pause sharing at any time with{" "}
              <strong>Sharing: OFF</strong>, or leave a Circle completely. Circle organizers are
              responsible for keeping their 6-character invite codes private and rotating them if
              shared unintentionally.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">
              3. 1-Payer Subscriptions, Trials &amp; Cancellation
            </h2>
            <ul className="list-disc space-y-1.5 pl-5">
              <li>
                <strong className="text-slate-100">Free Starter Circle:</strong> Includes up to 2
                people free so you can test Meerkat Circle with a partner, parent, or friend.
              </li>
              <li>
                <strong className="text-slate-100">Family Circle:</strong> $4.99/month or $49/year —
                1 person pays and covers up to 6 people in the Circle.
              </li>
              <li>
                <strong className="text-slate-100">Extended Circle:</strong> $8.99/month or $89/year
                — 1 person pays and covers up to 15 people in the Circle.
              </li>
              <li>
                <strong className="text-slate-100">Everyone Else Joins Free:</strong> Invited
                members are never charged to join a paid Circle.
              </li>
              <li>
                <strong className="text-slate-100">Auto-Renewal &amp; Cancellation:</strong> Paid
                subscriptions renew automatically unless canceled before the end of the current
                billing period or free trial via Stripe billing portal, Apple App Store Settings, or
                Google Play Subscriptions.
              </li>
            </ul>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">
              4. Teen Driver Safety, GPS Accuracy &amp; Emergency SOS Disclaimer
            </h2>
            <p>
              GPS accuracy, cell coverage, phone battery-saver settings, and OpenStreetMap road
              speed-limit data can vary by location and device. Accordingly:
            </p>
            <ul className="list-disc space-y-1.5 pl-5">
              <li>
                <strong className="text-slate-100">Driving Safety:</strong> Posted road signs and
                local traffic laws always take precedence over speed limits shown in the app. Do not
                interact with Meerkat Circle while driving.
              </li>
              <li>
                <strong className="text-slate-100">Emergency SOS:</strong> Tapping SOS notifies your
                Circle members with your last known GPS location. It does{" "}
                <strong>not</strong> contact 911, police, fire, or medical services. Always dial 911
                (or your local emergency number) in a real emergency.
              </li>
            </ul>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">5. Acceptable Use</h2>
            <p>
              You agree not to abuse, reverse-engineer, scrape, overload, or interfere with Meerkat
              Circle servers, APIs, or other users&apos; Circles, nor use the service for any
              illegal purpose.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">
              6. Availability &amp; Limitation of Liability
            </h2>
            <p>
              Meerkat Circle is provided on an &ldquo;as is&rdquo; and &ldquo;as available&rdquo;
              basis. While we work hard to keep live maps and alerts reliable, we cannot guarantee
              uninterrupted GPS delivery, cellular connectivity, or zero downtime. To the maximum
              extent permitted by law, OpenMeerkat and its operators are not liable for indirect,
              incidental, or consequential damages arising from use of the app, delayed alerts, or
              inaccurate GPS/speed readings.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">7. Account Termination &amp; Changes</h2>
            <p>
              You may stop using Meerkat Circle and delete your account at any time. If we make
              material updates to these Terms or our Privacy Policy, we will update the effective
              date above and notify active users in the app or by email.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">8. Contact</h2>
            <p>
              Questions about these Terms or your subscription? Email us at{" "}
              <a
                href="mailto:support@openmeerkat.com"
                className="text-emerald-400 underline hover:text-emerald-300"
              >
                support@openmeerkat.com
              </a>
              .
            </p>
          </section>
        </article>

        <footer className="flex flex-wrap items-center justify-between gap-4 border-t border-slate-800 pt-6 text-xs text-slate-500">
          <span className="inline-flex items-center gap-1.5">
            <FileText className="h-3.5 w-3.5 text-emerald-400" />
            Meerkat Circle · Terms of Service
          </span>
          <div className="flex items-center gap-4">
            <Link href="/privacy" className="hover:text-emerald-400">
              Privacy Policy
            </Link>
            <Link href="/pricing" className="hover:text-emerald-400">
              Pricing
            </Link>
            <Link href="/" className="hover:text-emerald-400">
              Home
            </Link>
          </div>
        </footer>
      </div>
    </main>
  );
}
