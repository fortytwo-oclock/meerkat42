import type { Metadata } from "next";
import Link from "next/link";
import { ArrowLeft, Compass, Lock, ShieldCheck } from "lucide-react";

export const metadata: Metadata = {
  title: "Privacy Policy — Meerkat Circle",
  description:
    "Plain-English Privacy Policy for Meerkat Circle. We do not track anyone without consent and we never share or sell your location with anyone except the people you choose.",
};

const EFFECTIVE_DATE = "November 28, 2026";

export default function PrivacyPolicyPage() {
  return (
    <main className="min-h-screen bg-[#070b14] px-6 py-8 text-slate-100">
      <div className="mx-auto max-w-3xl space-y-8">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-5">
          <Link href="/" className="flex items-center gap-2 text-sm font-bold text-white">
            <Compass className="h-5 w-5 text-emerald-400" />
            Meerkat Circle
          </Link>
          <div className="flex items-center gap-3 text-xs font-medium">
            <Link href="/terms" className="text-slate-300 hover:text-emerald-400">
              Terms of Service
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
            Privacy Policy
          </h1>
          <p className="text-sm leading-relaxed text-slate-300">
            Meerkat Circle (&ldquo;we&rdquo;, &ldquo;us&rdquo;, &ldquo;our&rdquo;, operated by
            OpenMeerkat) is built for families and close friends who want simple peace of mind
            without surveillance capitalism. Here is our policy in plain English.
          </p>
        </section>

        {/* Plain-English Promise Box */}
        <section className="rounded-2xl border border-emerald-500/40 bg-emerald-500/10 p-5">
          <div className="flex items-center gap-2 text-emerald-300">
            <ShieldCheck className="h-5 w-5" />
            <h2 className="text-base font-bold text-white">Our Privacy Promise</h2>
          </div>
          <ul className="mt-3 space-y-2 text-sm leading-relaxed text-slate-200">
            <li>
              <strong className="text-white">We are NOT tracking you.</strong> Your phone only
              sends location updates when you sign in, join or create a Circle, grant location
              permission, and keep sharing turned ON.
            </li>
            <li>
              <strong className="text-white">
                We NEVER share your location with anyone except the people you choose.
              </strong>{" "}
              Your location is visible only to members of the private Circle(s) you explicitly
              create or join with an invite code.
            </li>
            <li>
              <strong className="text-white">
                Zero ads. Zero data brokers. Zero insurance resale.
              </strong>{" "}
              We never sell, rent, license, or share your location history or driving speed data
              with advertisers, marketing networks, data brokers, or auto insurance companies.
            </li>
            <li>
              <strong className="text-white">You are always in control.</strong> Tap{" "}
              <em>Sharing: OFF</em> anytime to pause updates immediately, leave any Circle in one
              tap, or delete your account and data permanently.
            </li>
          </ul>
        </section>

        <article className="space-y-6 text-sm leading-relaxed text-slate-300">
          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">1. Information You Choose to Share</h2>
            <p>We only collect the minimum information required to make Meerkat Circle work:</p>
            <ul className="list-disc space-y-1.5 pl-5">
              <li>
                <strong className="text-slate-100">Account Details:</strong> Your name, email
                address, and sign-in credentials (Google, Apple, Passkey, email code, or password)
                so your family knows who you are.
              </li>
              <li>
                <strong className="text-slate-100">Voluntary Location &amp; Device Status:</strong>{" "}
                When you join a Circle and leave sharing ON, your device sends GPS coordinates,
                approximate accuracy, battery percentage/charging status, and movement speed (when
                driving) so your Circle can see you on the map and receive Saved Place arrival/leave
                alerts.
              </li>
              <li>
                <strong className="text-slate-100">Saved Places &amp; Check-Ins:</strong> Custom
                Places your Circle creates (like &ldquo;Home&rdquo; or &ldquo;School&rdquo;),
                optional Slow Zone speed limits, quick &ldquo;I&apos;m Here&rdquo; notes, and
                Emergency SOS alerts you intentionally trigger.
              </li>
              <li>
                <strong className="text-slate-100">Subscription Status:</strong> If you are the 1
                person paying for a Family or Extended Circle, Stripe, Apple App Store, or Google
                Play handles your payment card directly. We never see or store your full credit card
                number — we only store your active plan status.
              </li>
            </ul>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">
              2. Who Can See Your Location (Only Who You Choose)
            </h2>
            <p>
              Your location is strictly private to the Circle(s) you actively belong to. Nobody
              else — not other Meerkat Circle users, not advertisers, not third-party analytics
              companies — can view or search your location.
            </p>
            <p>
              If you tap <strong>Sharing: OFF</strong>, your phone stops sending updates and your
              Circle sees that your location is paused. If you leave a Circle or are removed, that
              Circle immediately loses access to your live location.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">3. What We Never Do</h2>
            <ul className="list-disc space-y-1.5 pl-5">
              <li>We do NOT secretly track anyone or run hidden/stealth background surveillance.</li>
              <li>We do NOT sell, rent, or monetize your GPS coordinates, routes, or driving habits.</li>
              <li>We do NOT embed third-party ad SDKs, cross-app tracking pixels, or data brokers.</li>
              <li>We do NOT share driving speed alerts with auto insurers or credit/risk agencies.</li>
            </ul>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">
              4. Infrastructure Providers Strictly Needed to Run the App
            </h2>
            <p>
              To deliver maps, sign-in, and subscriptions reliably, Meerkat Circle relies on a small
              number of infrastructure providers acting solely to provide the service:
            </p>
            <ul className="list-disc space-y-1.5 pl-5">
              <li>
                <strong className="text-slate-100">
                  OpenMeerkat First-Party Authentication (Google / Apple / Passkeys / Email OTP):
                </strong>{" "}
                Handles secure account sign-in directly on OpenMeerkat infrastructure without
                third-party auth brokers.
              </li>
              <li>
                <strong className="text-slate-100">Stripe / Apple / Google (Billing):</strong>{" "}
                Processes optional subscriptions for the Circle organizer.
              </li>
              <li>
                <strong className="text-slate-100">
                  OpenFreeMap &amp; OpenStreetMap (Maps &amp; Road Speed Limits):
                </strong>{" "}
                Provides clean street map tiles and, when Teen Driver Safety is enabled by a Circle,
                looks up public posted speed limits for a road coordinate. Speed-limit lookups send
                only the anonymous map coordinate — never your name, email, phone ID, or account
                information.
              </li>
            </ul>
            <p>
              We may also disclose information only if strictly required by a valid legal order
              (such as a court subpoena) or to respond to an imminent threat to physical safety.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">
              5. Background Location Permission (Mobile Apps)
            </h2>
            <p>
              On iOS and Android, Meerkat Circle asks for optional &ldquo;Always&rdquo; background
              location permission solely so your chosen Circle can receive automatic Home/School
              arrival alerts, Teen Driver safety checks, and live map updates when the app is
              closed. You can disable location permission or switch to &ldquo;While Using&rdquo; at
              any time in your phone&apos;s Settings or tap <strong>Sharing: OFF</strong> inside the
              app.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">
              6. Transparency for Teens &amp; Family Members
            </h2>
            <p>
              Meerkat Circle is designed for transparent, consent-based family safety. Whenever
              location sharing or Teen Driver Safety is turned on, that member can clearly see it in
              their own app, view their own 7-day Driving Safety Score, and see every rule set by
              the Circle organizer.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">7. Data Retention &amp; Deletion</h2>
            <p>
              Recent route history (&ldquo;Today&apos;s Route&rdquo;) is stored only in a short
              rolling window and automatically pruned. You may leave any Circle or request full
              account deletion at any time inside the app or by emailing{" "}
              <a
                href="mailto:privacy@openmeerkat.com"
                className="text-emerald-400 underline hover:text-emerald-300"
              >
                privacy@openmeerkat.com
              </a>
              . When you delete your account, your profile, location history, and check-ins are
              permanently erased.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">8. Security</h2>
            <p>
              All location updates, check-ins, and API requests are encrypted in transit over HTTPS
              (TLS). Access to every Circle is strictly gated by authenticated membership tokens and
              unique 6-character invite codes that the organizer can rotate anytime.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-lg font-bold text-white">9. Contact Us</h2>
            <p>
              Have a privacy question or want your data exported or deleted? Reach us directly at{" "}
              <a
                href="mailto:privacy@openmeerkat.com"
                className="text-emerald-400 underline hover:text-emerald-300"
              >
                privacy@openmeerkat.com
              </a>
              .
            </p>
          </section>
        </article>

        <footer className="flex flex-wrap items-center justify-between gap-4 border-t border-slate-800 pt-6 text-xs text-slate-500">
          <span className="inline-flex items-center gap-1.5">
            <Lock className="h-3.5 w-3.5 text-emerald-400" />
            Meerkat Circle · Private &amp; Ad-Free Location Sharing
          </span>
          <div className="flex items-center gap-4">
            <Link href="/terms" className="hover:text-emerald-400">
              Terms of Service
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
