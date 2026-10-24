"""One-time authorized production cleanup; host runner, isolated DB process, no fixtures."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def save(path, value):
    path.write_text(json.dumps(value, indent=2, default=str) + "\n")


def database(mode, directory):
    import psycopg
    from psycopg import sql
    from psycopg.rows import dict_row

    out = Path(directory)
    conn = psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)
    if mode == 'observe':
        plan = json.loads((out / 'plan.json').read_text())
        jobs = json.loads((out / 'cohort-before.json').read_text())['jobs']
        remaining = []
        for job in jobs:
            remaining.extend(conn.execute('SELECT id,status FROM newsletter_jobs WHERE source_id=%s AND article_url=%s',
                                           (job['source_id'],job['article_url'])).fetchall())
            assert conn.execute('SELECT 1 FROM newsletter_baseline_articles WHERE source_id=%s AND article_url=%s',
                                (job['source_id'],job['article_url'])).fetchone()
        assert not remaining, 'Candidate URLs re-enqueued'
        current_triggers = conn.execute("SELECT c.relname,t.tgname,t.tgenabled,pg_get_triggerdef(t.oid) AS definition FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' ORDER BY c.relname,t.tgname").fetchall()
        assert current_triggers == plan['triggers'], 'Trigger state changed after service resume'
        result = {'observed_at': dt.datetime.now(dt.timezone.utc).isoformat(),
                  'candidate_urls_reenqueued': len(remaining), 'baselines_present': len(jobs),
                  'all_public_triggers_identical': True,
                  'job_statuses': conn.execute('SELECT status,count(*) FROM newsletter_jobs GROUP BY status ORDER BY status').fetchall(),
                  'blocked_publications': conn.execute("SELECT count(*) FROM newsletter_publications WHERE status='blocked'").fetchone()['count']}
        save(out / ('observe-' + dt.datetime.now(dt.timezone.utc).strftime('%H%M%S') + '.json'), result)
        print(json.dumps(result, default=str))
        return
    tables = [r["tablename"] for r in conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")]
    conn.execute("SET LOCAL lock_timeout='15s'")
    conn.execute(sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(
        sql.SQL(',').join(sql.Identifier('public', t) for t in tables)))

    def rows(query, params=()):
        return conn.execute(query, params).fetchall()

    def fingerprint(table, clause='', params=()):
        return conn.execute(sql.SQL("SELECT count(*) AS count, md5(coalesce(string_agg(h,'' ORDER BY h),'')) AS md5 FROM (SELECT md5(row_to_json(t)::text) h FROM {} t {} ) x").format(
            sql.Identifier('public', table), sql.SQL(clause)), params).fetchone()

    def triggers():
        return rows("SELECT c.relname,t.tgname,t.tgenabled,pg_get_triggerdef(t.oid) AS definition FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' ORDER BY c.relname,t.tgname")

    foreign_keys = rows("SELECT conrelid::regclass::text AS child,confrelid::regclass::text AS parent,pg_get_constraintdef(oid) AS definition FROM pg_constraint WHERE contype='f' ORDER BY 1,2,3")
    if mode == 'plan':
        cutoff = rows("SELECT clock_timestamp() AS cutoff")[0]['cutoff']
        candidates = rows("SELECT id FROM newsletter_jobs WHERE status IN ('pending','failed') AND created_at<=%s ORDER BY id", (cutoff,))
        plan = {'cutoff': cutoff, 'ids': [r['id'] for r in candidates], 'foreign_keys': foreign_keys}
    else:
        plan = json.loads((out / 'plan.json').read_text())
        assert foreign_keys == plan['foreign_keys'], 'Foreign keys changed'
    ids = plan['ids']
    assert ids, 'Empty cohort'
    jobs = rows("SELECT * FROM newsletter_jobs WHERE id=ANY(%s) ORDER BY id", (ids,))
    assert len(jobs) == len(ids)
    assert all(j['status'] in ('pending', 'failed') and j['source_id'] and j['article_url'] for j in jobs)
    assessments = rows("SELECT * FROM newsletter_source_assessments WHERE job_id=ANY(%s) ORDER BY id", (ids,))
    aids = [r['id'] for r in assessments]
    attempts = rows("SELECT * FROM newsletter_source_assessment_attempts WHERE assessment_id=ANY(%s) ORDER BY assessment_id,attempt", (aids,))
    events = rows("SELECT * FROM newsletter_events WHERE job_id=ANY(%s) ORDER BY id", (ids,))
    # Check every live FK into the deletion set, including future schema additions.
    allowed = {('newsletter_events', 'newsletter_jobs'), ('newsletter_source_assessments', 'newsletter_jobs'),
               ('newsletter_source_assessment_attempts', 'newsletter_source_assessments')}
    for fk in foreign_keys:
        if fk['parent'] not in ('newsletter_jobs', 'newsletter_source_assessments', 'newsletter_source_assessment_attempts'):
            continue
        if (fk['child'], fk['parent']) in allowed:
            continue
        # Current protected references are single-column; unknown FK shape aborts.
        import re
        match = re.fullmatch(r'FOREIGN KEY \((\w+)\) REFERENCES \w+\(id\)', fk['definition'])
        assert match, fk
        values = ids if fk['parent'] == 'newsletter_jobs' else aids
        assert not rows(sql.SQL('SELECT 1 FROM {} WHERE {}=ANY(%s) LIMIT 1').format(
            sql.Identifier(fk['child']), sql.Identifier(match[1])), (values,)), fk
    # Non-FK observability references are also protected identities.
    assert not rows('SELECT 1 FROM newsletter_monitoring_incidents WHERE job_id=ANY(%s::text[]) LIMIT 1',
                    ([str(i) for i in ids],)), 'Monitoring incident dependency'
    before_triggers = triggers()
    selected = [t for t in before_triggers if t['tgname'] == 'newsletter_source_assessment_frozen']
    assert {t['relname'] for t in selected} == {'newsletter_source_assessments', 'newsletter_source_assessment_attempts'}
    assert len(selected) == 2
    clauses = {
        'newsletter_jobs': ('WHERE NOT (id=ANY(%s))', (ids,)),
        'newsletter_events': ('WHERE NOT (job_id=ANY(%s))', (ids,)),
        'newsletter_source_assessments': ('WHERE NOT (job_id=ANY(%s))', (ids,)),
        'newsletter_source_assessment_attempts': ('WHERE NOT (assessment_id=ANY(%s))', (aids,)),
    }
    before = {t: fingerprint(t, *clauses.get(t, ('', ()))) for t in tables}
    cohort = {'jobs': jobs, 'assessments': assessments, 'attempts': attempts, 'events': events}
    # JSON representation is stable across process boundaries, including UUID/bytea.
    cohort_hash = hashlib.sha256(json.dumps(cohort, sort_keys=True, default=str).encode()).hexdigest()
    if mode == 'plan':
        plan.update(cohort_sha256=cohort_hash, fingerprints=before, triggers=before_triggers)
        save(out / 'plan.json', plan)
        save(out / 'cohort-before.json', cohort)
        conn.rollback()
        print(json.dumps({'mode': mode, 'cutoff': str(plan['cutoff']), 'counts': {k: len(v) for k,v in cohort.items()}, 'ids': ids}))
        return
    assert cohort_hash == plan['cohort_sha256'], 'Frozen cohort changed'
    assert before == plan['fingerprints'], 'Held database changed since plan'
    assert before_triggers == plan['triggers'], 'Triggers changed'
    inserted = []
    for job in jobs:
        inserted.extend(rows("INSERT INTO newsletter_baseline_articles(source_id,article_url) VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING source_id,article_url,recorded_at", (job['source_id'], job['article_url'])))
    save(out / (mode + '-baseline-inserted.json'), inserted)
    for t in selected:
        conn.execute(sql.SQL('ALTER TABLE {} DISABLE TRIGGER newsletter_source_assessment_frozen').format(sql.Identifier(t['relname'])))
    counts = {}
    for table, column, values in [('newsletter_source_assessment_attempts','assessment_id',aids),
                                   ('newsletter_source_assessments','job_id',ids),
                                   ('newsletter_events','job_id',ids), ('newsletter_jobs','id',ids)]:
        counts[table] = conn.execute(sql.SQL('DELETE FROM {} WHERE {}=ANY(%s)').format(
            sql.Identifier(table), sql.Identifier(column)), (values,)).rowcount
        assert not rows(sql.SQL('SELECT 1 FROM {} WHERE {}=ANY(%s) LIMIT 1').format(
            sql.Identifier(table), sql.Identifier(column)), (values,))
    for t in selected:
        state = {'O': 'ENABLE', 'D': 'DISABLE', 'R': 'ENABLE REPLICA', 'A': 'ENABLE ALWAYS'}[t['tgenabled']]
        conn.execute(sql.SQL('ALTER TABLE {} {} TRIGGER newsletter_source_assessment_frozen').format(
            sql.Identifier(t['relname']), sql.SQL(state)))
    assert triggers() == before_triggers
    for table in tables:
        if table == 'newsletter_baseline_articles':
            continue
        assert fingerprint(table, *clauses.get(table, ('', ()))) == before[table], table
    # Excluding exactly returned new keys must reproduce the entire prior baseline.
    conn.execute('CREATE TEMP TABLE new_baseline_keys(source_id uuid,article_url text) ON COMMIT DROP')
    for row in inserted:
        conn.execute('INSERT INTO new_baseline_keys VALUES (%s,%s)', (row['source_id'],row['article_url']))
    assert fingerprint('newsletter_baseline_articles', 'WHERE NOT EXISTS (SELECT 1 FROM new_baseline_keys n WHERE n.source_id=t.source_id AND n.article_url=t.article_url)') == before['newsletter_baseline_articles']
    assert fingerprint('newsletter_baseline_articles')['count'] == before['newsletter_baseline_articles']['count'] + len(inserted)
    for job in jobs:
        # Same known-set UNION as articles.py:179-181; no discovery/provider call.
        known = rows('SELECT article_url FROM newsletter_jobs WHERE source_id=%s AND article_url IS NOT NULL UNION SELECT article_url FROM newsletter_baseline_articles WHERE source_id=%s', (job['source_id'],job['source_id']))
        assert job['article_url'] in {r['article_url'] for r in known}
    result = {'mode': mode, 'deleted': counts, 'baseline_inserted': len(inserted), 'all_public_tables': len(tables),
              'protected_and_noncohort_fingerprints': 'identical', 'triggers': 'identical', 'known_set': 'all candidate URLs retained', 'ids': ids}
    if mode == 'rehearsal':
        conn.rollback()
        assert {t: fingerprint(t, *clauses.get(t, ('', ()))) for t in tables} == before
        assert triggers() == before_triggers
        assert len(rows('SELECT id FROM newsletter_jobs WHERE id=ANY(%s)', (ids,))) == len(ids)
        conn.rollback()
        result['rollback_verified'] = True
    else:
        assert json.loads((out / 'rehearsal.json').read_text())['rollback_verified']
        conn.commit()
        result['committed_at'] = dt.datetime.now(dt.timezone.utc).isoformat()
        assert not rows('SELECT id FROM newsletter_jobs WHERE id=ANY(%s)', (ids,))
        assert triggers() == before_triggers
    save(out / (mode + '.json'), result)
    print(json.dumps(result))


def host():
    assert os.geteuid() == 0
    os.umask(0o077)
    directory = Path('/srv/backups') / ('epinews-job-cleanup-' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-202l')
    directory.mkdir(mode=0o700)
    directory.joinpath('maintenance.py').write_bytes(Path(__file__).read_bytes())
    directory.joinpath('ROLLBACK.txt').write_text(
        'Hold worker/backend/monitor with the same explicit Compose files before rollback.\n'
        'postgres.dump is a complete pre-cleanup custom PG dump; restore-list.txt verifies its TOC.\n'
        'Do not restore the full dump into the resumed live database: that loses subsequent writes.\n'
        'For selective rollback, extract only manifest IDs from this dump in a separately authorized isolated restore,\n'
        'then insert original jobs, events, assessments and attempts in FK order under locks.\n'
        'Job insertion policy triggers must be accounted for to preserve original assessment_policy exactly.\n'
        'Remove only keys in execute-baseline-inserted.json, after verifying no later dependency;\n'
        'never remove pre-existing baseline entries. Preserve sequence high-water marks.\n'
        'cohort-before.json is a human/audit manifest; bytea fields are not a direct restore format.\n'
        'No automated rollback after writer resume. Re-inventory and explicitly authorize selective restoration.\n')
    compose = ['docker','compose','--project-name','epinews','--env-file','/srv/docker/epinews/.env',
               '-f','/srv/docker/epinews/docker-compose.yml','-f','/srv/docker/epinews/fayaalink.compose.yml',
               '--profile','processing','--profile','monitoring']

    def markers():
        ids = subprocess.check_output(['docker','ps','-aq'], text=True).split()
        data = json.loads(subprocess.check_output(['docker','inspect',*ids]))
        return {c['Name'].lstrip('/'): {'id': c['Id'], 'started': c['State']['StartedAt'],
                'running': c['State']['Running'], 'restarts': c['RestartCount'],
                'health': c['State'].get('Health',{}).get('Status'),
                'image': c['Image'], 'config_sha256': hashlib.sha256(json.dumps(c['Config'],sort_keys=True).encode()).hexdigest()}
                for c in data}

    initial = markers()
    save(directory / 'services-before.json', initial)
    backend = json.loads(subprocess.check_output(['docker','inspect','epinews-backend-1']))[0]
    env = dict(os.environ)
    env['DATABASE_URL'] = next(e.split('=',1)[1] for e in backend['Config']['Env'] if e.startswith('DATABASE_URL='))
    network = next(iter(backend['NetworkSettings']['Networks']))
    services = [s for s in ('worker','backend','monitor') if initial['epinews-'+s+'-1']['running']]
    db_command = ['docker','run','--rm','--user','0','--network',network,'--env','DATABASE_URL',
                  '--volume',str(directory)+':/maintenance','--entrypoint','python',backend['Image'],
                  '/maintenance/maintenance.py']
    print('BACKUP_DIRECTORY=' + str(directory), flush=True)
    try:
        run(compose + ['stop', '-t', '60', *services])
        # No remaining clients may write while the dump and frozen manifests are made.
        query = "SELECT pid,application_name,state FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid() AND backend_type='client backend';"
        clients = subprocess.check_output(['docker','exec','epinews-database-1','sh','-c',
            'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "$1"','sh',query], text=True)
        assert not clients.strip(), 'Unexpected database clients: ' + clients
        with (directory / 'postgres.dump').open('wb') as f:
            run(['docker','exec','epinews-database-1','sh','-c','pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc'], stdout=f)
        assert (directory / 'postgres.dump').stat().st_size > 100000
        with (directory / 'restore-list.txt').open('wb') as f, (directory / 'postgres.dump').open('rb') as dump:
            run(['docker','exec','-i','epinews-database-1','pg_restore','--list'], stdin=dump, stdout=f)
        assert 'TABLE DATA public newsletter_jobs' in (directory / 'restore-list.txt').read_text()
        save(directory / 'backup-manifest.json', {'bytes': (directory/'postgres.dump').stat().st_size,
            'sha256': hashlib.sha256((directory/'postgres.dump').read_bytes()).hexdigest(), 'restore_list_verified': True})
        for mode in ('plan','rehearsal','execute'):
            run(db_command + [mode,'/maintenance'], env=env)
    finally:
        errors = []
        for service in reversed(services):
            try:
                run(compose + ['start',service])
            except subprocess.CalledProcessError as exc:
                errors.append(str(exc))
        final = markers()
        save(directory / 'services-after.json', final)
        unrelated = [n for n,v in initial.items() if n not in {'epinews-'+s+'-1' for s in services}]
        assert all(final.get(n) == initial[n] for n in unrelated), 'Unrelated container marker changed'
        assert all(final['epinews-'+s+'-1']['running'] for s in services)
        assert not errors, errors
        print('RESTORED_SERVICES=' + ','.join(services), flush=True)
        print('PRESERVED_OTHER_CONTAINER_MARKERS=' + str(len(unrelated)), flush=True)


if __name__ == '__main__':
    if len(sys.argv) == 3:
        database(*sys.argv[1:])
    else:
        host()
