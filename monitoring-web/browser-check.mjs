// Run with Ego's injected taskSpace helper; credentials remain in process memory.
import { execFileSync } from 'node:child_process';

export default async function check({taskSpace}) {
  const token = execFileSync('docker', ['exec', 'epinews-smoke-backend-1', 'python', '/checks/monitoring_fixture.py', 'token'], {encoding: 'utf8'}).trim();
  const task = await taskSpace('monitoring-api-adaptation');
  const page = task.page('p1');
  await page.cdp('Network.enable');
  await page.cdp('Network.setExtraHTTPHeaders', {headers: {'Cf-Access-Jwt-Assertion': token}});
  const base = 'http://localhost:19081/monitoring';
  const directory = '/var/folders/2q/1rqmfh096px8z_t_bpn660dr0000gn/T/opencode';
  const results = [];
  function assert(condition, message) { if (!condition) throw new Error(message); }
  async function visit(path) {
    await page.goto(base + path);
    await page.waitForFunction(() => !!document.querySelector('.coverage') && !document.body.textContent.includes('Loading monitoring evidence'), undefined, {timeout: 15000});
    const state = await page.evaluate(() => ({heading: document.querySelector('h1')?.textContent,
      overflow: document.documentElement.scrollWidth > innerWidth,
      error: /Monitoring request failed|could not render/.test(document.body.textContent),
      tables: [...document.querySelectorAll('.table-scroll')].map(node => ({label: node.getAttribute('aria-label'), focusable: node.tabIndex === 0, scrollable: node.scrollWidth > node.clientWidth})),
    }));
    assert(!state.error, 'Request/render error at ' + path);
    assert(!state.overflow, 'Document overflow at ' + path);
    assert(state.tables.every(table => table.label && table.focusable), 'Inaccessible table at ' + path);
    results.push({path, ...state});
  }
  await visit('/');
  const firstIncident = await page.evaluate(async () => (await (await fetch('/monitoring/api/incidents?limit=1')).json()).data.items[0].incident_id);
  for (const width of [1440, 390]) {
    await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: width === 390});
    for (const path of ['/', '/incidents?limit=2', '/sources', '/jobs?live_only=true', '/services', '/jobs?view=canonical-events&job_id=42', '/jobs?view=assessments&job_id=42', '/jobs?view=assessment-attempts&job_id=42', '/jobs?view=legacy-assessments&job_id=42', '/jobs?view=source-submissions&job_id=42', '/services?view=weekly', `/incidents/${firstIncident}`]) {
      await visit(path);
      if (path === '/' || path === `/incidents/${firstIncident}`) {
        console.log({screenshot: await page.screenshot({path: `${directory}/monitoring-${path === '/' ? 'overview' : 'incident'}-${width}.png`, fullPage: true})});
      }
    }
    const exact = await page.evaluate(async id => {
      const data = (await (await fetch('/monitoring/api/incidents/' + id)).json()).data;
      return {incidentId: data.incident_id, eventsHref: data.events.href, eventCount: data.events.items.length,
        links: [...document.querySelectorAll('main a')].map(a => a.getAttribute('href')).filter(h => h?.includes('view=events'))};
    }, firstIncident);
    assert(exact.eventsHref.includes('incident_id=' + firstIncident), 'Incident events not scoped');
    assert(exact.links.some(h => h.includes('incident_id=' + firstIncident)), 'Missing exact incident continuation');
    results.push({width, exactIncident: exact});
    const alertHref = exact.links.find(h => h.includes('alert_id='));
    assert(alertHref, 'Missing alert-attempt link');
    await page.click('.evidence > summary >> nth=0');
    await page.click(`loc=href:${alertHref}`);
    await page.waitForFunction(() => new URLSearchParams(location.search).has('alert_id') && !!document.querySelector('.coverage') && !document.body.textContent.includes('Loading monitoring evidence'));
    const alertState = await page.evaluate(() => ({alertId: new URLSearchParams(location.search).get('alert_id'), error: document.body.textContent.includes('Monitoring request failed'), overflow: document.documentElement.scrollWidth > innerWidth}));
    assert(alertState.alertId.startsWith(firstIncident + ':') && !alertState.error && !alertState.overflow, 'Alert attempt scope failed');
    results.push({width, alertAttemptScope: alertState.alertId});
    await visit('/incidents?lifecycle=active&limit=2');
    await page.click('loc=role:button[name="Next page"]');
    await page.waitForFunction(() => new URLSearchParams(location.search).has('cursor') && !document.body.textContent.includes('Loading monitoring evidence'));
    const params = await page.evaluate(() => Object.fromEntries(new URLSearchParams(location.search)));
    assert(params.lifecycle === 'active' && params.limit === '2' && params.cursor, 'Next cursor lost filters');
    await page.click('loc=role:button[name="First page / refresh"]');
    await page.waitForFunction(() => !new URLSearchParams(location.search).has('cursor'));
    if (width === 390) {
      await page.focus('.table-scroll');
      await page.press('.table-scroll', 'ArrowRight');
      await page.waitForFunction(() => document.querySelector('.table-scroll').scrollLeft > 0);
      results.push({mobileKeyboardHorizontalScroll: true});
    }
    results.push({width, paginationPreserved: {lifecycle: params.lifecycle, limit: params.limit, cursorPresent: !!params.cursor}});
  }
  await page.cdp('Network.setExtraHTTPHeaders', {headers: {}});
  console.log(JSON.stringify({spaceId: task.spaceId, routeChecks: results.filter(row => row.path).length,
    allRoutesWithinViewport: results.filter(row => row.path).every(row => !row.overflow && !row.error),
    evidence: results.filter(row => !row.path)}, null, 2));
}
