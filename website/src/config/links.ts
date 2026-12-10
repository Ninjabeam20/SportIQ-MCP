export const LINKS = {
  // Buy / support — pricing lives on GitHub Sponsors
  sponsors: "https://github.com/sponsors/Ninjabeam20",
  // Install
  pypi: "https://pypi.org/project/sportiq-mcp/",
  // Free hosted demo server (custom connector) — every tool free right now
  hostedMcp: "https://sportiq.utkarshgupta.org/mcp",
  // Source
  github: "https://github.com/Ninjabeam20/SportIQ-MCP",
  demoVideo: "https://github.com/Ninjabeam20/SportIQ-MCP/blob/main/docs/assets/SportIQ.mp4",
  // Release notes for the version announced in the Hero badge
  latestRelease: "https://github.com/Ninjabeam20/SportIQ-MCP/releases/tag/v0.4.1",
  registry: "https://registry.modelcontextprotocol.io",
  registryId: "io.github.Ninjabeam20/sportiq-mcp",
  email: "utkarshgupta885@gmail.com",
} as const;

export type Plan = "supporter" | "backer" | "lifetime";

export type Tier = {
  plan: Plan;
  name: string;
  price: string;
  cadence: string;
  tagline: string;
  featured?: boolean;
  badge?: string;
};

// Single source of truth for sponsorship tiers. All tiers check out on GitHub
// Sponsors. Every tool is free for everyone — sponsoring is purely voluntary
// support, not an unlock.
export const PRICING: Tier[] = [
  {
    plan: "supporter",
    name: "Supporter",
    price: "$5",
    cadence: "/mo",
    tagline: "Chip in monthly to help cover hosting and data costs.",
  },
  {
    plan: "backer",
    name: "Backer",
    price: "$10",
    cadence: "/mo",
    tagline: "Back the project seriously and keep all 46 tools maintained.",
    featured: true,
  },
  {
    plan: "lifetime",
    name: "Lifetime",
    price: "$49",
    cadence: "once",
    tagline: "One-time thank-you that funds the servers for good.",
  },
];
