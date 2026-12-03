import { createHash } from "node:crypto";
import { z } from "zod";

const date = z.iso.datetime({ offset: true });
const link = z.url({ protocol: /^https$/ }).refine((value) => {
  const url = new URL(value);
  return !url.username && !url.password && !url.search && !url.hash;
});
const decision = z.object({
  article: link.refine((value) => new URL(value).origin === "https://seharadar.com"
    && /^\/[a-z0-9-]+\/$/.test(new URL(value).pathname)),
  title: z.string().trim().min(1).max(500),
  source: link,
  captured_at: date,
  assessment: z.object({
    model: z.string().regex(/^jev-\d+\.\d+\.\d+$/),
    policy: z.literal("source-editorial-v1"),
    confidence: z.number().min(0.7).max(1),
    at: date,
  }),
  drafted_at: date,
  delivered_at: date,
  published_at: date,
});
export const decisionsSchema = z.array(decision).min(10).max(30)
  .refine((rows) => new Set(rows.map((row) => row.article)).size === rows.length, "Duplicate articles");

type Decision = z.infer<typeof decision>;
export type CallTool = (name: string, args: Record<string, unknown>) => Promise<unknown>;
type Stage = { actor: string; at: string; input: string; outcome: string; why: string };
export type Audit = { decision: Decision; conversationId: string; stages: Stage[] };
const attribution = z.object({ actor: z.string(), original_at: date });
const record = z.object({
  id: z.string().min(1),
  messages: z.array(z.object({
    input: z.string(),
    output: z.string(),
    reasoning: z.string(),
    metadata: z.unknown(),
  })).nullish().transform((messages) => messages ?? []),
});

async function readTurns(call: CallTool, target: Record<string, unknown>, count: number) {
  const args = { ...target, include_messages: true };
  let saved = record.parse(await call("conversation_get", args));
  // Cloud accepts writes before the turns are visible. Retry only the read.
  for (const delay of [250, 500, 1000, 2000, 4000]) {
    if (saved.messages.length >= count) break;
    await Bun.sleep(delay);
    saved = record.parse(await call("conversation_get", args));
  }
  return saved;
}

export async function archive(row: Decision, call: CallTool): Promise<Audit> {
  const stops: Stage[] = [
    {
      actor: "Source collector", at: row.captured_at, input: row.source,
      outcome: "Source evidence saved.",
      why: "The newsroom retained the source capture before assessing it.",
    },
    {
      actor: "Source assessment agent", at: row.assessment.at, input: row.source,
      outcome: "Eligible for drafting.",
      why: `${row.assessment.model} classified the source as public health (${Math.round(row.assessment.confidence * 100)}% confidence). The recorded ${row.assessment.policy} result allowed drafting.`,
    },
    {
      actor: "Drafting agent", at: row.drafted_at, input: "Eligible source assessment",
      outcome: "Arabic draft saved for editorial review.",
      why: "The saved Arabic draft is linked to this exact qualifying assessment.",
    },
    {
      actor: "Ghost delivery", at: row.delivered_at, input: "Saved Arabic draft",
      outcome: "Delivered to Ghost for review.",
      why: "The newsroom recorded successful delivery under its managed-draft workflow.",
    },
    {
      actor: "Newsroom publication", at: row.published_at, input: row.article,
      outcome: "Published in Ghost.",
      why: "Ghost reports the post as published and the public newsroom serves the article.",
    },
  ];
  const fingerprint = createHash("sha256").update(JSON.stringify({ row, stops })).digest("hex");
  // Meko requires one owner for a conversation. The production actor is attributed per turn.
  const owner = { agent_id: "seharadar-newsroom-audit" };
  const created = z.object({ id: z.string().min(1) }).parse(await call("conversation_create", {
    ...owner,
    session_id: `seharadar-${fingerprint}`,
    title: row.title,
    metadata: JSON.stringify({ article: row.article, mode: "production-record-import" }),
  }));
  const target = { ...owner, conversation_id: created.id };
  for (const [index, stage] of stops.entries()) {
    await call("conversation_add_message", {
      ...target,
      seed: `${fingerprint}-${index}`,
      input: stage.input,
      output: stage.outcome,
      reasoning: stage.why,
      metadata: JSON.stringify({ actor: stage.actor, original_at: stage.at }),
    });
  }
  const saved = await readTurns(call, target, stops.length);
  if (saved.id !== created.id || saved.messages.length !== stops.length) {
    throw new Error("Meko returned an incomplete audit conversation.");
  }
  const turns = new Map(saved.messages.map((message) => {
    const metadata = typeof message.metadata === "string" ? JSON.parse(message.metadata) : message.metadata;
    const original = attribution.parse(metadata);
    return [original.actor, { actor: original.actor, at: original.original_at,
      input: message.input, outcome: message.output, why: message.reasoning }];
  }));
  const stages = stops.map((expected, index) => {
    const turn = turns.get(expected.actor);
    if (!turn || expected.input !== turn.input || expected.outcome !== turn.outcome
      || expected.why !== turn.why || expected.at !== turn.at) {
      throw new Error(`Meko audit turn ${index + 1} did not match the exported record.`);
    }
    return turn;
  });
  return { decision: row, conversationId: saved.id, stages };
}
