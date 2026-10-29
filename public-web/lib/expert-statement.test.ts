import { expect, test } from "bun:test"
import { splitExpertStatement } from "./expert-statement"

const statement = '<aside class="epinews-expert-statement" dir="rtl"><p><strong>خبراء رادار صحة:</strong> A &amp; B\n&lt;example&gt;</p></aside>'
const body = '<p id="edited">Edited article</p><figure><img src="/photo.png"></figure>'

test("moves only the leading block without rewriting edited nodes or entities", () => {
  expect(splitExpertStatement(`\n<!--kg-card-begin: html-->${statement}<!--kg-card-end: html-->${body}`))
    .toEqual({ statement, body: `\n<!--kg-card-begin: html--><!--kg-card-end: html-->${body}` })
  expect(splitExpertStatement(statement + body + statement)).toEqual({ statement, body: body + statement })
})

test("Ghost edits inside the marked block are authoritative, without a presentation length cap", () => {
  const edited = '<aside dir="rtl" class="edited epinews-expert-statement"><p><em>' + 'A'.repeat(501) + '</em><br>Changed label</p></aside>'
  expect(splitExpertStatement(edited + body)).toEqual({ statement: edited, body })
})

test("absent, renamed, nested, later and unclosed blocks stay in the body", () => {
  for (const html of [body, statement.replace('epinews-expert-statement', 'editor-note'),
    `<div>${statement}</div>${body}`, body + statement, 'intro' + statement,
    statement.replace('</aside>', '')]) {
    expect(splitExpertStatement(html)).toEqual({ statement: '', body: html })
  }
})
