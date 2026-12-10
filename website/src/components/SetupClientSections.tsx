"use client";

import { useState } from "react";
import { Check, Copy } from "lucide-react";
import { LINKS } from "@/config/links";

export function CopyHostedUrlButton() {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    navigator.clipboard.writeText(LINKS.hostedMcp);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <button
      type="button"
      onClick={handleCopy}
      className="inline-flex items-center justify-center gap-2 px-6 py-3 text-base font-medium text-white bg-action-blue rounded-full hover:bg-action-blue/90 transition-colors cursor-pointer"
    >
      {copied ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />}
      {copied ? "Copied hosted URL" : "Copy hosted URL"}
    </button>
  );
}

const REMOTE_SNIPPETS = [
  {
    id: "claude-code",
    client: "Claude Code",
    subtitle: "Run in your terminal",
    code: `claude mcp add --transport http sportiq ${LINKS.hostedMcp}`,
  },
  {
    id: "cursor",
    client: "Cursor",
    subtitle: "~/.cursor/mcp.json or .cursor/mcp.json",
    code: `{
  "mcpServers": {
    "sportiq": {
      "url": "${LINKS.hostedMcp}"
    }
  }
}`,
  },
  {
    id: "vscode",
    client: "VS Code",
    subtitle: ".vscode/mcp.json",
    code: `{
  "servers": {
    "sportiq": {
      "type": "http",
      "url": "${LINKS.hostedMcp}"
    }
  }
}`,
  },
] as const;

export function RemoteClientSnippets() {
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const copySnippet = (text: string, id: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  return (
    <section id="remote-configs" className="py-12 scroll-mt-20">
      <div className="max-w-5xl mx-auto px-4">
        <div className="text-center mb-10">
          <h2 className="font-oswald text-2xl sm:text-3xl uppercase tracking-tight mb-3 text-white">
            Remote HTTP snippets
          </h2>
          <p className="text-sm text-white/60 max-w-2xl mx-auto">
            Connect directly to{" "}
            <code className="font-mono text-action-blue">{LINKS.hostedMcp}</code>{" "}
            from Claude Code, Cursor, or VS Code — no local Python install required.
          </p>
        </div>

        <div className="grid gap-6">
          {REMOTE_SNIPPETS.map((snippet) => (
            <div key={snippet.id} className="glass-panel rounded-2xl p-6">
              <div className="flex items-center justify-between gap-4 mb-3">
                <div>
                  <h3 className="font-oswald text-xl uppercase tracking-tight text-white">
                    {snippet.client}
                  </h3>
                  <p className="font-mono text-xs text-white/50">{snippet.subtitle}</p>
                </div>
                <button
                  type="button"
                  onClick={() => copySnippet(snippet.code, snippet.id)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-white/15 text-xs font-medium text-white/80 hover:text-white hover:bg-white/10 transition-colors cursor-pointer"
                  aria-label={`Copy ${snippet.client} configuration`}
                >
                  {copiedId === snippet.id ? (
                    <>
                      <Check className="w-3.5 h-3.5 text-action-blue" />
                      Copied
                    </>
                  ) : (
                    <>
                      <Copy className="w-3.5 h-3.5" />
                      Copy
                    </>
                  )}
                </button>
              </div>
              <pre className="bg-black/40 p-4 rounded-xl overflow-x-auto text-sm font-mono text-white border border-white/5">
                <code>{snippet.code}</code>
              </pre>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
