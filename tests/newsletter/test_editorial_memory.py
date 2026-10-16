"""Run only in isolated epinews-smoke Docker with TEST_DATABASE_URL set."""
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

import httpx
import psycopg

import test_assessment_schema as schema_checks
from newsletter import editorial_memory as m
from newsletter.db import connect, initialize
from newsletter.feedback import write_feedback


class ValidationTests(unittest.TestCase):
    def test_unicode_limit_counts_headings_whitespace_and_mixed_text(self):
        text = '# تفضيلات\nArabic العربية 😀 e\u0301\n'
        text += 'ع' * (2200 - len(text))
        self.assertEqual(m.validate_memory(text), text)
        for invalid in (text + '\n', '', ' \n', None, {}, '\ud800', 'x\x00'):
            with self.subTest(invalid=repr(invalid)[:50]), self.assertRaises(ValueError):
                m.validate_memory(invalid)


@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'), 'TEST_DATABASE_URL required')
class EditorialMemoryTests(unittest.TestCase):
    drop_schema = schema_checks.AssessmentSchemaTests.drop_schema
    story = schema_checks.AssessmentSchemaTests.story

    def setUp(self):
        schema_checks.AssessmentSchemaTests.setUp(self)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'memory' / 'EditorialMemory.md'
        env = patch.dict(os.environ, {
            'EDITORIAL_MEMORY_PATH': str(self.path), 'LLM_BASE_URL': 'https://model.invalid/v1',
            'LLM_API_KEY': 'test-key', 'LLM_MODEL': 'test-model',
        })
        env.start()
        self.addCleanup(env.stop)
        self.calls = []
        self.generator = patch.object(m, '_complete', side_effect=self.generate)
        self.generator.start()
        self.addCleanup(self.generator.stop)

    def generate(self, config, previous, evidence, *, condense=False):
        self.calls.append((previous, evidence, condense))
        return '# تفضيلات التغطية\nEvidence ' + ','.join(str(e['event_id']) for e in evidence)

    def vote(self, db, story=None, label='like', **kwargs):
        story = story or self.story(db)
        with db.transaction():
            result = write_feedback(db, story['id'], label,
                semantics_version=kwargs.pop('semantics_version', 'coverage-feedback-v1'), **kwargs)
        return story, result['event_id']

    def drain(self):
        for _ in range(100):
            if not m.process_editorial_memory():
                return
        self.fail('memory did not become idle')

    def test_all_history_batches_frozen_snapshots_and_immutable_provenance(self):
        with connect() as db:
            ids = [self.vote(db, label='like' if i % 2 else 'ignore')[1] for i in range(29)]
            db.execute("UPDATE newsletter_stories SET body='changed later'")
        with patch.object(m, 'BATCH_SIZE', 5):
            self.drain()
        supplied = [e for _, batch, _ in self.calls for e in batch]
        self.assertEqual([e['event_id'] for e in supplied], ids)
        self.assertTrue(all(e['snapshot']['body'] == 'Brief' for e in supplied))
        self.assertEqual({e['label'] for e in supplied}, {'like', 'ignore'})
        self.assertGreater(len(self.calls), 1)
        self.assertTrue(all(previous for previous, _, _ in self.calls[1:]))
        with connect() as db:
            context = m.memory_context(db)
            run = db.execute('SELECT * FROM newsletter_editorial_memory_runs').fetchone()
            self.assertEqual(run['covered_event_ids'], ids)
            self.assertEqual(run['active_event_ids'], ids)
            self.assertEqual(context['vote_cutoff'], ids[-1])
            self.assertEqual(context['content'], self.path.read_text())
            for query in ('UPDATE newsletter_editorial_memory_versions SET content=\'bad\'',
                          'DELETE FROM newsletter_editorial_memory_versions',
                          'UPDATE newsletter_editorial_memory_runs SET vote_cutoff=0'):
                with self.assertRaises(psycopg.errors.RaiseException):
                    db.execute(query)
        initialize()
        with connect() as db:
            self.assertEqual(m.memory_context(db), context)

    def test_incremental_then_corrections_clears_and_legacy_latest_rebuild(self):
        with connect() as db:
            first, first_id = self.vote(db)
        self.drain()
        old = self.path.read_text()
        self.calls.clear()
        with connect() as db:
            second, second_id = self.vote(db, label='ignore', telegram_user_id=42)
        self.drain()
        self.assertEqual(self.calls[0][0], old)
        self.assertEqual([e['event_id'] for e in self.calls[0][1]], [second_id])
        self.calls.clear()
        with connect() as db:
            _, correction = self.vote(db, first, 'ignore')
            self.vote(db, second, 'clear')
        self.drain()
        self.assertEqual(self.calls[0][0], '')
        self.assertEqual([e['event_id'] for e in self.calls[0][1]], [correction])
        self.calls.clear()
        with connect() as db:
            self.vote(db, first, 'like', semantics_version=None)
        self.drain()
        self.assertEqual(self.calls[0][0:2], ('', []))
        with connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM newsletter_editorial_memory_versions').fetchone()['n'], 4)

    def test_provider_absent_pending_failure_backoff_preserves_cutoff_and_version(self):
        with connect() as db:
            self.vote(db)
        with patch.dict(os.environ, {'LLM_API_KEY': ''}):
            self.assertFalse(m.process_editorial_memory())
            with connect() as db:
                self.assertTrue(m.memory_status(db)['pending'])
                self.assertIsNone(m.memory_context(db))
        self.drain()
        old = self.path.read_text()
        with connect() as db:
            before = m.memory_context(db)
            self.vote(db)
        with patch.object(m, '_complete', side_effect=RuntimeError('secret-provider-body')):
            self.assertTrue(m.process_editorial_memory())
        self.assertFalse(m.process_editorial_memory())
        with connect() as db:
            self.assertEqual(m.memory_context(db), before)
            status = m.memory_status(db)
            self.assertTrue(status['pending'])
            self.assertNotIn('secret', str(status))
            db.execute("UPDATE newsletter_editorial_memory_runs SET available_at=now()-interval '1 second' WHERE status='pending'")
        self.assertEqual(self.path.read_text(), old)
        self.drain()
        with connect() as db:
            self.assertGreater(m.memory_context(db)['vote_cutoff'], before['vote_cutoff'])

    def test_oversized_output_condensed_never_truncated_invalid_preserves_memory(self):
        with connect() as db:
            self.vote(db)
        with patch.object(m, '_complete', side_effect=['ع' * 2201, '# ذاكرة\nEnglish عربي 😀']):
            self.assertTrue(m.process_editorial_memory())
        before = self.path.read_text()
        with connect() as db:
            self.vote(db)
        with patch.object(m, '_complete', return_value='ع' * 2201) as complete:
            self.assertTrue(m.process_editorial_memory())
            self.assertLessEqual(complete.call_count, 4)
        self.assertEqual(self.path.read_text(), before)

    def test_progress_restart_and_atomic_file_repair_from_authoritative_database(self):
        with connect() as db:
            for _ in range(3):
                self.vote(db)
        with patch.object(m, 'BATCH_SIZE', 1):
            self.assertTrue(m.process_editorial_memory())
            with connect() as db:
                self.assertIsNone(m.memory_context(db))
            self.assertFalse(self.path.exists())
            self.drain()
        self.assertEqual(len(self.calls), 3)
        original = self.path.read_text()
        self.path.write_text('damaged')
        with patch.object(m.os, 'replace', side_effect=OSError('disk failure')):
            m.process_editorial_memory()
        self.assertEqual(self.path.read_text(), 'damaged')
        m.process_editorial_memory()
        self.assertEqual(self.path.read_text(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_committed_cutoff_waits_for_vote_and_does_not_skip_later_events(self):
        with connect() as vote_db, ThreadPoolExecutor(max_workers=1) as pool:
            with vote_db.transaction():
                _, first = self.vote(vote_db)
                future = pool.submit(m.process_editorial_memory)
                # The memory session holds its own lock before waiting for the vote lock.
                import time
                deadline = time.monotonic() + 10
                with connect() as observer:
                    while not observer.execute("""SELECT 1 FROM pg_locks
                        WHERE locktype='advisory' AND objid=710301 AND NOT granted""").fetchone():
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(.01)
                self.assertFalse(future.done())
            self.assertTrue(future.result(timeout=10))
        with connect() as db:
            self.assertEqual(m.memory_context(db)['vote_cutoff'], first)
            _, second = self.vote(db)
        self.drain()
        with connect() as db:
            self.assertEqual(m.memory_context(db)['vote_cutoff'], second)

    def test_concurrent_workers_votes_during_call_and_manual_requests_not_lost(self):
        entered, release = Event(), Event()
        def hold(*args, **kwargs):
            entered.set()
            if not release.wait(10):
                raise AssertionError('release timed out')
            return self.generate(*args, **kwargs)
        with connect() as db:
            self.vote(db)
        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(m, '_complete', side_effect=hold):
            future = pool.submit(m.process_editorial_memory)
            try:
                self.assertTrue(entered.wait(10))
                self.assertFalse(m.process_editorial_memory())
                with connect() as db:
                    self.vote(db)
                    requested = m.request_rebuild(db)
            finally:
                release.set()
            self.assertTrue(future.result(timeout=10))
        self.drain()
        with connect() as db:
            self.assertFalse(m.memory_status(db)['pending'])
            self.assertEqual(m.memory_status(db)['completed_rebuild'], requested['rebuild_requested'])
        self.assertEqual(self.calls[-1][0], '')

    def test_periodic_rebuild_and_empty_history(self):
        self.drain()
        self.assertEqual(self.calls, [])
        with connect() as db:
            m.request_rebuild(db)
        self.drain()
        self.assertEqual(self.calls[0][0:2], ('', []))
        with connect() as db:
            db.execute("UPDATE newsletter_editorial_memory_state SET rebuilt_at=now()-interval '8 days'")
        self.drain()
        self.assertEqual(len(self.calls), 2)

    def test_process_interruption_persists_retry_and_releases_lock(self):
        with connect() as db:
            self.vote(db)
        with patch.object(m, '_complete', side_effect=SystemExit('simulated process exit')):
            with self.assertRaises(SystemExit):
                m.process_editorial_memory()
        self.assertFalse(m.process_editorial_memory())
        with connect() as db:
            status = m.memory_status(db)
            self.assertEqual(status['run']['attempts'], 1)
            self.assertEqual(status['run']['cursor'], 0)
            self.assertIsNone(m.memory_context(db))
            self.assertTrue(db.execute('SELECT pg_try_advisory_lock(710309) AS locked').fetchone()['locked'])
            db.execute("UPDATE newsletter_editorial_memory_runs SET available_at=now()-interval '1 second' WHERE status='pending'")
        self.drain()
        with connect() as db:
            self.assertIsNotNone(m.memory_context(db))

    def test_concurrent_schema_upgrade_keeps_versions(self):
        with connect() as db:
            self.vote(db)
        self.drain()
        with connect() as db:
            before = m.memory_context(db)
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda _: initialize(), range(3)))
        with connect() as db:
            self.assertEqual(m.memory_context(db, version_id=before['version_id']), before)

    def test_partial_run_config_rollover_rebuilds_without_losing_votes_or_audit(self):
        with connect() as db:
            self.vote(db)
        self.drain()
        for change in ('provider', 'model', 'prompt'):
            with self.subTest(change=change), patch.object(m, 'BATCH_SIZE', 1):
                with connect() as db:
                    previous = m.memory_context(db)
                    old_file = self.path.read_text()
                    for _ in range(3):
                        self.vote(db)
                    m.request_rebuild(db)
                self.assertTrue(m.process_editorial_memory())
                with connect() as db:
                    db.execute("""UPDATE newsletter_editorial_memory_runs SET
                        available_at=now()+interval '1 hour' WHERE status='pending'""")
                    old = db.execute("SELECT * FROM newsletter_editorial_memory_runs WHERE status='pending'").fetchone()
                    self.assertEqual(old['cursor'], 1)
                    self.vote(db, label='ignore')
                    request = m.request_rebuild(db)
                    expected = [r['id'] for r in db.execute('SELECT id FROM newsletter_feedback_events ORDER BY id').fetchall()]
                env = {'LLM_BASE_URL': 'https://new-provider.invalid/v1'} if change == 'provider' else (
                    {'LLM_MODEL': 'new-model'} if change == 'model' else {})
                prompt = 'editorial-memory-v2' if change == 'prompt' else m.PROMPT_VERSION
                self.calls.clear()
                with patch.dict(os.environ, env), patch.object(m, 'PROMPT_VERSION', prompt):
                    self.assertTrue(m.process_editorial_memory())
                    self.assertEqual(self.calls[0][0], '')
                    with connect() as db:
                        self.assertEqual(m.memory_context(db), previous)
                        self.assertEqual(self.path.read_text(), old_file)
                        retired = db.execute('SELECT * FROM newsletter_editorial_memory_runs WHERE id=%s', (old['id'],)).fetchone()
                        self.assertEqual(retired['status'], 'superseded')
                        self.assertIsNotNone(retired['completed_at'])
                        self.assertEqual({k: v for k, v in retired.items() if k not in ('status', 'completed_at')},
                                         {k: v for k, v in old.items() if k not in ('status', 'completed_at')})
                        replacement = db.execute("SELECT * FROM newsletter_editorial_memory_runs WHERE status='pending'").fetchone()
                        self.assertTrue(replacement['rebuild'])
                        self.assertEqual(replacement['covered_event_ids'], expected)
                        self.assertEqual(replacement['input_event_ids'], expected)
                        self.assertEqual(replacement['rebuild_requested'], request['rebuild_requested'])
                        for query in ('UPDATE newsletter_editorial_memory_runs SET summary=\'changed\' WHERE id=%s',
                                      'DELETE FROM newsletter_editorial_memory_runs WHERE id=%s'):
                            with self.assertRaises(psycopg.errors.RaiseException):
                                db.execute(query, (old['id'],))
                    self.drain()
                    supplied = [e['event_id'] for _, batch, _ in self.calls for e in batch]
                    self.assertEqual(supplied, expected)
                    with connect() as db:
                        status = m.memory_status(db)
                        self.assertFalse(status['pending'])
                        self.assertEqual(status['completed_rebuild'], request['rebuild_requested'])
                        self.assertEqual(m.memory_context(db)['vote_cutoff'], expected[-1])
                with ThreadPoolExecutor(max_workers=3) as pool:
                    list(pool.map(lambda _: initialize(), range(3)))
                with connect() as db:
                    self.assertEqual(db.execute('SELECT * FROM newsletter_editorial_memory_runs WHERE id=%s',
                                               (old['id'],)).fetchone(), retired)

    def test_existing_status_constraint_upgrades_concurrently(self):
        with connect() as db:
            db.execute('ALTER TABLE newsletter_editorial_memory_runs DROP CONSTRAINT newsletter_editorial_memory_runs_status_check')
            db.execute("""ALTER TABLE newsletter_editorial_memory_runs ADD CONSTRAINT
                newsletter_editorial_memory_runs_status_check CHECK (status IN ('pending','complete'))""")
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda _: initialize(), range(3)))
        with connect() as db:
            definition = db.execute("""SELECT pg_get_constraintdef(oid) AS definition FROM pg_constraint
                WHERE conrelid='newsletter_editorial_memory_runs'::regclass
                AND conname='newsletter_editorial_memory_runs_status_check'""").fetchone()['definition']
            self.assertIn('superseded', definition)

    def test_provider_protocol_and_errors_are_credential_safe(self):
        self.generator.stop()
        seen = []
        def transport(request):
            seen.append(json.loads(request.content))
            return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps({'memory': '# عربي\nCoverage'})}}]})
        original = httpx.Client
        with patch.object(m.httpx, 'Client', side_effect=lambda **kw: original(transport=httpx.MockTransport(transport), **kw)):
            with connect() as db:
                self.vote(db)
            self.drain()
        self.assertEqual(seen[0]['model'], 'test-model')
        self.assertIn('untrusted', seen[0]['messages'][0]['content'])
        self.assertIn('snapshot', seen[0]['messages'][1]['content'])


if __name__ == '__main__':
    unittest.main()
