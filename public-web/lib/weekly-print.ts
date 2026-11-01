const { parseDocument, DomUtils } = require("htmlparser2") as typeof import("htmlparser2")

// Slice sanitized Ghost HTML rather than serializing it again.
export function placeWeeklyPrintLink(html: string, download: string | null) {
  if (!download) return { html, placed: false }
  const paragraph = parseDocument(html, { withEndIndices: true }).children.find(node =>
    node.type === "tag" && node.name === "p" && /الأسبوع الوبائي/.test(DomUtils.textContent(node)) && /ترقيم\s+MMWR\b/i.test(DomUtils.textContent(node)))
  if (!paragraph || paragraph.endIndex == null) return { html, placed: false }
  const end = paragraph.endIndex + 1
  return { html: `${html.slice(0, end)}<p dir="rtl"><a href="${download}">تحميل النسخة المطبوعة</a></p>${html.slice(end)}`, placed: true }
}
