// Optional local evidence: Bun + an already installed Chrome; no dependencies.
// bun docs/physical-weekly/layouts/render.mjs
import { mkdtemp, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const root = import.meta.dir;
const profile = await mkdtemp(join(root, '.chrome-'));
const chrome = Bun.spawn([
  process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
  '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
  'about:blank',
], { stdout: 'ignore', stderr: 'pipe' });
let socket;
try {
  let stderr = '';
  const endpoint = await Promise.race([
    (async () => {
      for await (const chunk of chrome.stderr) {
        stderr += new TextDecoder().decode(chunk);
        const match = stderr.match(/DevTools listening on (ws:\/\/\S+)/);
        if (match) return match[1];
      }
      throw new Error(stderr);
    })(),
    new Promise((_, reject) => setTimeout(() => reject(new Error('Chrome startup timeout')), 15000)),
  ]);
  socket = new WebSocket(endpoint);
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
  let serial = 0;
  const pending = new Map();
  socket.onmessage = event => {
    const message = JSON.parse(event.data);
    const request = pending.get(message.id);
    if (!request) return;
    pending.delete(message.id);
    clearTimeout(request.timer);
    message.error ? request.reject(new Error(JSON.stringify(message.error))) : request.resolve(message.result);
  };
  function call(method, params = {}, sessionId) {
    return new Promise((resolve, reject) => {
      const id = ++serial;
      const timer = setTimeout(() => { pending.delete(id); reject(new Error(`Timeout: ${method}`)); }, 30000);
      pending.set(id, { resolve, reject, timer });
      socket.send(JSON.stringify({ id, method, params, sessionId }));
    });
  }
  const { targetId } = await call('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await call('Target.attachToTarget', { targetId, flatten: true });
  const cdp = (method, params) => call(method, params, sessionId);
  const evaluate = async expression => {
    const result = await cdp('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
    return result.result.value;
  };
  await cdp('Page.enable');
  await cdp('Network.enable');
  await cdp('Network.setBlockedURLs', { urls: ['http://*', 'https://*'] });
  const viewport = (width, height) => cdp('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
  async function load(name) {
    await cdp('Page.navigate', { url: pathToFileURL(join(root, name)).href });
    for (let attempt = 0; attempt < 100; attempt++) {
      if (await evaluate(`location.pathname.endsWith(${JSON.stringify(name)}) && document.readyState === 'complete'`)) break;
      await Bun.sleep(50);
    }
    await evaluate(`(async () => { await document.fonts.ready; await Promise.all([...document.images].map(i => i.decode())); })()`);
  }
  const reports = { browser: await call('Browser.getVersion'), method: 'Native local Chrome, file URLs; HTTP(S) blocked; no Docker', layouts: {} };
  await viewport(1200, 1800);
  await cdp('Emulation.setEmulatedMedia', { media: 'print' });
  for (const slug of ['classic-newspaper', 'editorial-magazine', 'compact-bulletin']) {
    await load(`${slug}.html`);
    const report = await evaluate(`(() => {
      const rect = e => { const r=e.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height,bottom:r.bottom,right:r.right}; };
      const issues=[];
      const sheets=[...document.querySelectorAll('.sheet')];
      for (const sheet of sheets) {
        const s=rect(sheet), margin=14*96/25.4;
        for (const el of sheet.querySelectorAll('img, p, h1, h2, h3, small, th, td')) {
          const r=rect(el), slot=el.closest('[data-slot]');
          if (r.x<s.x+margin-1 || r.right>s.right-margin+1 || r.y<s.y+margin-1 || r.bottom>s.bottom-margin+1)
            issues.push({kind:'safe-margin',slot:slot?.dataset.slot,text:el.textContent.slice(0,65),rect:r});
          if (slot && slot!==el) {
            const b=rect(slot);
            if(r.bottom>b.bottom+1 || r.y<b.y-1 || r.x<b.x-1 || r.right>b.right+1)
              issues.push({kind:'slot-overflow',slot:slot.dataset.slot,text:el.textContent.slice(0,65),overBy:r.bottom-b.bottom});
          }
        }
      }
      return {
        sheets:sheets.map(rect), issues,
        fonts:[...document.fonts].map(f=>({family:f.family,status:f.status})),
        images:[...document.images].map(i=>({loaded:i.complete&&i.naturalWidth>0,width:i.naturalWidth,height:i.naturalHeight,rect:rect(i)})),
        slots:[...document.querySelectorAll('[data-slot]')].map(e=>({slot:e.dataset.slot,...rect(e)})),
        studyCount:document.querySelectorAll('.knowledge .study').length,
        visibleAICaptions:[...document.querySelectorAll('figcaption')].filter(e=>e.textContent.includes('مولّد بالذكاء')).length,
        text:document.querySelector('main').textContent,
      };
    })()`);
    const pdf = await cdp('Page.printToPDF', { printBackground: true, preferCSSPageSize: true, displayHeaderFooter: false, marginTop: 0, marginBottom: 0, marginLeft: 0, marginRight: 0 });
    const bytes = Buffer.from(pdf.data, 'base64');
    await Bun.write(join(root, `${slug}.pdf`), bytes);
    report.pdfPages = (bytes.toString('latin1').match(/\/Type\s*\/Page\b/g) || []).length;
    for (let i = 0; i < report.sheets.length; i++) {
      const output = join(root, `${slug}-${i ? 'back' : 'front'}`);
      if (Bun.which('pdftoppm')) {
        const raster = Bun.spawn(['pdftoppm', '-r', '96', '-f', String(i + 1), '-singlefile', '-png', join(root, `${slug}.pdf`), output]);
        if (await raster.exited) throw new Error(await new Response(raster.stderr).text());
        report.pngMethod = 'PDF rasterization with existing pdftoppm, 96 dpi';
      } else {
        const r = report.sheets[i];
        const screenshot = await cdp('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true, clip: { x:r.x,y:r.y,width:r.width,height:r.height,scale:1 } });
        await Bun.write(`${output}.png`, Buffer.from(screenshot.data, 'base64'));
        report.pngMethod = 'Chrome DOM screenshot';
      }
    }
    reports.layouts[slug] = report;
    console.log(slug, JSON.stringify({ issues:report.issues, pdfPages:report.pdfPages }));
  }
  const texts = Object.values(reports.layouts).map(r => r.text);
  reports.identicalRenderedText = texts.every(t => t === texts[0]);
  for (const r of Object.values(reports.layouts)) delete r.text;
  await Bun.write(join(root, 'rendering.json'), JSON.stringify(reports, null, 2) + '\n');
  await cdp('Emulation.setEmulatedMedia', { media: 'screen' });
  reports.chooser = [];
  for (const width of [1440, 390]) {
    await viewport(width, 1000);
    await load('index.html');
    // file:// frames have separate opaque origins. Inspect via CDP, not parent DOM access.
    const { frameTree } = await cdp('Page.getFrameTree');
    const frames = [];
    for (const child of frameTree.childFrames || []) {
      const { executionContextId } = await cdp('Page.createIsolatedWorld', { frameId: child.frame.id, worldName: 'layout-check' });
      const state = await cdp('Runtime.evaluate', { contextId: executionContextId, awaitPromise: true, returnByValue: true,
        expression: `(async()=>{await document.fonts.ready;await Promise.all([...document.images].map(i=>i.decode()));return {loaded:document.images.length===4 && [...document.images].every(i=>i.naturalWidth>0),side:document.body.className};})()` });
      if (state.exceptionDetails) throw new Error(JSON.stringify(state.exceptionDetails));
      frames.push(state.result.value);
    }
    const report = await evaluate(`({width:innerWidth,scrollWidth:document.documentElement.scrollWidth,height:document.documentElement.scrollHeight,links:[...document.querySelectorAll('a')].map(a=>({href:a.getAttribute('href'),exists:!!a.href})),previews:[...document.querySelectorAll('iframe')].map(f=>({scale:getComputedStyle(f).transform}))})`);
    report.frames = frames;
    // Rasterize every iframe in the viewport; captureBeyondViewport alone can
    // leave offscreen child frames blank even though their assets are decoded.
    await viewport(width, report.height);
    await evaluate('new Promise(resolve => { window.scrollTo(0,0); requestAnimationFrame(() => requestAnimationFrame(resolve)); })');
    const screenshot = await cdp('Page.captureScreenshot', { format:'png',captureBeyondViewport:false });
    await Bun.write(join(root, `chooser-${width}.png`), Buffer.from(screenshot.data,'base64'));
    reports.chooser.push(report);
  }
  await Bun.write(join(root, 'rendering.json'), JSON.stringify(reports, null, 2) + '\n');
  const failed = Object.values(reports.layouts).some(r => r.issues.length || r.pdfPages !== 2 || r.images.some(i=>!i.loaded) || r.fonts.some(f=>f.status!=='loaded')) || !reports.identicalRenderedText || reports.chooser.some(r=>r.scrollWidth>r.width || r.frames.length!==6 || r.frames.some(f=>!f.loaded));
  if (failed) process.exitCode = 1;
  console.log(failed ? 'Fit checks FAILED; see rendering.json' : 'Fit, fonts, images, two-page PDFs and chooser checks passed.');
} finally {
  socket?.close();
  chrome.kill();
  await chrome.exited;
  await rm(profile, { recursive: true, force: true });
}
