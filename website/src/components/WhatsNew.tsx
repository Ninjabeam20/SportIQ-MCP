import { LINKS } from "@/config/links";

const ITEMS = [
  {
    sport: "⚽ Football",
    accent: "border-t-sport-football",
    title: "Explicit key guard",
    body: "football-data.org now enforces FOOTBALLDATA_KEY explicitly via MissingCredentialsError instead of running silently without credentials, keeping fallback chains predictable alongside the frozen World Cup 2026 Elo seed.",
  },
  {
    sport: "🏎️ F1",
    accent: "border-t-sport-f1",
    title: "Pit, undercut & weather fixes",
    body: "Fixed pit-strategy tyre-life windowing, decision-time weather sampling, target-pits-later undercut pace inputs, rain judgement on recent laps, and qualifying errors when no laps exist.",
  },
  {
    sport: "🏏 Cricket",
    accent: "border-t-sport-cricket",
    title: "Roles, bowlers & team guard",
    body: "Normalized WK-Batsman and all-rounder role aliases for Dream11 selection, calibrated bowler form-index scoring, and added a same-team validation guard on head-to-head match predictions.",
  },
  {
    sport: "⚙️ Platform",
    accent: "border-t-action-blue",
    title: "Key hints & runtime hardening",
    body: "Error envelopes now surface missing env var names automatically, rate limits bucket by IPv6 /64 with per-client daily quota shares, Python requires >=3.11.5, and dependencies are updated.",
  },
];

export default function WhatsNew() {
  return (
    <section id="whats-new" className="py-24">
      <div className="max-w-7xl mx-auto px-4">
        <div className="text-center mb-12">
          <h2 className="font-oswald text-3xl sm:text-4xl uppercase tracking-tight mb-4">
            New in <span className="text-action-blue">v0.4.1</span>
          </h2>
          <p className="text-white/70 max-w-xl mx-auto">
            Model accuracy fixes across football, F1, and cricket, clearer missing-key suggestions, and production hardening. Hosted users get it automatically.
          </p>
        </div>

        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-6">
          {ITEMS.map((item) => (
            <div
              key={item.title}
              className={`glass-panel rounded-2xl p-6 border-t-2 ${item.accent}`}
            >
              <p className="text-xs font-medium uppercase tracking-wide text-white/60 mb-2">{item.sport}</p>
              <h3 className="font-oswald text-xl uppercase tracking-tight mb-3">{item.title}</h3>
              <p className="text-white/70 text-sm leading-relaxed">{item.body}</p>
            </div>
          ))}
        </div>

        <p className="text-center mt-8 text-sm">
          <a href={LINKS.latestRelease} className="text-action-blue hover:underline">
            Full release notes →
          </a>
        </p>
      </div>
    </section>
  );
}
