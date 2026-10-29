// Match sanitize-html's CommonJS loading of this shared parser in Bun.
const { parseDocument } = require("htmlparser2") as typeof import("htmlparser2")

// Input is already sanitized by ghost.ts. Slice rather than reserialize so
// unrelated Ghost-edited nodes retain their exact rendered HTML.
export function splitExpertStatement(html: string) {
  const first = parseDocument(html, { withStartIndices: true, withEndIndices: true }).children
    .find(node => node.type !== "comment" && !(node.type === "text" && !node.data.trim()))
  if (first?.type !== "tag" || first.name !== "aside" ||
      !first.attribs.class?.split(/\s+/).includes("epinews-expert-statement") ||
      first.startIndex == null || first.endIndex == null ||
      !html.slice(first.startIndex, first.endIndex + 1).endsWith("</aside>")) {
    return { statement: "", body: html }
  }
  return {
    statement: html.slice(first.startIndex, first.endIndex + 1),
    body: html.slice(0, first.startIndex) + html.slice(first.endIndex + 1),
  }
}
