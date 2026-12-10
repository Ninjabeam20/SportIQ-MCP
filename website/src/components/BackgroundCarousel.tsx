"use client";

import { useState, useEffect } from "react";
import Image from "next/image";

const IMAGES = [
  "/bg-football.webp",
  "/bg-f1.webp",
  "/bg-cricket.webp",
];

export default function BackgroundCarousel() {
  const [activeIndex, setActiveIndex] = useState(0);

  useEffect(() => {
    const mediaQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (mediaQuery.matches) {
      return;
    }

    const timer = setInterval(() => {
      setActiveIndex((current) => (current + 1) % IMAGES.length);
    }, 6000);

    const handleChange = (e: MediaQueryListEvent) => {
      if (e.matches) {
        clearInterval(timer);
      }
    };
    mediaQuery.addEventListener("change", handleChange);

    return () => {
      clearInterval(timer);
      mediaQuery.removeEventListener("change", handleChange);
    };
  }, []);

  const nextIndex = (activeIndex + 1) % IMAGES.length;

  return (
    <div className="fixed inset-0 z-[-1] bg-sky-canvas overflow-hidden">
      {IMAGES.map((src, index) => {
        if (index !== activeIndex && index !== nextIndex) {
          return null;
        }
        return (
          <div
            key={src}
            className={`absolute inset-0 transition-opacity duration-1000 ease-in-out motion-reduce:transition-none ${
              index === activeIndex ? "opacity-100" : "opacity-0"
            }`}
          >
            <div className="absolute inset-0 bg-black/70 z-10" />
            <Image
              src={src}
              alt="SportIQ Background"
              fill
              sizes="100vw"
              className="object-cover object-center scale-105"
              priority={index === 0}
            />
          </div>
        );
      })}
    </div>
  );
}
