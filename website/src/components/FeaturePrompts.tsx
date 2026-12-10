"use client";

import { useState, useEffect } from "react";

const PROMPTS = [
  "Replay the World Cup 2026 final 10,000 times — what if France had beaten Spain in the semi?",
  "Run a World Cup 2026 what-if from the quarter-finals and see how every title probability shifts.",
  "Replay the 2026 F1 championship from mid-season and check which drivers were mathematically eliminated.",
  "What's the optimal pit-stop strategy and undercut window if rain hits mid-stint at Suzuka?",
  "Compare two F1 drivers' race pace in a 2026 Grand Prix and tell me who's quicker.",
  "Build me the optimal Dream11 XI for any IPL fixture under the credit cap.",
];

export default function FeaturePrompts() {
  const [activeIndex, setActiveIndex] = useState(0);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      return;
    }

    const timer = setInterval(() => {
      setActiveIndex((current) => (current + 1) % PROMPTS.length);
    }, 4000);
    return () => clearInterval(timer);
  }, []);

  return (
    <section className="py-20 border-y border-white/5 bg-black/40 backdrop-blur-md">
      <div className="max-w-4xl mx-auto px-4 text-center">
        <h2 className="font-oswald text-2xl sm:text-3xl uppercase tracking-tight mb-12 text-white/90">
          Stuff that used to take hours and a dozen tabs <br/>
          <span className="text-white">now takes one sentence.</span>
        </h2>

        <div className="glass-panel p-6 sm:p-8 rounded-2xl relative min-h-[140px] flex items-center justify-center">
          {PROMPTS.map((prompt, index) => (
            <div
              key={index}
              className={`absolute w-full px-6 transition-all duration-700 ease-in-out ${
                index === activeIndex
                  ? "opacity-100 transform-none"
                  : index < activeIndex || (activeIndex === 0 && index === PROMPTS.length - 1)
                  ? "opacity-0 -translate-y-4 pointer-events-none"
                  : "opacity-0 translate-y-4 pointer-events-none"
              }`}
            >
              <div className="font-mono text-base sm:text-lg text-white/90 leading-relaxed">
                <span className="text-action-blue mr-3">&gt;</span>
                {prompt}
              </div>
            </div>
          ))}
          
          <div className="absolute bottom-4 left-0 right-0 flex justify-center gap-2">
            {PROMPTS.map((_, index) => (
              <button
                key={index}
                onClick={() => setActiveIndex(index)}
                className={`w-1.5 h-1.5 rounded-full transition-colors ${
                  index === activeIndex ? "bg-action-blue" : "bg-white/20 hover:bg-white/40"
                }`}
                aria-label={`Go to prompt ${index + 1}`}
              />
            ))}
          </div>
        </div>

        <p className="mt-6 text-xs text-white/40">
          Betting outputs surface probabilities and value — not guarantees. Not financial advice; bet responsibly.
        </p>
      </div>
    </section>
  );
}
