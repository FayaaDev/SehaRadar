// Ego-only checks against existing smoke records. No fixture or service lifecycle writes.
import {execFileSync} from 'node:child_process';
import {readFile} from 'node:fs/promises';

export default async function check({taskSpace, spaceId, phase = 'screens'}) {
  const task = await taskSpace(spaceId);
  const page = task.page('p1');
  const token = execFileSync('docker', ['exec', 'epinews-smoke-backend-1', 'python', '/checks/monitoring_fixture.py', 'token'], {encoding: 'utf8'}).trim();
  await page.cdp('Network.enable');
  await page.cdp('Network.setExtraHTTPHeaders', {headers: {'Cf-Access-Jwt-Assertion': token}});
  // Coordinator owns asset rollout. Execute the exact new dist module locally while
  // retaining the existing origin shell/CSS, JWT validation and real read API.
  const html = await readFile(new URL('./dist/index.html', import.meta.url), 'utf8');
  const bundle = html.match(/src="(\/monitoring\/assets\/[^\"]+\.js)"/)[1];
  const source = await readFile(new URL('./dist/' + bundle.replace('/monitoring/', ''), import.meta.url), 'utf8');
  await page.cdp('Network.setBlockedURLs', {urls: ['*monitoring/assets/*.js']});
  const assert = (condition, message) => { if (!condition) throw new Error(message); };
  const results = [];
  async function visit(path) {
    await page.goto('http://localhost:19080/monitoring' + path);
    await page.evaluate(async code => {
      const original = window.fetch.bind(window);
      window.monitoringCheck = {mode: '', reads: 0, reports: []};
      window.fetch = async (url, options) => {
        const state = window.monitoringCheck;
        if (String(url).includes('/monitoring/api/telemetry')) {
          state.reports.push(JSON.parse(options.body));
          return new Response('', {status: 503}); // Never write telemetry in these checks.
        }
        if (String(url).includes('/monitoring/api/')) {
          state.reads++;
          if (state.mode === 'failure') return Response.json({}, {status: 503});
          if (state.mode === 'html') return new Response('<html>Sign in</html>', {headers: {'Content-Type': 'text/html'}});
          if (state.mode === 'render') {
            const response = await original(url, options);
            const body = await response.json();
            body.data.items = null;
            return Response.json(body);
          }
        }
        return original(url, options);
      };
      await import(URL.createObjectURL(new Blob([code], {type: 'text/javascript'})));
    }, source);
    await page.waitForSelector('.coverage');
  }
  if (phase === 'screens') {
    await visit('/');
    const records = await page.evaluate(async () => {
      const get = async name => {
        const response = await fetch('/monitoring/api/' + name);
        if (!response.ok) throw new Error('Read unavailable: ' + name);
        return (await response.json()).data.items;
      };
      const sources = await get('sources'), jobs = await get('jobs'), incidents = await get('incidents');
      return {source: sources.find(s => s.paused)?.id, automatic: jobs.find(j => j.route === 'source-editorial-v1')?.id,
        fast: jobs.find(j => j.fast_track)?.id, incident: incidents[0]?.incident_id};
    });
    assert(Object.values(records).every(Boolean), 'Populated source/automatic/fast-track/incident prerequisites missing');
    for (const width of [1440, 390]) {
      await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: width === 390});
      for (const [name, path] of [['overview', '/'], ['incidents', '/incidents?limit=2'], ['sources', '/sources'], ['jobs', '/jobs'], ['services', '/services'],
        ['source-detail', '/sources/' + records.source], ['automatic', '/jobs/' + records.automatic], ['fast-track', '/jobs/' + records.fast],
        ['incident-detail', '/incidents/' + encodeURIComponent(records.incident)], ['weekly', '/services?view=weekly']]) {
        await visit(path);
        const state = await page.evaluate(() => ({heading: document.querySelector('h1')?.textContent, viewport: innerWidth,
          overflow: document.documentElement.scrollWidth > innerWidth,
          error: /Monitoring request failed|could not render/.test(document.body.textContent),
          nullLinks: [...document.querySelectorAll('a')].some(a => a.href.includes('/sources/null')),
          tables: [...document.querySelectorAll('.table-scroll')].map(n => ({label: n.getAttribute('aria-label'), focusable: n.tabIndex === 0, rows: n.querySelectorAll('tbody tr').length})),
          dateOnly: [...document.querySelectorAll('time[datetime]')].filter(n => /^\d{4}-\d{2}-\d{2}$/.test(n.dateTime)).every(n => n.textContent.includes('date only')),
          verification: document.querySelector('.verification')?.innerText,
        }));
        assert(!state.overflow && !state.error && !state.nullLinks && state.dateOnly, name + ': ' + JSON.stringify(state));
        assert(state.viewport === width, 'Viewport override was lost');
        assert(state.tables.every(t => t.label && t.focusable), name + ': inaccessible table');
        if (state.tables.length) await page.focus('.table-scroll >> nth=0');
        if (name === 'weekly') await page.click('.evidence > summary >> nth=0');
        const screenshot = await page.screenshot({path: `/var/folders/2q/1rqmfh096px8z_t_bpn660dr0000gn/T/opencode/monitoring-readonly-${name}-${width}.png`});
        results.push({width, name, ...state, screenshot});
        console.log({width, name, ...state, screenshot});
      }
    }
  } else if (phase === 'details') {
    for (const width of [1440, 390]) {
      await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: width === 390});
      await visit('/jobs/1');
      for (const [name, selector] of [['route', '.stages'], ['verification', '.verification']]) {
        await page.evaluate(selector => document.querySelector(selector).scrollIntoView({block: 'start'}), selector);
        console.log({width, name, screenshot: await page.screenshot({path: `/var/folders/2q/1rqmfh096px8z_t_bpn660dr0000gn/T/opencode/monitoring-readonly-${name}-${width}.png`})});
      }
      await visit('/services?view=weekly');
      await page.click('.evidence > summary >> nth=1');
      await page.evaluate(() => document.querySelectorAll('.evidence')[1].scrollIntoView({block: 'start'}));
      console.log({width, name: 'weekly-delivered', screenshot: await page.screenshot({path: `/var/folders/2q/1rqmfh096px8z_t_bpn660dr0000gn/T/opencode/monitoring-readonly-weekly-delivered-${width}.png`})});
    }
  } else if (phase === 'states') {
    await page.cdp('Emulation.setDeviceMetricsOverride', {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
    await visit('/services');
    await page.click('.coverage > summary');
    await page.click('tbody details > summary >> nth=0');
    await page.focus('.table-scroll');
    await page.press('.table-scroll', 'ArrowRight');
    await page.waitForFunction(() => document.querySelector('.table-scroll').scrollLeft > 0);
    const before = await page.evaluate(() => ({reads: window.monitoringCheck.reads, scroll: document.querySelector('.table-scroll').scrollLeft}));
    await page.waitForFunction(reads => window.monitoringCheck.reads > reads && !document.body.textContent.includes('refreshing'), before.reads, {timeout: 25000});
    const persisted = await page.evaluate(() => ({coverage: document.querySelector('.coverage').open, detail: document.querySelector('tbody details').open,
      focus: document.activeElement === document.querySelector('.table-scroll'), scroll: document.querySelector('.table-scroll').scrollLeft}));
    assert(persisted.coverage && persisted.detail && persisted.focus && persisted.scroll === before.scroll, 'Polling lost expansion/focus/scroll');
    results.push({pollPersistence: persisted});
    for (const mode of ['failure', 'html']) {
      await page.evaluate(mode => { window.monitoringCheck.mode = mode; }, mode);
      await page.waitForSelector('.notice.error', {timeout: 25000});
      await page.waitForFunction(mode => document.body.textContent.includes(mode === 'html' ? 'Session expired or access unavailable.' : 'Monitoring request failed.'), mode, {timeout: 25000});
      const stale = await page.evaluate(() => ({freshness: document.querySelector('.freshness').innerText, green: document.querySelectorAll('tbody .status.good').length}));
      assert(stale.freshness.includes('Stale') && !stale.green, 'Cached green hid outage');
      await page.evaluate(() => { window.monitoringCheck.mode = ''; });
      await page.click('loc=role:button[name="Refresh read"]');
      await page.waitForFunction(() => !document.body.textContent.includes('Monitoring request failed.') && !document.body.textContent.includes('Session expired or access unavailable.') && document.body.textContent.includes('Connection recovered.'));
      results.push({mode, stale, recovered: true});
    }
    await page.evaluate(() => { window.dispatchEvent(new ErrorEvent('error', {message: 'Synthetic browser-only check'})); });
    await page.waitForFunction(() => window.monitoringCheck.reports.some(r => r.kind === 'unhandled'));
    await page.waitForFunction(() => document.body.textContent.includes('Error reporting is unavailable'));
    const telemetry = await page.evaluate(() => window.monitoringCheck.reports);
    assert(telemetry.length <= 10 && telemetry.every(r => Object.keys(r).length === 6), 'Unbounded/invalid telemetry');
    results.push({browserOnlyTelemetry: telemetry.map(r => ({kind: r.kind, code: r.code, route: r.route})), sinkFailureVisible: true});
    await page.evaluate(() => { window.monitoringCheck.mode = 'render'; });
    await page.waitForFunction(() => document.body.textContent.includes('This view could not render'), undefined, {timeout: 25000});
    await page.waitForFunction(() => window.monitoringCheck.reports.some(r => r.kind === 'render'));
    await page.evaluate(() => { window.monitoringCheck.mode = ''; });
    await page.click('loc=href:/monitoring/sources');
    await page.waitForSelector('.coverage');
    assert(await page.evaluate(() => document.querySelector('h1').textContent === 'Sources' && !document.body.textContent.includes('This view could not render')), 'Render boundary did not recover on navigation');
    results.push({renderFailureVisible: true, renderTelemetryCapturedLocally: true, navigationRecovered: true});
  } else if (phase === 'navigation') {
    await visit('/incidents?lifecycle=active&limit=2');
    await page.click('loc=role:button[name="Next page"]');
    await page.waitForFunction(() => new URLSearchParams(location.search).has('cursor') && !!document.querySelector('.coverage'));
    const next = await page.evaluate(() => location.search);
    assert(next.includes('lifecycle=active') && next.includes('limit=2'), 'Pagination lost scope');
    await page.click('loc=role:button[name="First page / refresh"]');
    await page.waitForFunction(() => !new URLSearchParams(location.search).has('cursor'));
    await page.evaluate(() => history.back());
    await page.waitForFunction(search => location.search === search, next);
    await page.evaluate(() => history.forward());
    await page.waitForFunction(() => !new URLSearchParams(location.search).has('cursor'));
    await page.selectOption('select[name=lifecycle]', 'recovered');
    await page.click('loc=role:button[name="Apply filters"]');
    await page.waitForFunction(() => new URLSearchParams(location.search).get('lifecycle') === 'recovered' && !!document.querySelector('.coverage'));
    const lifecycle = await page.evaluate(() => [...document.querySelectorAll('tbody tr')].map(r => r.cells[2].textContent));
    assert(lifecycle.length && lifecycle.every(text => text.includes('recovered')), 'Filter disagrees with API rows');
    results.push({nextPreservedScope: true, backForwardRestoredCursor: true, recoveredFilterRows: lifecycle.length});
  }
  console.log(JSON.stringify({spaceId: task.spaceId, bundle, phase, results}, null, 2));
}
