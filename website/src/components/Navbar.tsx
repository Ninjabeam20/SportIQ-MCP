import Link from "next/link";
import Image from "next/image";
import { LINKS } from "@/config/links";

export default function Navbar() {
  return (
    <nav className="fixed top-0 left-0 right-0 z-50 glass-panel border-b border-b-white/10">
      <div className="max-w-7xl mx-auto px-4 h-16 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 shrink-0">
          <Link href="/" className="flex items-center group">
            <Image
              src="/logo-full.png"
              alt="SportIQ"
              width={1476}
              height={488}
              priority
              className="h-8 sm:h-9 w-auto"
            />
          </Link>
        </div>

        <div className="hidden md:flex items-center gap-8">
          <Link href="/#features" className="text-sm text-white/80 hover:text-white transition-colors">Features</Link>
          <Link href="/#sponsor" className="text-sm text-white/80 hover:text-white transition-colors">Sponsor</Link>
          <Link href="/setup" className="text-sm text-white/80 hover:text-white transition-colors">Setup</Link>
          <a href={LINKS.github} target="_blank" rel="noopener noreferrer" className="text-sm text-white/80 hover:text-white transition-colors">GitHub</a>
        </div>

        <div className="flex items-center gap-2 sm:gap-4 shrink-0">
          <Link
            href="/setup"
            className="inline-flex items-center justify-center px-3 sm:px-4 py-1.5 sm:py-2 text-xs sm:text-sm font-medium text-white border border-white/20 rounded-lg hover:bg-white/10 transition-colors whitespace-nowrap"
          >
            Install free
          </Link>
          <a
            href={LINKS.sponsors}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center justify-center px-3 sm:px-4 py-1.5 sm:py-2 text-xs sm:text-sm font-medium text-action-blue border border-action-blue rounded-full hover:bg-action-blue hover:text-white transition-colors whitespace-nowrap"
          >
            Sponsor &rarr;
          </a>
        </div>
      </div>
    </nav>
  );
}
