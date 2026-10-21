"""Authorized SehaRadar-5jm cohort update; run through backend stdin with writers held.

Only the fixed 61 verified historical identities may change, and only their Buffer
status/reason. Run again to verify without rewriting. Output is backup evidence;
keep it private. Does not initialize schema, contact Ghost/Buffer or delete data.
"""
import json

from newsletter.db import connect

IDS = [602,604,605,607,608,609,618,619,621,624,628,632,633,634,636,641,646,647,
       651,655,662,663,665,673,676,681,682,684,686,687,689,690,692,693,695,696,
       697,710,711,721,722,723,726,733,735,736,737,738,739,740,741,742,743,745,
       746,747,749,750,753,754,757]

with connect() as db, db.transaction():
    db.execute("SET LOCAL lock_timeout='30s'")
    db.execute("SELECT pg_advisory_xact_lock(710307)")
    rows = db.execute("""SELECT b.*,p.status AS publication_status,p.ghost_id,
        p.delivered_at,p.published_revision,p.mutation_pending AS ghost_mutation_pending,
        j.assessment_policy FROM newsletter_buffer_x_outbox b
        JOIN newsletter_publications p ON p.story_id=b.story_id
        JOIN newsletter_stories s ON s.id=b.story_id JOIN newsletter_jobs j ON j.id=s.job_id
        WHERE b.story_id=ANY(%s) ORDER BY b.story_id FOR UPDATE OF b,p""", (IDS,)).fetchall()
    assert len(rows) == len(IDS) == 61
    assert [r['story_id'] for r in rows] == IDS
    already_done = all(r['status']=='excluded' and r['reason_code']=='legacy_undelivered' for r in rows)
    assert already_done or all(r['status']=='waiting' and r['reason_code']=='awaiting_public_news' for r in rows)
    assert all(r['publication_status']=='blocked' and r['ghost_id'] is None
        and r['delivered_at'] is None and r['published_revision']==0
        and not r['ghost_mutation_pending'] and r['assessment_policy'] is None
        and r['buffer_post_id'] is None and not r['mutation_pending'] and r['payload'] is None
        and r['claim_token'] is None and r['lease_until'] is None for r in rows)

    def fingerprints():
        result = {}
        for table in ('newsletter_jobs','newsletter_stories','newsletter_publications',
                      'newsletter_assessments','newsletter_source_assessments','newsletter_events',
                      'newsletter_buffer_x_state'):
            result[table] = db.execute(f"SELECT count(*) AS count,md5(string_agg(md5(to_jsonb(t)::text),'' ORDER BY md5(to_jsonb(t)::text))) AS hash FROM {table} t").fetchone()
        result['other_buffer_rows'] = db.execute("""SELECT count(*) AS count,
            md5(string_agg(md5(to_jsonb(t)::text),'' ORDER BY story_id)) AS hash
            FROM newsletter_buffer_x_outbox t WHERE NOT story_id=ANY(%s)""", (IDS,)).fetchone()
        return result

    before = fingerprints()
    updated = []
    if not already_done:
        updated = db.execute("""UPDATE newsletter_buffer_x_outbox SET status='excluded',
            reason_code='legacy_undelivered' WHERE story_id=ANY(%s) RETURNING story_id""", (IDS,)).fetchall()
        assert len(updated)==61
    after = fingerprints()
    assert before == after, 'Unrelated state changed'
    saved = db.execute("SELECT * FROM newsletter_buffer_x_outbox WHERE story_id=ANY(%s) ORDER BY story_id", (IDS,)).fetchall()
    assert all(r['status']=='excluded' and r['reason_code']=='legacy_undelivered' for r in saved)
    print(json.dumps({'issue':'SehaRadar-5jm','ids':IDS,'updated':len(updated),
        'already_done':already_done,'before_fingerprints':before,'after_fingerprints':after,
        'buffer_rows_before':rows,'buffer_rows_after':saved},default=str))
