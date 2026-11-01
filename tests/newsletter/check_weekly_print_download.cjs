const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const script = fs.readFileSync('deployment/weekly-print-download-v1.js', 'utf8');
const id = 'a'.repeat(24);
const path = `/api/public/weekly/${id}/print`;

async function check(numberingText, response, expectedPosition, available = true) {
    const link = {setAttribute(name, value) { this[name] = value; }};
    const nodes = [];
    const numbering = {textContent: numberingText, after(node) {
        nodes.splice(nodes.indexOf(node), 1);
        nodes.splice(nodes.indexOf(this) + 1, 0, node);
    }};
    const intro = {textContent: 'مقدمة النشرة'};
    const container = {
        hidden: true,
        getAttribute: () => id,
        querySelector: () => link,
        closest: () => ({querySelectorAll: () => [numbering, intro]}),
    };
    nodes.push(numbering, intro, container);
    const context = {
        document: {querySelectorAll: () => [container]},
        fetch: () => Promise.resolve(response),
        AbortSignal,
    };
    for (let i = 0; i < 2; i++) {
        vm.runInNewContext(script, context);
        await new Promise(resolve => setImmediate(resolve));
    }
    assert.equal(container.hidden, !available);
    assert.equal(nodes.indexOf(container), expectedPosition);
    assert.equal(nodes.filter(node => node === container).length, 1);
    if (available) assert.equal(link.href, `${path}.pdf`);
}

const response = data => ({ok: true, headers: {get: () => 'application/json'}, json: () => Promise.resolve(data)});
(async () => {
    // The same enhancement runs on the index and the weekly post templates.
    for (const view of ['index', 'post']) {
        const template = fs.readFileSync(`deployment/weekly-${view}.hbs`, 'utf8');
        assert.match(template, /data-weekly-print-id=/);
        assert.match(template, /weekly-print-download-v1\.js/);
        await check('الأسبوع الوبائي 41 لعام 2026 ترقيم MMWR المعتمد لدى مراكز CDC', response({available: true, download_url: `${path}.pdf`}), 1);
        await check('محتوى محرر دون سطر الترقيم', response({available: true, download_url: `${path}.pdf`}), 2);
        await check('الأسبوع الوبائي 41 ترقيم MMWR', response({available: false}), 2, false);
        await check('الأسبوع الوبائي 41 ترقيم MMWR', response({available: true, download_url: '/other.pdf'}), 2, false);
    }
    console.log('PASS weekly print download placement, fallback, availability and repeat execution');
})().catch(error => { console.error(error); process.exitCode = 1; });
