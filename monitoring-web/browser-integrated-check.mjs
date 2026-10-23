// Run through Ego with {taskSpace, spaceId, phase}. Uses only served assets and
// existing smoke records. Telemetry is intercepted before application startup.
import {execFileSync} from 'node:child_process';

const base = 'http://localhost:19080';
const directory = '/var/folders/2q/1rqmfh096px8z_t_bpn660dr0000gn/T/opencode';
const assert = (condition, message) => { if (!condition) throw new Error(message); };

export default async function check({taskSpace, spaceId, phase = 'auth', expectedJS, captureScreenshots = true}) {
  const task = await taskSpace(spaceId), page = task.page('p1');
  const capture = options => captureScreenshots ? page.screenshot(options) : {pending: true, path: options.path, reason: 'Screenshot infrastructure unavailable; visual acceptance pending.'};
  const token = variant => execFileSync('docker', ['exec', 'epinews-smoke-backend-1', 'python', '/checks/monitoring_fixture.py', 'token', variant], {encoding: 'utf8'}).trim();
  const owner = token('owner');
  await page.cdp('Network.enable');
  await page.cdp('Network.setCacheDisabled', {cacheDisabled: true});
  await page.cdp('Network.setExtraHTTPHeaders', {headers: {'Cf-Access-Jwt-Assertion': owner}});
  const setup = await page.cdp('Page.addScriptToEvaluateOnNewDocument', {source: `
    const original = window.fetch.bind(window);
    window.monitoringProbe = {mode: '', reads: 0, reports: [], responses: {}, pending: [], original};
    window.fetch = async (url, options) => {
      const probe = window.monitoringProbe;
      if (String(url).includes('/monitoring/api/telemetry')) {
        probe.reports.push(JSON.parse(options.body));
        return new Response('', {status: 503});
      }
      if (String(url).includes('/monitoring/api/')) {
        probe.reads++;
        if (probe.mode === 'failure') return Response.json({}, {status: 503});
        const request = new URL(String(url), location.origin);
        if (probe.mode === 'canonical-pages') request.searchParams.delete('cursor');
        const response = await original(request.pathname + request.search, options);
        if (!response.ok) return response;
        const body = await response.clone().json();
        probe.responses[String(url)] = body;
        if (probe.mode === 'loading') await new Promise(resolve => probe.pending.push(resolve));
        if (probe.mode === 'empty' || probe.mode === 'unavailable') {
          function empty(value, key) {
            if (key === 'publication' || key === 'next_cursor') return null;
            if (Array.isArray(value)) return key === 'counts' ? value.map(c => ({...c, value: probe.mode === 'empty' ? 0 : null})) : [];
            if (value && typeof value === 'object') {
              const result = Object.fromEntries(Object.entries(value).map(([k, v]) => [k, empty(v, k)]));
              if (probe.mode === 'unavailable' && Array.isArray(value.items)) result.available = false;
              return result;
            }
            return value;
          }
          return Response.json({...body, data: empty(body.data)});
        }
        if (probe.mode === 'partial') {
          body.meta.partial = true;
          body.meta.errors.push({component: 'dashboard', code: 'synthetic_partial', summary: 'SYNTHETIC browser-local partial read; application data is unchanged.'});
          body.meta.coverage.missing_components.push('synthetic_read');
          return Response.json(body);
        }
        if (probe.mode === 'render') { body.data.items = null; return Response.json(body); }
        if (probe.mode === 'source-states') {
          const now = Date.now(), stamp = offset => new Date(now + offset).toISOString();
          const source = body.data.items[0];
          body.data.items = ['paused', 'not_due', 'broken', 'unknown'].map((state, index) => ({...source,
            id: 'synthetic-source-' + index, title: 'SYNTHETIC ' + state, enabled: state !== 'paused', paused: state === 'paused',
            recent_counts: {...source.recent_counts, available: false, discovered: null, captured: null},
            current_incidents: {items: [], available: false, coverage: 'SYNTHETIC watch-state fixture does not supply incident correlation.'},
            discovery_failed: state === 'broken', last_success_at: state === 'unknown' ? null : stamp(-3600000),
            last_attempt_at: stamp(-30000), next_due_at: state === 'not_due' ? stamp(3600000) : null,
            watch_verification: {status: state === 'unknown' ? 'unknown' : 'verified', verified_at: state === 'unknown' ? null : stamp(0),
              freshness: state === 'unknown' ? 'unknown' : 'fresh', cadence_basis: 'synthetic', watch_cadence_seconds: 7200}}));
          body.data.next_cursor = null;
        }
        if (probe.mode === 'service-states') {
          const source = body.data.items[0], stamp = offset => new Date(Date.now() + offset).toISOString();
          body.data.items = [['idle', 'healthy'], ['stalled', 'attention'], ['not_due', 'disabled'], ['unknown', 'unknown'], ['dead', 'unavailable']].map(([execution_state, status], i) => ({...source,
            health_id: 'synthetic-service-' + i, component: 'SYNTHETIC ' + execution_state, task: 'synthetic_check', status, recorded_status: status, execution_state,
            heartbeat_at: execution_state === 'dead' ? null : stamp(0), last_pass_at: stamp(-30000), last_success_at: stamp(-60000), last_progress_at: stamp(-3600000),
            next_due_at: execution_state === 'not_due' ? stamp(3600000) : null, eligible_count: ['stalled', 'dead'].includes(execution_state) ? 2 : 0}));
          body.data.next_cursor = null;
        }
        if (probe.mode === 'event-states') {
          const source = body.data.items[0];
          body.data.items = ['expected', 'failure', 'attention', 'uncertain', 'success'].map((outcome, i) => ({...source,
            event_id: 'synthetic-event-' + i, summary: 'SYNTHETIC ' + outcome, code: 'synthetic_' + outcome, outcome,
            references: {}, retry: {state: outcome === 'uncertain' ? 'held' : 'none', attempt: 1, next_at: null}}));
          body.data.next_cursor = null;
        }
        if (probe.mode === 'alert-states') {
          const source = body.data.items[0];
          body.data = {items: ['queued', 'sent', 'failed', 'uncertain'].map(state => ({...source,
            alert_id: 'synthetic-alert-' + state, incident_id: 'synthetic-incident', transition: 'open', state,
            code: 'synthetic_' + state, attempt_id: state === 'queued' ? null : 'synthetic-attempt-' + state,
            latency_seconds: state === 'queued' ? null : source.latency_seconds,
            attempted_at: state === 'queued' ? null : source.attempted_at, message_id: state === 'sent' ? 'synthetic-message' : null,
            events_href: '/monitoring/api/events?alert_id=synthetic-alert-' + state})), next_cursor: null};
        }
        if (probe.mode === 'legacy-evidence') body.data = {items: [{id: 'synthetic-legacy', job_id: '2', model: 'synthetic-historical-model', rubric_version: 'draftability-v1', status: 'complete', eligible: false, reason_code: 'synthetic_legacy_hold'}], next_cursor: null, href: '/monitoring/api/legacy-assessments?job_id=2'};
        if (probe.mode === 'canonical-pages') {
          const offset = new URL(String(url), location.origin).searchParams.get('cursor') === 'synthetic-page-2' ? 50 : 0;
          const template = body.data.items[0];
          body.data = {items: Array.from({length: 50}, (_, i) => ({...template, id: String(offset + i + 1), job_id: '1', event: 'synthetic_canonical_' + (offset + i + 1)})),
            next_cursor: offset ? null : 'synthetic-page-2', href: '/monitoring/api/canonical-events?job_id=1&limit=50'};
        }
        if (['source-states', 'service-states', 'event-states', 'alert-states', 'legacy-evidence', 'canonical-pages'].includes(probe.mode)) {
          probe.synthetic = body;
          return Response.json(body);
        }
        return response;
      }
      return original(url, options);
    };
  `});
  const results = [];
  function assertScope(actualHref, apiHref, label) {
    assert(typeof actualHref === 'string', 'Missing UI link: ' + label);
    const actual = new URL(actualHref, base), expected = new URL(apiHref, base);
    const resource = expected.pathname.split('/').at(-1);
    assert(['events', 'jobs', 'incidents'].includes(resource), 'Unexpected API link resource');
    expected.pathname = '/monitoring/' + (resource === 'events' ? 'incidents' : resource);
    if (resource === 'events') expected.searchParams.set('view', 'events');
    actual.searchParams.sort(); expected.searchParams.sort();
    assert(actual.pathname === expected.pathname && actual.search === expected.search, 'API scope was dropped: ' + label);
  }
  async function visit(path) {
    await page.cdp('Network.setExtraHTTPHeaders', {headers: {'Cf-Access-Jwt-Assertion': owner}});
    const target = base + '/monitoring' + path;
    if (await page.url() === target) await page.reload();
    else await page.goto(target);
    await page.waitForSelector('.coverage', {timeout: 20000});
    assert(await page.evaluate(() => !/Monitoring request failed|could not render/.test(document.body.textContent)), 'Failed view: ' + path);
  }
  try {
    await visit('/');
    const assets = await page.evaluate(() => ({js: [...document.scripts].find(s => s.src.includes('/monitoring/assets/'))?.src,
      css: document.querySelector('link[rel=stylesheet]')?.href}));
    const js = new URL(assets.js).pathname, css = new URL(assets.css).pathname;
    assert(js.startsWith('/monitoring/assets/') && css.startsWith('/monitoring/assets/'), 'Missing served monitoring assets');
    if (expectedJS) assert(js === expectedJS, 'Served UI is not the requested build: ' + js);
    const inventory = await page.evaluate(async () => {
      const get = async name => { const r = await fetch('/monitoring/api/' + name); if (!r.ok) throw new Error(name + ' unavailable'); return (await r.json()).data; };
      const sources = await get('sources'), jobs = await get('jobs'), incidents = await get('incidents'), weekly = await get('weekly');
      return {source: sources.items.find(s => s.paused)?.id, automatic: jobs.items.find(j => j.route === 'source-editorial-v1')?.id,
        fast: jobs.items.find(j => j.fast_track)?.id, incident: incidents.items[0]?.incident_id,
        counts: {sources: sources.items.length, jobs: jobs.items.length, incidentsFirstPage: incidents.items.length, weekly: weekly.items.length}};
    });
    assert(inventory.source && inventory.automatic && inventory.fast && inventory.incident, 'Populated prerequisites missing');
    if (phase === 'auth') {
      const paths = ['/monitoring', '/monitoring/', '/monitoring/incidents', '/monitoring/sources', '/monitoring/jobs', '/monitoring/services',
        '/monitoring/sources/' + inventory.source, '/monitoring/jobs/' + inventory.fast, '/monitoring/incidents/' + encodeURIComponent(inventory.incident),
        js, css, '/monitoring/LICENSES.md', '/monitoring/api/overview', '/monitoring/api/jobs', '/monitoring/api/services'];
      for (const [variant, expected] of [['anonymous', 401], ['expired', 401], ['other-owner', 403], ['owner', 200]]) {
        await page.cdp('Network.setExtraHTTPHeaders', {headers: variant === 'anonymous' ? {} : {'Cf-Access-Jwt-Assertion': variant === 'owner' ? owner : token(variant)}});
        for (const path of paths) {
          // Browser manual redirects are opaque (status 0). Inspect this one
          // redirect with Node fetch; all denial/asset/API checks use the Page.
          const redirect = variant === 'owner' && path === '/monitoring' ? await fetch(base + path, {redirect: 'manual', headers: {'Cf-Access-Jwt-Assertion': owner}}) : null;
          const r = redirect ? {status: redirect.status, headers: Object.fromEntries(redirect.headers)} : await page.fetch(path, {redirect: 'manual'});
          assert(r.status === (variant === 'owner' && path === '/monitoring' ? 308 : expected), variant + ' ' + path + ' => ' + r.status);
          if (redirect) assert(new URL(r.headers.location, base).pathname === '/monitoring/', 'Wrong owner redirect');
          const cache = r.headers['cache-control'] ?? '', cdn = r.headers['cdn-cache-control'] ?? '';
          assert(cache.includes('private') && cache.includes('no-store') && cdn.includes('no-store'), 'Missing private cache headers: ' + path);
          results.push({variant, path, status: r.status, cache, cdn});
        }
      }
      const unknown = await page.fetch('/monitoring/api/not-a-resource');
      assert(unknown.status === 404 && unknown.headers['content-type']?.includes('application/json'), 'Unknown API fell through to SPA');
      const assetAudit = await page.evaluate(async ({js, css}) => {
        const assets = await Promise.all([js, css, '/monitoring/'].map(async path => {
          const r = await fetch(path), body = await r.text();
          return {path, status: r.status, appTokenName: body.includes('APP_TOKEN'), smokeAppToken: body.includes('smoke-token'), bearer: /Bearer\s+[A-Za-z0-9]/.test(body)};
        }));
        const storage = JSON.stringify({local: {...localStorage}, session: {...sessionStorage}, cookies: document.cookie});
        return {assets, storageKeyCounts: {local: localStorage.length, session: sessionStorage.length}, credentialInStorage: /APP_TOKEN|smoke-token|Cf-Access-Jwt-Assertion|eyJ/.test(storage)};
      }, {js, css});
      assert(assetAudit.assets.every(a => a.status === 200 && !a.appTokenName && !a.smokeAppToken && !a.bearer) && !assetAudit.credentialInStorage, 'Credential evidence found');
      results.push({unknownAPI: {status: unknown.status, type: unknown.headers['content-type']}, assetAudit});
    } else if (phase === 'screens') {
      for (const width of [1440, 390]) {
        await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: width === 390});
        for (const [name, path] of [['overview', '/'], ['incidents', '/incidents?limit=2'], ['sources', '/sources'], ['jobs', '/jobs'], ['services', '/services'],
          ['source-detail', '/sources/' + inventory.source], ['automatic', '/jobs/' + inventory.automatic], ['fast-track', '/jobs/' + inventory.fast],
          ['incident-detail', '/incidents/' + encodeURIComponent(inventory.incident)], ['weekly', '/services?view=weekly']]) {
          await visit(path);
          await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: width === 390});
          const state = await page.evaluate(() => ({viewport: innerWidth, heading: document.querySelector('h1')?.textContent,
            scripts: [...document.scripts].filter(s => s.src).map(s => new URL(s.src).pathname), styles: [...document.querySelectorAll('link[rel=stylesheet]')].map(s => new URL(s.href).pathname),
            overflow: document.documentElement.scrollWidth > innerWidth, partial: document.querySelector('.coverage')?.textContent.includes('host-wide loss detection unavailable'),
            nullSourceLinks: [...document.querySelectorAll('a')].some(a => a.href.includes('/sources/null')),
            tables: [...document.querySelectorAll('.table-scroll')].map(n => ({label: n.getAttribute('aria-label'), focusable: n.tabIndex === 0, rows: n.querySelectorAll('tbody tr').length})),
            dateOnly: [...document.querySelectorAll('time[datetime]')].filter(n => /^\d{4}-\d{2}-\d{2}$/.test(n.dateTime)).every(n => n.textContent.includes('date only')),
            verification: document.querySelector('.verification')?.innerText,
          }));
          assert(state.viewport === width && !state.overflow && !state.nullSourceLinks && state.dateOnly && state.partial, 'Layout/evidence failure: ' + name);
          assert(state.scripts.includes(js) && state.styles.includes(css), 'Not final integrated assets');
          assert(state.tables.every(t => t.label && t.focusable), 'Inaccessible table: ' + name);
          if (state.tables.length) await page.focus('.table-scroll >> nth=0');
          if (name === 'weekly') await page.click('.evidence > summary >> nth=1');
          const screenshot = await capture({path: directory + `/monitoring-integrated-${name}-${width}.png`});
          results.push({name, width, ...state, screenshot});
          console.log({name, width, state, screenshot});
        }
      }
    } else if (phase === 'interactions') {
      for (const [variant, expected] of [['anonymous', 401], ['expired', 401], ['other-owner', 403]]) {
        await page.cdp('Network.setExtraHTTPHeaders', {headers: variant === 'anonymous' ? {} : {'Cf-Access-Jwt-Assertion': token(variant)}});
        await page.goto(base + '/monitoring/jobs/' + inventory.fast);
        const denied = await page.evaluate(() => ({heading: document.querySelector('h1')?.textContent, scripts: document.scripts.length, apiReads: window.monitoringProbe.reads}));
        assert(denied.heading.includes(String(expected)) && !denied.scripts && !denied.apiReads, 'Denied page loaded application: ' + variant);
        const screenshot = await capture({path: directory + `/monitoring-integrated-denied-${variant}.png`});
        results.push({variant, expected, ...denied, screenshot});
      }
      await visit('/incidents?lifecycle=active&limit=2');
      await page.click('loc=role:button[name="Next page"]');
      await page.waitForFunction(() => new URLSearchParams(location.search).has('cursor') && !!document.querySelector('.coverage'));
      const next = await page.evaluate(() => location.search);
      assert(next.includes('lifecycle=active') && next.includes('limit=2'), 'Pagination lost filters');
      await page.click('loc=role:button[name="First page / refresh"]');
      await page.waitForFunction(() => !new URLSearchParams(location.search).has('cursor'));
      await page.evaluate(() => history.back());
      await page.waitForFunction(search => location.search === search, next);
      await page.evaluate(() => history.forward());
      await page.waitForFunction(() => !new URLSearchParams(location.search).has('cursor'));
      results.push({paginationPreserved: true, backForwardRestoredCursor: true});
      await visit('/jobs/' + inventory.fast);
      await page.cdp('Emulation.setDeviceMetricsOverride', {width: 390, height: 844, deviceScaleFactor: 1, mobile: false});
      await page.focus('.table-scroll >> nth=0');
      await page.keyboard.press('ArrowRight');
      let keyboardScrolled = false;
      try {
        await page.waitForFunction(() => document.querySelector('.table-scroll').scrollLeft > 0, undefined, {timeout: 3000});
        keyboardScrolled = true;
      } catch (error) { if (!String(error).includes('timed out')) throw error; }
      results.push({narrowDesktopKeyboardScrolled: keyboardScrolled});
      await page.evaluate(() => document.querySelector('.verification').scrollIntoView({block: 'start'}));
      results.push({screenshot: await capture({path: directory + '/monitoring-integrated-verification-390.png'})});
    } else if (phase === 'filters') {
      const sample = await page.evaluate(() => window.monitoringProbe.responses['/monitoring/api/incidents'].data.items[0]);
      for (const [key, value] of [['component', sample.component], ['severity', sample.severity], ['code', sample.code], ['retry_state', sample.retry_state],
        ['lifecycle', 'recovered'], ['incident_id', sample.incident_id], ['source_id', inventory.source], ['job_id', '8'],
        ['from', '2026-10-23T01:40:00+03:00'], ['to', '2026-10-23T01:50:00+03:00']]) {
        await visit('/incidents');
        if (['severity', 'retry_state', 'lifecycle'].includes(key)) await page.selectOption('select[name=' + key + ']', value);
        else await page.fill('input[name=' + key + ']', value);
        await page.click('loc=role:button[name="Apply filters"]');
        await page.waitForFunction(({key, value}) => new URLSearchParams(location.search).get(key) === value && !!window.monitoringProbe.responses['/monitoring/api/incidents?' + new URLSearchParams({[key]: value})], {key, value});
        await page.waitForFunction(({key, value}) => {
          const expected = window.monitoringProbe.responses['/monitoring/api/incidents?' + new URLSearchParams({[key]: value})].data.items;
          const links = [...document.querySelectorAll('tbody a')].filter(a => a.getAttribute('href').startsWith('/monitoring/incidents/'));
          return links.length === expected.length && links.every((a, i) => a.getAttribute('href') === '/monitoring/incidents/' + encodeURIComponent(expected[i].incident_id));
        }, {key, value});
        const rows = await page.evaluate(() => document.querySelectorAll('tbody a[href^="/monitoring/incidents/"]').length);
        results.push({filter: key, value, apiAndDOMAgree: true, rows});
      }
    } else if (phase === 'scope-filters') {
      const from = '2026-10-22T22:40:00Z', to = '2026-10-22T22:50:00Z';
      for (const [resource, path, key, value, expected] of [['events', '/incidents?view=events', 'outcome', 'failure', 27],
        ['jobs', '/jobs', 'activity', 'generated', 6], ['jobs', '/jobs', 'activity', 'draft_delivery', 3],
        ['jobs', '/jobs', 'activity', 'captured', 0], ['incidents', '/incidents', 'lifecycle', 'recovered', 0]]) {
        await visit(path);
        await page.fill('input[name=from]', from); await page.fill('input[name=to]', to);
        await page.selectOption('select[name=' + key + ']', value);
        await page.click('loc=role:button[name="Apply filters"]');
        const params = new URLSearchParams({from, to, [key]: value}); params.sort();
        const endpoint = '/monitoring/api/' + resource + '?' + params;
        await page.waitForFunction(endpoint => !!window.monitoringProbe.responses[endpoint], endpoint);
        await page.waitForFunction(({resource, expected}) => {
          const rows = resource === 'events' ? [...document.querySelectorAll('tbody tr')].filter(r => !r.querySelector('.empty')) : [...document.querySelectorAll('tbody a[href^="/monitoring/' + resource + '/"]')];
          return !!document.querySelector('.coverage') && !document.body.textContent.includes('Loading monitoring evidence') && rows.length === expected;
        }, {resource, expected});
        const actual = await page.evaluate(({endpoint, resource}) => {
          const data = window.monitoringProbe.responses[endpoint].data;
          const rows = resource === 'events' ? [...document.querySelectorAll('tbody tr')].filter(r => !r.querySelector('.empty')) : [...document.querySelectorAll('tbody a[href^="/monitoring/' + resource + '/"]')];
          return {records: data.items.length, rows: rows.length, more: !!data.next_cursor, outcomes: resource === 'events' ? data.items.map(e => e.outcome) : [], url: location.search};
        }, {endpoint, resource});
        assert(actual.records === expected && actual.rows === expected && !actual.more, 'Exact form scope/DOM count disagreement: ' + JSON.stringify(actual));
        if (resource === 'events') assert(actual.outcomes.every(o => o === 'failure'), 'Outcome filter included nonfailures');
        results.push({resource, key, value, expected, ...actual});
      }
    } else if (phase === 'semantics') {
      for (const [mode, path] of [['source-states', '/sources'], ['service-states', '/services'], ['event-states', '/incidents?view=events'], ['alert-states', '/incidents?view=alerts'],
        ['legacy-evidence', '/jobs?view=legacy-assessments&job_id=2'], ['canonical-pages', '/jobs?view=canonical-events&job_id=1']]) {
        await visit(path);
        await page.cdp('Emulation.setDeviceMetricsOverride', {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
        await page.evaluate(mode => {
          window.monitoringProbe.mode = mode;
          const url = new URL(location.href); url.searchParams.set('limit', '50');
          history.pushState(null, '', url); dispatchEvent(new PopStateEvent('popstate'));
        }, mode);
        await page.waitForFunction(() => !!window.monitoringProbe.synthetic && /SYNTHETIC|synthetic/.test(document.querySelector('main').textContent));
        let result;
        if (mode === 'source-states') {
          result = await page.evaluate(() => [...document.querySelectorAll('tbody tr')].map(r => ({text: r.textContent, bad: r.querySelectorAll('.status.bad').length, times: [...r.querySelectorAll('time')].map(t => t.dateTime)})));
          assert(result.length === 4 && !result[0].bad && !result[1].bad && result[2].bad === 1 && !result[3].bad, 'Synthetic source semantics wrong');
          assert(result.slice(0, 3).every(r => /60 minutes since recorded success/.test(r.text)), 'Source duration wrong');
        } else if (mode === 'service-states') {
          result = await page.evaluate(() => [...document.querySelectorAll('tbody tr')].map((r, index) => ({text: r.textContent, green: r.querySelectorAll('.status.good').length, bad: r.querySelectorAll('.status.bad').length,
            times: [...r.querySelectorAll('time')].map(t => t.dateTime), recorded: window.monitoringProbe.synthetic.data.items[index]})));
          assert(result[0].green === 1 && result.slice(1).every(r => !r.green) && result[2].bad === 0, 'Synthetic stalled/not-due/unknown service claimed healthy/failure');
          assert(result[4].bad === 1 && result[4].text.includes('dead'), 'Dead service did not show unavailable');
          assert(result.every(r => ['heartbeat_at', 'last_pass_at', 'last_success_at', 'last_progress_at', 'next_due_at'].every(key => !r.recorded[key] || r.times.includes(r.recorded[key]))), 'Heartbeat/pass/completion/progress/due timestamps collapsed');
        } else if (mode === 'event-states') {
          result = await page.evaluate(() => [...document.querySelectorAll('tbody tr')].map(r => ({text: r.cells[2].textContent, bad: r.querySelectorAll('.status.bad').length})));
          assert(result[0].bad === 0 && result[1].bad === 1 && result[3].text.includes('uncertain') && result[3].text.includes('held'), 'Expected/failure/uncertain distinctions wrong');
        } else if (mode === 'alert-states') {
          result = await page.evaluate(() => [...document.querySelectorAll('.evidence')].map(n => n.textContent));
          assert(['queued', 'sent', 'failed', 'uncertain'].every((state, i) => result[i].includes(state) && result[i].includes('synthetic-alert-' + state)), 'Alert transition state lost');
          await page.click('.evidence > summary >> nth=3');
        } else if (mode === 'legacy-evidence') {
          await page.click('.evidence > summary');
          result = await page.evaluate(() => document.querySelector('.evidence').textContent);
          assert(result.includes('synthetic-historical-model') && result.includes('draftability-v1') && !result.includes('source-editorial-v1'), 'Legacy evidence relabeled as current');
        } else {
          await page.click('loc=role:button[name="Next page"]');
          await page.waitForFunction(() => document.querySelector('tbody tr')?.textContent.includes('synthetic canonical 51'));
          result = await page.evaluate(() => ({url: location.search, events: [...document.querySelectorAll('tbody tr')].map(r => r.cells[1].textContent)}));
          assert(result.events.length === 50 && result.events.at(-1) === 'synthetic canonical 100' && result.url.includes('job_id=1') && result.url.includes('limit=50'), 'Synthetic canonical continuation lost records/scope');
        }
        if (mode === 'service-states') await page.click('tbody details > summary >> nth=0');
        if (!['legacy-evidence', 'alert-states'].includes(mode)) await page.focus('.table-scroll >> nth=0');
        const screenshot = await capture({path: directory + '/monitoring-synthetic-' + mode + '-390.png'});
        results.push({mode, synthetic: true, result, screenshot}); console.log(results.at(-1));
      }
    } else if (phase === 'episode') {
      const candidate = await page.evaluate(async () => {
        const get = async path => (await (await window.monitoringProbe.original('/monitoring/api/' + path)).json()).data;
        const recovered = await get('incidents?lifecycle=recovered&limit=100');
        for (const incident of recovered.items.filter(i => i.qualified_at)) {
          const detail = await get('incidents/' + encodeURIComponent(incident.incident_id));
          if (detail.alerts.items.length && detail.events.items.some(e => e.outcome === 'failure')) return detail.incident_id;
        }
        return null;
      });
      assert(candidate, 'No real recovered alerted episode with retained failure evidence');
      await visit('/incidents/' + encodeURIComponent(candidate));
      const detail = await page.evaluate(id => {
        const incident = window.monitoringProbe.responses['/monitoring/api/incidents/' + encodeURIComponent(id)].data;
        return {id: incident.incident_id, lifecycle: incident.lifecycle, events: incident.events.items.map(e => ({id: e.event_id, outcome: e.outcome})),
          eventScope: incident.events.href, recovery: incident.recovery_evidence, alerts: incident.alerts.items.map(a => ({id: a.alert_id, state: a.state, href: a.events_href})),
          whatNext: [...document.querySelectorAll('section')].find(s => s.textContent.includes('What happens next?'))?.textContent};
      }, candidate);
      assert(detail.lifecycle === 'recovered' && detail.whatNext.includes('Recovery was recorded') && detail.events.some(e => e.outcome === 'failure') && detail.eventScope.includes('incident_id=' + candidate), 'Recovered episode lost failure/membership/next-action evidence');
      // Focus settles offscreen controls before Ego's pointer hit test.
      await page.focus('.technical > summary >> nth=0');
      await page.click('.technical > summary >> nth=0');
      await page.focus('.evidence > summary >> nth=0');
      await page.click('.evidence > summary >> nth=0');
      const href = await page.evaluate(() => [...document.querySelectorAll('.evidence a')].find(a => a.textContent === 'Alert transport occurrences')?.getAttribute('href'));
      assert(href?.includes('alert_id='), 'Alert transport scope missing');
      await page.focus('loc=href:' + href);
      await page.click('loc=href:' + href);
      await page.waitForFunction(() => new URLSearchParams(location.search).has('alert_id') && !!document.querySelector('.coverage'));
      const transport = await page.evaluate(async () => {
        const alert = new URLSearchParams(location.search).get('alert_id');
        const data = await (await window.monitoringProbe.original('/monitoring/api/events?' + new URLSearchParams({alert_id: alert, limit: '100'}))).json();
        return {alert, operations: data.data.items.map(e => ({component: e.component, operation: e.operation, operationId: e.operation_id, outcome: e.outcome})), more: !!data.data.next_cursor};
      });
      assert(transport.operations.length && transport.operations.every(e => e.component === 'alert_transport' && e.operation === 'send' && e.operationId === transport.alert), 'Alert transport occurrences missing or contain another identity: ' + JSON.stringify(transport));
      results.push({actualRecoveredEpisode: detail, actualAlertTransport: transport,
        screenshot: await capture({path: directory + '/monitoring-real-recovered-alert-transport.png'})});
    } else if (phase === 'telemetry') {
      await visit('/services');
      await page.evaluate(() => {
        window.monitoringProbe.mode = 'failure';
        history.pushState(null, '', '/monitoring/services?component=backend'); dispatchEvent(new PopStateEvent('popstate'));
      });
      await page.waitForFunction(() => document.body.textContent.includes('Monitoring request failed.'));
      await page.evaluate(() => document.querySelector('.notice.error button').addEventListener('click', () => { window.monitoringProbe.mode = ''; }, {capture: true, once: true}));
      await page.click('loc=role:button[name="Refresh read"]');
      await page.waitForFunction(() => document.body.textContent.includes('Connection recovered.'));
      await page.evaluate(() => {
        window.monitoringProbe.mode = 'render';
        history.pushState(null, '', '/monitoring/services?component=postgres'); dispatchEvent(new PopStateEvent('popstate'));
      });
      await page.waitForFunction(() => document.body.textContent.includes('This view could not render'));
      await page.evaluate(() => { window.monitoringProbe.mode = ''; });
      await page.click('loc=href:/monitoring/sources');
      await page.waitForSelector('.coverage');
      await page.evaluate(() => window.dispatchEvent(new ErrorEvent('error', {message: 'SYNTHETIC browser-local unhandled error'})));
      await page.waitForFunction(() => window.monitoringProbe.reports.some(r => r.kind === 'request') && window.monitoringProbe.reports.some(r => r.kind === 'render') && window.monitoringProbe.reports.some(r => r.kind === 'unhandled'));
      await page.waitForFunction(() => document.body.textContent.includes('Error reporting is unavailable'));
      await page.waitForFunction(() => {
        const ids = window.monitoringProbe.reports.map(r => r.event_id);
        return new Set(ids).size < ids.length;
      }, undefined, {timeout: 40000});
      const reports = await page.evaluate(() => window.monitoringProbe.reports);
      assert(reports.every(r => Object.keys(r).length === 6) && reports.length <= 10 && reports.every(r => !r.route.includes('?')), 'Telemetry envelope/rate/redaction wrong');
      const first = reports[0], retry = reports.find((r, i) => i > 0 && r.event_id === first.event_id);
      assert(JSON.stringify(first) === JSON.stringify(retry), 'Telemetry retry changed identity/body');
      await page.evaluate(() => { for (let i = 0; i < 50; i++) window.dispatchEvent(new ErrorEvent('error', {message: 'SYNTHETIC bounded flood'})); });
      await page.waitForFunction(() => window.monitoringProbe.reports.length === 10, undefined, {timeout: 20000});
      const count = await page.evaluate(() => window.monitoringProbe.reports.length);
      assert(count === 10, 'Telemetry rate limit did not bound sends');
      results.push({actualBundle: js, browserLocalOnly: true, kinds: [...new Set(reports.map(r => r.kind))], identityPreservingRetry: true, sendsWithinMinute: count,
        renderNavigationRecovered: true, sinkFailureVisible: true, screenshot: await capture({path: directory + '/monitoring-telemetry-local-failure.png'})});
    } else if (phase === 'projections') {
      await visit('/');
      const projected = await page.evaluate(async () => {
        const get = async href => {
          const r = await window.monitoringProbe.original(href);
          if (!r.ok) throw new Error('Projection read failed: ' + r.status);
          return (await r.json()).data;
        };
        const count = async href => {
          let total = 0, cursor = null;
          for (let i = 0; i < 20; i++) {
            const url = new URL(href, location.origin); url.searchParams.set('limit', '100');
            if (cursor) url.searchParams.set('cursor', cursor);
            const data = await get(url.pathname + url.search); total += data.items.length; cursor = data.next_cursor;
            if (!cursor) return total;
          }
          throw new Error('Projection pagination limit exceeded');
        };
        const overview = await get('/monitoring/api/overview?from=2026-10-22T22%3A40%3A00Z&to=2026-10-22T22%3A50%3A00Z');
        const job = await get('/monitoring/api/jobs/7'), sources = await get('/monitoring/api/sources');
        const counts = [];
        for (const c of overview.counts) counts.push({name: c.name, expected: c.value, records: await count(c.href)});
        const sourceCounts = [];
        for (const s of sources.items) sourceCounts.push({id: s.id, discovered: s.recent_counts.discovered, discoveredRecords: await count(s.recent_counts.discovered_href),
          captured: s.recent_counts.captured, capturedRecords: await count(s.recent_counts.captured_href)});
        return {counts, sourceCounts, draft: overview.attention.jobs.items.find(j => j.id === '7'), verification: job.ghost_verification,
          generation: job.generation_evidence, native: job.branches.native_intake,
          source: sources.items.find(s => s.recent_counts.captured > 0 && s.current_incidents.items.length)?.id};
      });
      assert(projected.counts.every(c => c.expected === c.records), 'Count API href does not reproduce count');
      assert(projected.sourceCounts.every(c => c.discovered === c.discoveredRecords && c.captured === c.capturedRecords), 'Source count API href disagreement');
      assert(projected.draft?.story_id === '5' && projected.draft.reason === 'reviewable_managed_draft' && projected.verification.status === 'draft' && projected.verification.freshness === 'fresh', 'Fresh managed draft prerequisite failed: ' + JSON.stringify({draft: projected.draft, verification: projected.verification}));
      assert(projected.generation.coverage && projected.generation.model === null && projected.generation.prompt_version === null && projected.native.available === false && projected.native.coverage, 'Historical generation/native gaps not explicit');
      results.push({actualAPIProjections: projected}); console.log({actualAPIProjections: projected});
      const draftUI = await page.evaluate(() => {
        const row = [...document.querySelector('[aria-label^="Current attention queue"]').querySelectorAll('tbody tr')].find(r => r.querySelector('a')?.getAttribute('href') === '/monitoring/jobs/7');
        return {present: !!row, explanation: row?.textContent.includes('identity-matched Ghost read'), ghostHref: row?.querySelector('a[href^="/ghost/#/editor/post/"]')?.getAttribute('href')};
      });
      assert(draftUI.present && draftUI.explanation && draftUI.ghostHref === projected.draft.ghost_href, 'Served UI omits the fresh draft explanation/Ghost link; coordinator UI rebuild required');
      for (const width of [1440, 390]) {
        await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: width === 390});
        await page.focus('[aria-label^="Current attention queue"]');
        results.push({view: 'reviewable-draft', width, screenshot: await capture({path: directory + '/monitoring-final-draft-' + width + '.png'})});
      }
      await visit('/sources/' + projected.source);
      const sourceUI = await page.evaluate(id => {
        const source = window.monitoringProbe.responses['/monitoring/api/sources/' + id].data;
        const row = document.querySelector('[aria-label^="Source-wide discovery"] tbody tr');
        return {source, text: row.textContent, links: [...row.querySelectorAll('a')].map(a => a.getAttribute('href')),
          incidents: [...document.querySelectorAll('section')].find(s => s.querySelector('h2')?.textContent === 'Current source and article incidents')?.textContent};
      }, projected.source);
      assert(sourceUI.text.includes('Discovered: ' + sourceUI.source.recent_counts.discovered) && sourceUI.text.includes('Captured: ' + sourceUI.source.recent_counts.captured), 'Source count projection not rendered');
      assert(sourceUI.incidents && sourceUI.source.current_incidents.items.every(i => sourceUI.incidents.includes(String(i.duration_seconds)) && sourceUI.incidents.includes('Impact: ' + i.impact_scope)), 'Source incident scope/duration not rendered');
      const captureLink = sourceUI.links.find(h => h?.includes('activity=article_capture'));
      assertScope(captureLink, sourceUI.source.recent_counts.captured_href, 'source capture count');
      for (const width of [1440, 390]) {
        await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: width === 390});
        await page.focus('.table-scroll >> nth=0');
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Source projection document overflow');
        results.push({view: 'source-projections', width, screenshot: await capture({path: directory + '/monitoring-final-source-' + width + '.png'})});
      }
      await visit('/jobs/7');
      assert(await page.evaluate(({generation, native}) => document.body.textContent.includes(generation.coverage) && document.body.textContent.includes(native.coverage), projected), 'Generation/native historical coverage not rendered');
      results.push({generationAndNativeCoverageRendered: true});
    } else if (phase === 'history') {
      const from = '2026-10-23T01:40:00+03:00', to = '2026-10-23T01:50:00+03:00';
      await visit('/');
      await page.fill('input[name=from]', from); await page.fill('input[name=to]', to);
      await page.click('loc=role:button[name="Apply filters"]');
      await page.waitForFunction(({from, to}) => new URLSearchParams(location.search).get('from') === from && new URLSearchParams(location.search).get('to') === to && Object.keys(window.monitoringProbe.responses).some(k => k.includes('overview?') && k.includes('from=')), {from, to});
      const comparison = await page.evaluate(async ({from, to}) => {
        const params = new URLSearchParams({from, to}); params.sort();
        const path = '/monitoring/api/overview?' + params;
        const captured = window.monitoringProbe.responses[path];
        const actual = await (await window.monitoringProbe.original(path)).json();
        const rows = [...document.querySelector('[aria-label^="API counts"]').querySelectorAll('tbody tr')].map(row => ({name: row.cells[0].textContent, value: row.cells[1].textContent, basis: row.cells[2].textContent,
          times: [...row.cells[3].querySelectorAll('time')].map(t => t.dateTime), href: row.cells[4].querySelector('a')?.getAttribute('href')}));
        const events = [];
        let cursor = null;
        for (let page = 0; page < 20; page++) {
          const query = new URLSearchParams({from, to, limit: '100'}); if (cursor) query.set('cursor', cursor);
          const response = await window.monitoringProbe.original('/monitoring/api/events?' + query);
          if (!response.ok) throw new Error('Event history unavailable');
          const body = await response.json(); events.push(...body.data.items); cursor = body.data.next_cursor;
          if (!cursor) break;
        }
        const edge = events.find(e => e.outcome === 'failure');
        const boundary = {};
        if (edge) {
          for (const [name, lower, upper] of [['inclusive', edge.occurred_at, new Date(Date.parse(edge.occurred_at) + 1).toISOString()],
            ['exclusive', new Date(Date.parse(edge.occurred_at) - 1).toISOString(), edge.occurred_at]]) {
            const response = await window.monitoringProbe.original('/monitoring/api/events?' + new URLSearchParams({from: lower, to: upper, limit: '100'}));
            const body = await response.json();
            boundary[name] = {hasEdge: body.data.items.some(e => e.event_id === edge.event_id), more: !!body.data.next_cursor};
          }
          boundary.eventId = edge.event_id; boundary.timestamp = edge.occurred_at;
        }
        return {url: location.search, range: actual.meta.range, capturedCounts: captured.data.counts, actualCounts: actual.data.counts, rows,
          events: events.length, failureEvents: events.filter(e => e.outcome === 'failure').length, eventsWithinRange: events.every(e => Date.parse(e.occurred_at) >= Date.parse(from) && Date.parse(e.occurred_at) < Date.parse(to)), allEventPagesRead: !cursor,
          boundary, currentJobs: actual.data.live_jobs.items.map(j => j.id), attention: actual.data.attention.jobs.items};
      }, {from, to});
      assert(Date.parse(comparison.range.from) === Date.parse(from) && Date.parse(comparison.range.to) === Date.parse(to), 'History timezone normalization wrong');
      assert(comparison.eventsWithinRange && comparison.allEventPagesRead, 'Event interval/pagination incomplete');
      assert(comparison.failureEvents === comparison.actualCounts.find(c => c.name === 'failure_occurrences').value, 'Failure occurrence count disagrees with actual retained events');
      assert(comparison.boundary.inclusive?.hasEdge && !comparison.boundary.exclusive?.hasEdge && !comparison.boundary.inclusive.more && !comparison.boundary.exclusive.more, 'Actual inclusive/exclusive event boundary wrong');
      for (const count of comparison.capturedCounts) {
        const row = comparison.rows.find(r => r.name === count.name.replaceAll('_', ' '));
        assert(row?.value === String(count.value) + ' ' + count.unit + (count.value === 1 ? '' : 's') && row.basis.includes(count.basis), 'Count DOM disagrees with API: ' + count.name);
      }
      results.push({historyComparison: comparison});
      console.log({historyComparison: comparison});
      for (const count of comparison.capturedCounts) assertScope(comparison.rows.find(r => r.name === count.name.replaceAll('_', ' ')).href, count.href, count.name);
      const failureHref = comparison.rows.find(r => r.name === 'failure occurrences').href;
      const linkScope = new URL(failureHref, base);
      const rangePreserved = Date.parse(linkScope.searchParams.get('from')) === Date.parse(from) && Date.parse(linkScope.searchParams.get('to')) === Date.parse(to);
      assert(linkScope.searchParams.get('outcome') === 'failure', 'Failure link lost the supported outcome filter');
      results.push({failureDrilldown: failureHref, rangePreserved, exactOutcomeFilterAvailable: true, allSevenAPIScopesRetained: true});
      assert(rangePreserved, 'Served failure-count link drops the selected interval; rebuild the corrected UI before acceptance');
      const backlogHref = comparison.rows.find(r => r.name === 'backlog').href;
      assert(new URL(backlogHref, base).searchParams.get('live_only') === 'true', 'Served backlog count still opens all jobs');
      const backlogRead = await page.evaluate(async () => (await (await window.monitoringProbe.original('/monitoring/api/jobs?live_only=true')).json()).data);
      assert(!backlogRead.next_cursor && backlogRead.items.length === comparison.actualCounts.find(c => c.name === 'backlog').value, 'Backlog drill-down count disagrees with API');
      results.push({backlogDrilldown: backlogHref, exactBacklogArticles: backlogRead.items.length});
      await page.click('loc=href:' + failureHref);
      await page.waitForFunction(() => location.pathname.endsWith('/incidents') && new URLSearchParams(location.search).get('view') === 'events' && !!document.querySelector('.coverage'));
      results.push({drilldownActualURL: await page.url(), screenshot: await capture({path: directory + '/monitoring-history-drilldown-actual.png'})});
    } else if (phase === 'evidence') {
      await visit('/incidents?lifecycle=recovered&limit=50');
      const first = await page.evaluate(() => window.monitoringProbe.responses['/monitoring/api/incidents?lifecycle=recovered&limit=50'].data);
      assert(first.items.length === 50 && first.next_cursor, 'More-than-50 recovered incidents prerequisite absent');
      await page.click('loc=role:button[name="Next page"]');
      await page.waitForFunction(() => new URLSearchParams(location.search).has('cursor') && Object.keys(window.monitoringProbe.responses).some(k => k.includes('/incidents?cursor=')));
      const second = await page.evaluate(() => {
        const path = Object.keys(window.monitoringProbe.responses).find(k => k.includes('/incidents?cursor='));
        const body = window.monitoringProbe.responses[path];
        return {data: body.data, url: location.search, rows: [...document.querySelectorAll('tbody tr')].map(r => r.querySelector('a')?.getAttribute('href'))};
      });
      const ids = [...first.items, ...second.data.items].map(i => i.incident_id);
      assert(new Set(ids).size === ids.length && second.url.includes('lifecycle=recovered') && second.url.includes('limit=50'), 'Recovered continuation duplicate or filter loss');
      assert(second.rows.every(href => second.data.items.some(i => href === '/monitoring/incidents/' + encodeURIComponent(i.incident_id))), 'Continuation DOM disagrees with API');
      results.push({realRecoveredIncidentPages: [first.items.length, second.data.items.length], unique: ids.length, more: !!second.data.next_cursor});
      for (const id of ['1', '2', '3', '4', '7', '8']) {
        await visit('/jobs/' + id);
        const result = await page.evaluate(id => {
          const job = window.monitoringProbe.responses['/monitoring/api/jobs/' + id].data;
          return {job: id, route: job.route, stages: job.stages, publication: job.publication, ghost: job.ghost_verification,
            historyIDs: job.canonical_timeline.items.map(e => e.id), historyEvents: job.canonical_timeline.items.map(e => e.event),
            historyDOM: [...document.querySelector('[aria-label^="Canonical job events"]').querySelectorAll('tbody tr')].map(r => r.cells[1].textContent),
            branches: Object.fromEntries(Object.entries(job.branches).map(([k, p]) => [k, {count: p.items.length, truncated: p.truncated, href: p.href, next: !!p.next_cursor}])),
            displayedRoute: document.querySelector('.stages')?.parentElement.textContent};
        }, id);
        assert(result.historyEvents.every((event, index) => result.historyDOM[index] === event.replaceAll('_', ' ')), 'Canonical history DOM disagreement: job ' + id);
        assert(result.displayedRoute.includes(result.route), 'Actual route missing: job ' + id);
        if (result.route === 'telegram-source-v1') assert(result.stages.filter(s => ['discovery', 'freshness', 'source_assessment'].includes(s.stage)).every(s => s.state === 'not_applicable'), 'Fast-track fabricated a gate pass');
        results.push(result); console.log(result);
      }
    } else if (phase === 'matrix') {
      for (const width of [1440, 390]) {
        for (const [name, path] of [['overview', '/'], ['incidents', '/incidents'], ['sources', '/sources'], ['jobs', '/jobs'], ['job-detail', '/jobs/1'], ['services', '/services']]) {
          const loading = await page.cdp('Page.addScriptToEvaluateOnNewDocument', {source: 'window.monitoringProbe.mode = "loading";'});
          await page.cdp('Network.setExtraHTTPHeaders', {headers: {'Cf-Access-Jwt-Assertion': owner}});
          const target = base + '/monitoring' + path;
          if (await page.url() === target) await page.reload(); else await page.goto(target);
          await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: width === 390});
          await page.waitForFunction(() => document.body.textContent.includes('Loading monitoring evidence'));
          await page.waitForFunction(() => window.monitoringProbe.pending.length > 0);
          await page.cdp('Page.removeScriptToEvaluateOnNewDocument', {identifier: loading.identifier});
          const states = ['loading'];
          await page.evaluate(() => { const probe = window.monitoringProbe; probe.mode = 'empty'; probe.pending.splice(0).forEach(resolve => resolve()); });
          await page.waitForFunction(() => !!document.querySelector('.coverage') && !document.body.textContent.includes('Loading monitoring evidence') && /No matching records|No records supplied|No publication evidence/.test(document.body.textContent));
          states.push('empty');
          if (width === 390) {
            await page.focus('.table-scroll >> nth=0');
            results.push({name, state: 'synthetic-empty', screenshot: await capture({path: directory + '/monitoring-matrix-empty-' + name + '-390.png'})});
          }
          for (const [mode, limit] of [['partial', '49'], ['unavailable', '47'], ['failure', '48']]) {
            await page.evaluate(({mode, limit, detail}) => {
              window.monitoringProbe.mode = mode;
              const url = new URL(location.href);
              if (detail) url.pathname = '/monitoring/jobs/' + (mode === 'partial' ? '8' : mode === 'unavailable' ? '7' : '1'); else url.searchParams.set('limit', limit);
              history.pushState(null, '', url); dispatchEvent(new PopStateEvent('popstate'));
            }, {mode, limit, detail: name === 'job-detail'});
            if (mode === 'partial') {
              await page.waitForSelector('.coverage');
              await page.click('.coverage > summary');
              await page.waitForFunction(() => document.body.textContent.includes('SYNTHETIC browser-local partial read'));
            } else if (mode === 'unavailable') {
              await page.waitForFunction(() => document.body.textContent.includes('This collection is unavailable, not empty.'));
            } else {
              await page.waitForFunction(() => document.body.textContent.includes('Monitoring request failed.'));
              assert(await page.evaluate(() => document.querySelector('.freshness').textContent.toLowerCase().includes('stale')), 'Synthetic error not stale');
            }
            states.push(mode);
          }
          await page.evaluate(() => {
            const button = [...document.querySelectorAll('button')].find(b => b.textContent === 'Refresh read');
            button.addEventListener('click', () => { window.monitoringProbe.mode = ''; }, {capture: true, once: true});
          });
          await page.click('loc=role:button[name="Refresh read"]');
          await page.waitForFunction(() => document.body.textContent.includes('Connection recovered.') && !document.body.textContent.includes('Monitoring request failed.'));
          states.push('actual-read-recovery');
          assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Matrix document overflow');
          const result = {name, width, states, synthetic: ['loading', 'empty', 'partial', 'unavailable', 'failure'], recovery: 'actual read API'};
          results.push(result); console.log(result);
        }
      }
    } else if (phase === 'keyboard') {
      async function arrow(key) {
        await page.keyboard.press(key);
        await page.waitForFunction(key => key === 'ArrowRight' ? document.querySelector('.table-scroll').scrollLeft > 0 : document.querySelector('.table-scroll').scrollLeft === 0, key);
      }
      for (const [name, path] of [['overview', '/'], ['incidents', '/incidents?limit=2'], ['sources', '/sources'], ['jobs', '/jobs'], ['job-detail', '/jobs/1'], ['services', '/services']]) {
        await visit(path);
        await page.click('.coverage > summary');
        const detailSelector = name === 'services' ? 'tbody details' : name === 'job-detail' ? '.technical' : null;
        if (detailSelector) {
          await page.focus(detailSelector + ' > summary >> nth=0');
          await page.keyboard.press('Enter');
          assert(await page.evaluate(selector => document.querySelector(selector).open, detailSelector), 'Native disclosure activation failed: ' + name);
        }
        await page.cdp('Emulation.setFocusEmulationEnabled', {enabled: false});
        await page.cdp('Emulation.clearDeviceMetricsOverride');
        await page.cdp('Emulation.setDeviceMetricsOverride', {width: 390, height: 844, deviceScaleFactor: 1, mobile: false});
        await page.cdp('Page.bringToFront');
        await page.focus('.table-scroll >> nth=0');
        await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
        await page.cdp('Emulation.setFocusEmulationEnabled', {enabled: false});
        await page.cdp('Page.bringToFront');
        await arrow('ArrowRight');
        console.log({name, keyboardStage: 'right moved'});
        await page.waitForFunction(() => {
          const probe = window.monitoringProbe, left = document.querySelector('.table-scroll').scrollLeft;
          if (probe.left !== left) { probe.left = left; probe.changed = performance.now(); }
          return performance.now() - probe.changed > 200;
        });
        console.log({name, keyboardStage: 'animation settled'});
        const before = await page.evaluate(() => ({reads: window.monitoringProbe.reads, left: document.querySelector('.table-scroll').scrollLeft}));
        await page.waitForFunction(reads => window.monitoringProbe.reads > reads && !document.querySelector('.freshness').textContent.includes('refreshing'), before.reads, {timeout: 25000});
        const after = await page.evaluate(selector => ({left: document.querySelector('.table-scroll').scrollLeft, focused: document.activeElement === document.querySelector('.table-scroll'), expanded: document.querySelector('.coverage').open,
          recordDetailExpanded: selector ? document.querySelector(selector)?.open : null}), detailSelector);
        assert(after.left === before.left && after.focused && after.expanded && (!detailSelector || after.recordDetailExpanded), 'Native keyboard/poll persistence failed: ' + JSON.stringify({before, after}));
        await page.cdp('Emulation.setFocusEmulationEnabled', {enabled: false});
        await page.cdp('Page.bringToFront');
        await arrow('ArrowLeft');
        console.log({name, keyboardStage: 'left returned'});
        const result = {name, width: 390, rightPixels: before.left, keys: ['ArrowRight', 'ArrowLeft'], afterPoll: after, leftReturnedToZero: true, testAssignedScrollOffset: false};
        results.push(result); console.log(result);
      }
    } else if (phase === 'states') {
      await page.cdp('Emulation.setDeviceMetricsOverride', {width: 390, height: 844, deviceScaleFactor: 1, mobile: false});
      for (const [name, path] of [['overview', '/'], ['incidents', '/incidents'], ['sources', '/sources'], ['jobs', '/jobs'], ['services', '/services']]) {
        await visit(path);
        // Narrow-layout keyboard checks use desktop input semantics; Chromium's
        // touch/mobile emulation does not provide native ArrowRight scrolling.
        await page.cdp('Emulation.setDeviceMetricsOverride', {width: 390, height: 844, deviceScaleFactor: 1, mobile: false});
        await page.cdp('Network.setExtraHTTPHeaders', {headers: {'Cf-Access-Jwt-Assertion': owner}});
        await page.click('.coverage > summary');
        await page.focus('.table-scroll >> nth=0');
        await page.cdp('Network.setExtraHTTPHeaders', {headers: {'Cf-Access-Jwt-Assertion': owner}});
        const before = await page.evaluate(() => {
          const table = document.querySelector('.table-scroll');
          table.scrollTo({left: 40, behavior: 'instant'});
          return {reads: window.monitoringProbe.reads, scroll: table.scrollLeft};
        });
        assert(before.scroll > 0, 'Table does not scroll: ' + name);
        console.log({name, stage: 'focused narrow table', scrollSetup: 'programmatic'});
        await page.waitForFunction(reads => window.monitoringProbe.reads > reads && !document.querySelector('.freshness').textContent.includes('refreshing'), before.reads, {timeout: 25000});
        console.log({name, stage: 'polled'});
        const after = await page.evaluate(() => ({coverage: document.querySelector('.coverage').open,
          focused: document.activeElement === document.querySelector('.table-scroll'), scroll: document.querySelector('.table-scroll').scrollLeft}));
        assert(after.coverage && after.focused && after.scroll === before.scroll, 'Polling lost state: ' + name + ' ' + JSON.stringify({before, after}));
        await page.evaluate(() => { window.monitoringProbe.mode = 'failure'; });
        await page.waitForFunction(() => document.body.textContent.includes('Monitoring request failed.'), undefined, {timeout: 25000});
        console.log({name, stage: 'failed read'});
        assert(await page.evaluate(() => document.querySelector('.freshness').textContent.toLowerCase().includes('stale')), 'Failed read not stale: ' + name);
        await page.evaluate(() => { window.monitoringProbe.mode = ''; });
        await page.focus('loc=role:button[name="Refresh read"]');
        await page.keyboard.press('Enter');
        await page.waitForFunction(() => document.body.textContent.includes('Connection recovered.') && !document.body.textContent.includes('Monitoring request failed.') && !document.body.textContent.includes('Session expired or access unavailable.'), undefined, {timeout: 20000});
        const screenshot = await capture({path: directory + `/monitoring-integrated-recovered-${name}-390.png`});
        results.push({name, pollingPreserved: true, horizontalScroll: before.scroll, scrollSetup: 'programmatic', failedReadStale: true, recovered: true, screenshot});
        console.log(results.at(-1));
      }
    }
    console.log(JSON.stringify({spaceId: task.spaceId, phase, js, css, inventory, results}, null, 2));
  } finally {
    await page.cdp('Page.removeScriptToEvaluateOnNewDocument', {identifier: setup.identifier});
    await page.cdp('Network.setExtraHTTPHeaders', {headers: {'Cf-Access-Jwt-Assertion': owner}});
  }
}
