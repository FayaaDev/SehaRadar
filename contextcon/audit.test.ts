import { expect, test } from "bun:test";
import { archive, decisionsSchema, type CallTool } from "./audit.ts";
import { report } from "./report.ts";

const timestamp = "2026-11-08T12:00:00.000Z";
const rows = Array.from({ length: 10 }, (_, index) => ({
  article: `https://seharadar.com/test-${index}/`,
  source: "https://example.org/report",
  title: '<Test "article">',
  captured_at: timestamp,
  assessment: { model: "jev-1.13.0", policy: "source-editorial-v1", confidence: 0.94, at: timestamp },
  drafted_at: timestamp,
  delivered_at: timestamp,
  published_at: timestamp,
}));

test("only distinct public newsroom article URLs pass the input boundary", () => {
  expect(decisionsSchema.safeParse(rows).success).toBe(true);
  expect(decisionsSchema.safeParse([...rows, rows[0]]).success).toBe(false);
  expect(decisionsSchema.safeParse([{ ...rows[0], article: "https://seharadar.com/?token=x" }, ...rows.slice(1)]).success).toBe(false);
});

test("publishes each attributed turn once and renders the verified trace", async () => {
  const messages = new Map<unknown, Record<string, unknown>>();
  let reads = 0;
  const call: CallTool = async (name, args) => {
    if (name === "conversation_create") return { id: "trace-01" };
    expect(args.conversation_id).toBe("trace-01");
    expect(args.agent_id).toBe("seharadar-newsroom-audit");
    if (name === "conversation_add_message") {
      messages.set(args.seed, args);
      return { status: "accepted" };
    }
    reads++;
    return { id: "trace-01", messages: reads === 1 ? null : [...messages.values()].reverse() };
  };
  const row = decisionsSchema.parse(rows)[0];
  await archive(row, call);
  expect(reads).toBe(2);
  const audit = await archive(row, call);
  expect(messages.size).toBe(5);
  expect(audit.stages[0].actor).toBe("Source collector");
  const page = report([audit]);
  expect(page).toContain("Eligible for drafting.");
  expect(page).toContain("trace-01");
  expect(page).toContain("&lt;Test &quot;article&quot;&gt;");
  expect(page).not.toContain(row.title);
  messages.set("extra", {});
  await expect(archive(row, call)).rejects.toThrow();
});
