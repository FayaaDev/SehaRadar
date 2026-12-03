import type { Audit } from "./audit.ts";

const chars: Record<string, string> = {
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
};

function escape(value: string): string {
  return value.replace(/[&<>"']/g, (char) => chars[char]);
}

function time(value: string): string {
  const label = new Intl.DateTimeFormat("en-GB", {
    dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Riyadh",
  }).format(new Date(value));
  return `<time datetime="${escape(value)}">${escape(label)}</time>`;
}

export function report(audits: Audit[]): string {
  const entries = audits.map(({ decision, conversationId, stages }) => `
    <article>
      <h2><a href="${escape(decision.article)}" dir="auto">${escape(decision.title)}</a></h2>
      <p><a href="${escape(decision.source)}">Open the cited source</a> · Meko record <code>${escape(conversationId)}</code></p>
      <ol>
        ${stages.map(({ actor, at, outcome, why }) => `
          <li><p class="stamp">${time(at)} · ${escape(actor)}</p>
          <strong>${escape(outcome)}</strong><p>${escape(why)}</p></li>`).join("")}
      </ol>
    </article>`).join("");
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SehaRadar · How the news reached the page</title>
<style>
  body { margin: 0; color: #162d2c; background: #f4faf7; font: 1rem/1.55 system-ui, sans-serif; }
  main { max-width: 55rem; padding: 2rem 1.25rem 4rem; margin: auto; }
  h1 { font-size: clamp(2.5rem, 8vw, 5rem); line-height: 1; margin: .3em 0; max-width: 11ch; }
  a { color: #055d54; text-underline-offset: .16em; overflow-wrap: anywhere; }
  article { border-top: 1px solid #6e9991; padding: 1.25rem 0; margin-top: 2rem; }
  ol { margin-left: .6rem; border-left: 2px solid #6e9991; padding-left: 1.6rem; }
  li { margin-bottom: 1rem; padding-left: .35rem; }
  li p { margin: .15rem 0; }
  code { overflow-wrap: anywhere; }
  .stamp { font: .87rem/1.5 ui-monospace, monospace; color: #365550; }
</style></head><body><main>
  <p class="stamp">SehaRadar · ContextCon · Editorial audit</p>
  <h1>How the news reached the page</h1>
  <p>${audits.length} published articles from the <a href="https://seharadar.com/news/">live newsroom</a>.
     Each trail was reconstructed from production records and read back from Meko.
     Times are Riyadh time. Only published cases are included.</p>
  ${entries}
</main></body></html>`;
}
