import { mkdir } from "node:fs/promises";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { ZodError } from "zod";
import { archive, decisionsSchema } from "./audit.ts";
import { report } from "./report.ts";

let stage = "loading the decision export";
try {
  const key = Bun.env.MEKO_API_KEY?.trim();
  const datapack = Bun.env.MEKO_DATAPACK_ID?.trim();
  if (!key || !datapack) throw new Error("Set MEKO_API_KEY and MEKO_DATAPACK_ID.");
  const rows = decisionsSchema.parse(await Bun.file(process.argv[2] ?? "out/decisions.json").json());
  const client = new Client({ name: "seharadar-contextcon", version: "1.0.0" });
  const transport = new StreamableHTTPClientTransport(new URL("https://mcp.mekodata.ai/mcp"), {
    requestInit: { headers: { Authorization: `Bearer ${key}`, "User-Agent": "seharadar-contextcon/1.0" } },
  });
  try {
    stage = "connecting to Meko";
    await client.connect(transport);
    const audits = [];
    for (const [index, row] of rows.entries()) {
      audits.push(await archive(row, async (name, args) => {
        stage = `${name} for article ${index + 1}/${rows.length}`;
        const result = await client.callTool({ name, arguments: { ...args, datapack_id: datapack } });
        if (result.isError) throw new Error(`Meko refused ${name}. Check datapack access and Meko quota.`);
        const text = Array.isArray(result.content) ? result.content.find((item) => item.type === "text") : undefined;
        const structured = result.structuredContent;
        let raw: unknown;
        if (text?.type === "text") {
          raw = text.text;
        } else if (structured && typeof structured === "object" && "result" in structured) {
          raw = structured.result;
        }
        const data: unknown = typeof raw === "string" ? JSON.parse(raw) : structured;
        if (!data || typeof data !== "object" || "error" in data || "detail" in data) {
          throw new Error(`Meko did not complete ${name}.`);
        }
        return data;
      }));
    }
    stage = "writing the HTML report";
    await mkdir("out", { recursive: true });
    await Bun.write("out/index.html", report(audits));
    console.log(`Verified ${audits.length} Meko conversations. Report: out/index.html`);
  } finally {
    await client.close();
  }
} catch (error) {
  const message = error instanceof Error ? error.message : "Unknown error";
  // Do not print SDK/HTTP diagnostics or validation payloads; they can include request data.
  if (error instanceof ZodError) {
    const fields = error.issues.map(({ path, code }) => `${path.join(".") || "root"} (${code})`);
    console.error(`Invalid data while ${stage}: ${fields.join(", ")}`);
  } else {
    console.error(/^(?:Set MEKO|Meko refused |Meko did not complete |Meko audit turn |Meko returned )/.test(message)
      ? message : `Could not finish ${stage}.`);
  }
  process.exitCode = 1;
}
