import os
import unittest
from contextlib import nullcontext
from datetime import date
from unittest.mock import MagicMock, patch

import httpx
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from fastapi import HTTPException

from newsletter.staff import weekly_posts
from newsletter.digest import SELECTION_POLICY


class StaffWorkspaceTests(unittest.TestCase):
    def test_ghost_denial_and_failure_never_read_snapshots(self):
        for cookie, status in [(None, 401), ('forged-session', 401), ('expired-session', 503)]:
            response = httpx.Response(status, request=httpx.Request('GET', 'http://ghost/ghost/staff-data/'))
            with patch('newsletter.staff.connect') as connect, patch('newsletter.staff.httpx.Client') as client:
                client.return_value.__enter__.return_value.get.return_value = response
                with self.assertRaises(HTTPException) as error:
                    weekly_posts(1, cookie, None, None)
                self.assertEqual(error.exception.status_code, status)
                connect.assert_not_called()

    def test_current_ghost_page_uses_source_news_week_and_preserves_pagination(self):
        response = httpx.Response(200, json={'posts': [
            {'id': 'managed', 'title': 'Edited Ghost title'}, {'id': 'unmanaged', 'title': 'Manual post'}
        ], 'pagination': {'next': 2}}, request=httpx.Request('GET', 'http://ghost/ghost/staff-data/'))
        db = MagicMock()
        db.execute.side_effect = [[{'ghost_id': 'managed', 'story_id': 1, 'news_date': date(2026, 1, 1)}], []]
        with patch('newsletter.staff.connect') as connect, patch('newsletter.staff.httpx.Client') as client:
            connect.return_value.__enter__.return_value = db
            client.return_value.__enter__.return_value.get.return_value = response
            result = weekly_posts(1, 'session', 'http://localhost:8080', None)
            kwargs = client.return_value.__enter__.return_value.get.call_args.kwargs
        self.assertEqual(kwargs['headers'], {'Cookie': 'session', 'Origin': 'http://localhost:8080'})
        self.assertEqual(result['posts'][0]['title'], 'Edited Ghost title')
        self.assertEqual(result['posts'][0]['week']['year'], 2025)
        self.assertEqual(result['posts'][0]['week']['week'], 53)
        self.assertIsNone(result['posts'][1]['week'])
        self.assertEqual(result['pagination']['next'], 2)
        self.assertEqual(db.execute.call_args_list[0].args[1][1], ['managed', 'unmanaged'])
        self.assertEqual(result['posts'][0]['inclusion']['state'], 'pending')
        self.assertEqual(result['posts'][1]['inclusion']['state'], 'unmanaged')

    @unittest.skipUnless(os.getenv('TEST_DATABASE_URL'), 'Requires PostgreSQL; uses connection-local temporary tables')
    def test_real_sql_excludes_undelivered_inputs_and_preserves_failed_update_last_revision(self):
        posts = [{'id': f'ghost-{i}', 'slug': f'article-{i}', 'title': title} for i, title in enumerate([
            'Edited title', 'New approval', 'Failed initial draft', 'Previously confirmed title'], 1)]
        response = httpx.Response(200, json={'posts': posts, 'pagination': {'next': None}},
                                  request=httpx.Request('GET', 'http://ghost/ghost/staff-data/'))
        with psycopg.connect(os.environ['TEST_DATABASE_URL'], row_factory=dict_row) as db:
            db.execute('CREATE TEMP TABLE newsletter_jobs(id bigint, source_published_at date)')
            db.execute('CREATE TEMP TABLE newsletter_stories(id bigint, job_id bigint, created_at timestamptz)')
            db.execute('CREATE TEMP TABLE newsletter_publications(story_id bigint, ghost_id text, delivered_at timestamptz)')
            db.execute('CREATE TEMP TABLE newsletter_digests(week_start date, ghost_id text, revision bigint, '
                       'selection_inputs jsonb, pending_update jsonb, status text)')
            for i, news_date in enumerate(['2026-01-01', '2026-01-01', '2026-01-12', None], 1):
                db.execute('INSERT INTO newsletter_jobs VALUES(%s,%s)', (i, news_date))
                generated = '2026-01-19T22:30:00Z' if i == 4 else '2026-10-14T00:00:00Z'
                db.execute('INSERT INTO newsletter_stories VALUES(%s,%s,%s)', (i, i, generated))
                db.execute('INSERT INTO newsletter_publications VALUES(%s,%s,now())', (i, f'ghost-{i}'))
            for start, ghost_id, status, stories, pending in [
                ('2025-12-28', 'confirmed-issue', 'pending', [{'id': 1, 'headline': 'Old title'}],
                 {'revision': 3, 'inputs': {'stories': [{'id': 1}, {'id': 2}]}}),
                ('2026-01-11', None, 'failed', [{'id': 3, 'headline': 'Failed initial draft'}], None),
                ('2026-01-18', 'confirmed-before-failure', 'failed',
                 [{'id': 4, 'headline': 'Previously confirmed title'}], {'revision': 3, 'inputs': {'stories': []}}),
            ]:
                db.execute('INSERT INTO newsletter_digests VALUES(%s,%s,2,%s,%s,%s)',
                           (start, ghost_id, Jsonb({'policy_version': SELECTION_POLICY, 'stories': stories}),
                            Jsonb(pending) if pending else None, status))
            with patch('newsletter.staff.connect', return_value=nullcontext(db)), \
                    patch('newsletter.staff.httpx.Client') as client, \
                    patch.dict(os.environ, {'NEWSLETTER_EPI_WEEK': 'mmwr', 'EPINEWS_TIMEZONE': 'Asia/Riyadh'}):
                client.return_value.__enter__.return_value.get.return_value = response
                result = weekly_posts(1, 'session', None, None)
                client.return_value.__enter__.return_value.get.assert_called_once()
        states = [post['inclusion'] for post in result['posts']]
        self.assertEqual([state['state'] for state in states], ['included', 'pending', 'pending', 'included'])
        self.assertEqual([state['confirmed_revision'] for state in states], [2, None, None, 2])
        self.assertEqual([state['updating_revision'] for state in states], [3, 3, None, 3])
        self.assertTrue(states[0]['title_changed'])
        self.assertFalse(states[3]['title_changed'])
        self.assertEqual(result['posts'][0]['news_date'], '2026-01-01')
        self.assertEqual(result['posts'][3]['news_date'], '2026-01-20')

    def test_inclusion_uses_confirmed_revision_not_newer_pending_inputs(self):
        posts = [{'id': f'ghost-{i}', 'title': title} for i, title in enumerate([
            'Current title', 'Unchanged title', 'New approval'], 1)]
        records = [{'ghost_id': post['id'], 'story_id': i, 'news_date': date(2026, 1, 1)}
                   for i, post in enumerate(posts, 1)]
        digest = {'week_start': date(2025, 12, 28), 'ghost_id': 'confirmed-issue',
                  'policy_version': SELECTION_POLICY, 'revision': 2, 'pending_revision': 3,
                  'packed_stories': [{'id': 1, 'headline': 'Previously packed title'},
                                     {'id': 2, 'headline': 'Unchanged title'}]}
        response = httpx.Response(200, json={'posts': posts, 'pagination': {'next': None}},
                                  request=httpx.Request('GET', 'http://ghost/ghost/staff-data/'))
        with patch('newsletter.staff.connect') as connect, patch('newsletter.staff.httpx.Client') as client:
            db = connect.return_value.__enter__.return_value
            client.return_value.__enter__.return_value.get.return_value = response
            for delivered_id, policy in [('confirmed-issue', SELECTION_POLICY), (None, SELECTION_POLICY),
                                         ('legacy-issue', 'legacy-candidate-selection')]:
                digest.update(ghost_id=delivered_id, policy_version=policy)
                db.execute.side_effect = [records, [digest]]
                result = weekly_posts(1, 'session', None, None)
                states = [post['inclusion'] for post in result['posts']]
                if delivered_id == 'confirmed-issue':
                    self.assertEqual([state['state'] for state in states], ['included', 'included', 'pending'])
                    self.assertEqual([state['title_changed'] for state in states], [True, False, False])
                    self.assertEqual([state['confirmed_revision'] for state in states], [2, 2, None])
                    self.assertEqual([state['updating_revision'] for state in states], [3, 3, 3])
                else:
                    self.assertTrue(all(state['state'] == 'pending' and state['confirmed_revision'] is None
                                        and not state['title_changed'] for state in states))
            self.assertEqual(client.return_value.__enter__.return_value.get.call_count, 3)

    def test_skip_only_unmanaged_landing_and_retain_other_manual_posts(self):
        posts = [{'id': 'landing', 'slug': 'weekly-newsletter', 'title': 'Landing'},
                 {'id': 'managed', 'slug': 'weekly-newsletter', 'title': 'Real managed article'},
                 {'id': 'manual', 'slug': 'other-manual', 'title': 'Other manual article'}]
        response = httpx.Response(200, json={'posts': posts, 'pagination': {'next': 2}},
                                  request=httpx.Request('GET', 'http://ghost/ghost/staff-data/'))
        with patch('newsletter.staff.connect') as connect, patch('newsletter.staff.httpx.Client') as client:
            connect.return_value.__enter__.return_value.execute.side_effect = [[
                {'ghost_id': 'managed', 'story_id': 1, 'news_date': date(2026, 1, 1)}], []]
            client.return_value.__enter__.return_value.get.return_value = response
            result = weekly_posts(1, 'session', None, None)
        self.assertEqual([post['id'] for post in result['posts']], ['managed', 'manual'])
        self.assertEqual(result['pagination']['next'], 2)
