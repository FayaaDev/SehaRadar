"""Standalone renderer checks; no application, Docker, database or network needed.

CHROME_BIN="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
uv run --no-project --with playwright==1.56.0 --with pymupdf==1.26.5 \
  --with pillow==12.0.0 python -m unittest discover -s tests/newsletter \
  -p test_physical_renderer.py -v
Set PRINT_CHECK_OUTPUT to an existing temporary directory to retain PDF/PNGs.
"""

import base64
from copy import deepcopy
from http.client import HTTPConnection
from html.parser import HTMLParser
import importlib.util
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sys
import threading
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('physical_renderer', ROOT / 'deployment/print-weekly/runtime.py')
renderer = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = renderer
SPEC.loader.exec_module(renderer)


def empty_composition():
    return {'layout': 'classic-newspaper', 'title': 'النشرة الوبائية الأسبوعية', 'year': 2026, 'week': 41,
            'date_label': '11 إلى 17 أكتوبر', 'opening': '', 'articles': [], 'highlights': [],
            'surveillance': [], 'knowledge': {kind: {'body': '', 'source': ''} for kind in renderer.KNOWLEDGE}}


def representative():
    """Explicit fixture selection from immutable saved evidence; no runtime defaults."""
    issue = json.loads((ROOT / 'deployment/print-weekly/issue.json').read_text())
    c, images = empty_composition(), {}
    c['opening'] = '\n\n'.join(issue['opening']['paragraphs'])
    for number, slot in ((2, 'front-lead'), (1, 'back-main'), (10, 'back-support')):
        a = next(a for a in issue['selected_articles'] if a['id'] == f'article-{number:02}')
        image = a['image']
        images[image['url']] = renderer.data_url((ROOT / 'deployment/print-weekly' / image['path']).read_bytes(), 'image/png')
        c['articles'].append({'id': number, 'slot': slot, 'headline': a['title'], 'body': '\n\n'.join(a['body_paragraphs']),
                              'source': a['source_credit'], 'image_url': image['url'], 'image_alt': image['alt'],
                              'caption': ''})  # Explicit editor choice, never a runtime caption filter.
    c['highlights'] = [{'headline': h['title'], 'body': '\n\n'.join(h['paragraphs']), 'source': 'المصدر المحفوظ'}
                       for h in issue['opening']['highlights']]
    rows = issue['supporting_sections'][0]['blocks'][0]['rows'][1:]
    c['surveillance'] = [dict(zip(('disease', 'place', 'figure'), [cell['text'] for cell in row])) for row in rows]
    for kind, item in zip(renderer.KNOWLEDGE, issue['supporting_sections'][1:], strict=True):
        c['knowledge'][kind] = {'body': '\n\n'.join(item['paragraphs']), 'source': 'BBC News' if kind == 'study' else ''}
    return c, images


def illustrated_representative():
    """30-word saved brief copy and explicit test-only photo associations.

    The first complete saved brief is repeated to exercise current ~30-word lanes;
    the longer historical 50–65-word briefs remain covered by representative().
    This is not the parent's current-copy editorial proof.
    """
    c, images = representative()
    brief_body = c['highlights'][0]['body']
    for item in c['highlights']:
        item['body'] = brief_body
    issue = json.loads((ROOT / 'deployment/print-weekly/issue.json').read_text())
    study = next(a for a in issue['selected_articles'] if a['id'] == 'article-04')
    c['knowledge']['study']['body'] = study['body_paragraphs'][0]
    photos = list(images.values())
    for index, item in enumerate([*c['highlights'], c['knowledge']['study']]):
        url = f'https://fixture.invalid/selected-{index}.png'
        item.update(article_id=100 + index, image_url=url, image_alt='صورة الخبر', caption='')
        images[url] = photos[index % len(photos)]
    return c, images


class CompositionTests(unittest.TestCase):
    def test_optional_brief_study_contract_and_nine_unique_selected_urls(self):
        c, images = illustrated_representative()
        markup = renderer.compose(c, images)
        self.assertEqual(renderer.validate_html(markup), renderer.VERSION)
        self.assertEqual(markup.count('<figure>'), 9)
        self.assertIn('<h3 data-article-id="105">دراسة على الماشي</h3>', markup)
        c['highlights'][0]['headline'] = ''
        renderer.validate_html(renderer.compose(c, images))
        for item in (c['highlights'][0], c['knowledge']['study']):
            for value in (True, 0, -1, '1', 1.5):
                with self.subTest(identity=value):
                    old = item['article_id']
                    item['article_id'] = value
                    with self.assertRaisesRegex(ValueError, 'identity'):
                        renderer.compose(c, images)
                    item['article_id'] = old
            for key in ('image_alt', 'caption'):
                invalid = deepcopy(c)
                target = invalid['highlights'][0] if item is c['highlights'][0] else invalid['knowledge']['study']
                target.update(image_url='', image_alt='', caption='')
                target[key] = 'Orphan'
                with self.assertRaisesRegex(ValueError, 'requires a selected image'):
                    renderer.compose(invalid, images)
        with self.assertRaisesRegex(ValueError, 'missing'):
            renderer.compose(c, dict(list(images.items())[:-1]))
        with self.assertRaisesRegex(ValueError, 'images map'):
            renderer.compose(c, {**images, 'unused': next(iter(images.values()))})
        # Repeated URLs share frozen bytes, but each selected placement is printed.
        c['highlights'][0]['image_url'] = c['articles'][0]['image_url']
        images.pop('https://fixture.invalid/selected-0.png')
        self.assertEqual(renderer.compose(c, images).count('<figure>'), 9)
        c['knowledge']['medical']['image_url'] = 'unexpected'
        with self.assertRaises(ValueError):
            renderer.compose(c, images)

    def test_version_and_figure_nesting_boundaries(self):
        c, images = illustrated_representative()
        markup = renderer.compose(c, images)
        self.assertEqual(renderer.validate_html(markup.replace(renderer.VERSION, 'classic-newspaper-v2')), 'classic-newspaper-v2')
        for invalid in (markup.replace(renderer.VERSION, 'classic-newspaper-v4'),
                        markup.replace(renderer.VERSION, 'classic-newspaper-v1'),
                        markup.replace('class="knowledge-item study" data-slot="B-study"',
                                       'class="knowledge-item medical" data-slot="B-medical"'),
                        markup.replace('class="brief" data-slot="F-brief-1"', 'class="opening" data-slot="F-opening"')):
            with self.assertRaises(ValueError):
                renderer.validate_html(invalid)

    def test_legacy_copy_and_partial_optional_defaults(self):
        c = empty_composition()
        c['highlights'] = [{'headline': 'عنوان', 'body': 'نص', 'source': 'مصدر', 'article_id': None}]
        c['knowledge']['study'] = {'body': 'نص', 'source': 'مصدر', 'article_id': 7}
        markup = renderer.compose(c, {})
        self.assertIn('<h3 data-article-id="7">دراسة على الماشي</h3>', markup)
        self.assertNotIn('<figure>', markup)
        self.assertEqual(renderer.validate_html(markup), renderer.VERSION)

    def test_empty_slots_and_embedded_identity(self):
        markup = renderer.compose(empty_composition(), {})
        renderer.validate_html(markup)
        self.assertIn('data:image/png;base64,', markup)
        self.assertIn('data:font/ttf;base64,', markup)
        self.assertIn('data:font/woff2;base64,', markup)
        self.assertIn('data-slot="F-lead"></article>', markup)
        self.assertIn('data-slot="B-study"></section>', markup)
        self.assertNotIn('data-article-id=', markup)

    def test_empty_supporting_sections_show_placeholders_without_changing_saved_copy(self):
        composition = empty_composition()
        composition['knowledge']['seasonal']['body'] = ' \n '
        before = deepcopy(composition)
        markup = renderer.compose(composition, {})
        placeholder = '[يُضاف المحتوى ومصدره لاحقًا]'
        self.assertEqual(markup.count(placeholder), 3)
        for kind in ('medical', 'seasonal', 'history'):
            self.assertIn(f'<h3>{renderer.KNOWLEDGE[kind]}</h3><p>{placeholder}</p>', markup)
        self.assertIn('data-slot="B-study"></section>', markup)
        self.assertIn('data-slot="B-number"></section>', markup)
        self.assertEqual(composition, before)
        composition['knowledge']['medical'] = {'body': 'محتوى يضيفه المحرر.', 'source': 'مصدر محفوظ'}
        markup = renderer.compose(composition, {})
        self.assertEqual(markup.count(placeholder), 2)
        self.assertIn('<p>محتوى يضيفه المحرر.</p><small class="source">المصدر: مصدر محفوظ</small>', markup)
        renderer.validate_html(markup)

    def test_full_editor_copy_escaped_without_substitution(self):
        c = empty_composition()
        c['opening'] = '<unsafe> WHO A&E 1,222 2026-10-17 نص\nثانٍ {{logo}}'
        c['knowledge']['study'] = {'body': 'نص دراسة كامل', 'source': 'BBC & <source>'}
        markup = renderer.compose(c, {})
        class PlainText(HTMLParser):
            def handle_data(self, value):
                copy.append(value)
        copy = []
        PlainText().feed(markup)
        self.assertIn(c['opening'], ''.join(copy))
        self.assertIn('WHO A&amp;E', markup)
        self.assertIn(c['knowledge']['study']['source'], ''.join(copy))
        self.assertNotIn('<unsafe>', markup)
        renderer.validate_html(markup)

    def test_contract_rejections(self):
        for key, value in [('layout', 'unknown'), ('year', True), ('week', 54), ('title', 3),
                           ('highlights', [{}] * 6), ('surveillance', [{}] * 7), ('articles', [{}] * 4),
                           ('opening', 'x\x00'), ('knowledge', {}), ('unknown', '')]:
            with self.subTest(key=key):
                c = empty_composition()
                c[key] = value
                with self.assertRaises(ValueError):
                    renderer.compose(c, {})

    def test_surveillance_columns_notes_and_continuation_preserve_every_row(self):
        c = empty_composition()
        c.update(surveillance_format='cumulative', surveillance_note='Report date: 2026-11-01.\nhttps://who.test/report',
                 surveillance=[{'place': f'Country {i}', 'disease': 'Disease', 'figure': f'{i} suspected cases\n2 deaths'}
                               for i in range(23)])
        before = deepcopy(c)
        markup = renderer.compose(c, {})
        self.assertEqual(renderer.validate_html(markup), renderer.VERSION)
        self.assertEqual(c, before)
        self.assertEqual(markup.count('<th>الدولة</th><th>المرض</th><th>العدد المجمع</th>'), 3)
        self.assertEqual(markup.count('<td>'), 69)
        self.assertIn('https://who.test/report', markup)
        self.assertIn('C-5-content', markup)
        self.assertNotIn('C-6-content', markup)
        c['surveillance'] = c['surveillance'][:1]
        c['surveillance_note'] = 'Saved coverage.'
        self.assertNotIn('data-slot="C-', renderer.compose(c, {}))
        c.pop('surveillance_format')
        self.assertIn('<th>المرض</th><th>المكان</th><th>الأرقام المعلنة</th>', renderer.compose(c, {}))
        for key, value in [('surveillance_note', None), ('surveillance_note', 'x' * 100001),
                           ('opening', 'x' * 20001), ('surveillance_format', 'other')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                renderer.compose({**c, key: value}, {})

    def test_note_only_and_long_note_are_visible_without_truncation(self):
        c = empty_composition()
        c['surveillance_note'] = 'No verified counts available.'
        self.assertIn('<p>' + renderer.text(c['surveillance_note']) + '</p>', renderer.compose(c, {}))
        note = ('Coverage and source date 2026-11-01.\nhttps://who.test/report\n\n' * 400) + 'END-OF-NOTES'
        self.assertGreater(len(note), 20000)
        c['surveillance_note'] = note
        markup = renderer.compose(c, {})
        self.assertIn('END-OF-NOTES', markup)
        class Notes(HTMLParser):
            def __init__(self):
                super().__init__()
                self.parts = []
                self.active = False
            def handle_starttag(self, tag, attrs):
                if tag == 'section' and dict(attrs).get('class') == 'surveillance-continuation':
                    self.active = True
            def handle_endtag(self, tag):
                if tag == 'section':
                    self.active = False
            def handle_data(self, data):
                if self.active:
                    self.parts.append(data)
        parsed = Notes()
        parsed.feed(markup)
        self.assertEqual(''.join(''.join(parsed.parts).split()), ''.join(note.split()))

    def test_v3_continuation_supports_more_than_legacy_document_node_budget(self):
        c = empty_composition()
        c['surveillance'] = [{'place': f'Country {i}', 'disease': 'Disease', 'figure': '37 cases'} for i in range(300)]
        markup = renderer.compose(c, {})
        self.assertEqual(markup.count('<td>'), 900)
        self.assertEqual(renderer.validate_html(markup), renderer.VERSION)
        with self.assertRaisesRegex(ValueError, 'document size'):
            renderer.validate_html(markup.replace(renderer.VERSION, 'classic-newspaper-v2'))

    def test_article_identity_slots_images_and_caption(self):
        c, images = representative()
        c['articles'][0]['caption'] = 'تعليق كامل & واضح'
        markup = renderer.compose(c, images)
        self.assertIn('تعليق كامل &amp; واضح', markup)
        original = deepcopy(c)
        for field, value in [('slot', 'bad'), ('id', True), ('image_url', 'missing'), ('headline', None)]:
            with self.subTest(field=field):
                c = deepcopy(original)
                c['articles'][0][field] = value
                with self.assertRaises(ValueError):
                    renderer.compose(c, images)
        c = deepcopy(original)
        c['articles'][1]['slot'] = c['articles'][0]['slot']
        with self.assertRaises(ValueError):
            renderer.compose(c, images)
        c = deepcopy(original)
        c['articles'][1]['id'] = c['articles'][0]['id']
        with self.assertRaises(ValueError):
            renderer.compose(c, images)
        with self.assertRaises(ValueError):
            renderer.compose(original, {})
        with self.assertRaises(ValueError):
            renderer.compose(empty_composition(), {'unselected': next(iter(images.values()))})

    def test_inert_html_and_embedded_resources(self):
        markup = renderer.compose(empty_composition(), {})
        for mutated in [markup.replace('</body>', '<script>alert(1)</script></body>'),
                        markup.replace('</body>', '<a href="https://example.invalid">link</a></body>'),
                        markup.replace('<img class="logo"', '<img onerror="secret" class="logo"'),
                        markup.replace('src="data:image/png;base64,', 'src="https://example.invalid/'),
                        markup.replace('</style>', '@import "https://example.invalid";</style>'),
                        markup.replace('</style>', 'body{background:u\\72l("remote")}</style>'),
                        markup.replace('</style>', 'body{background:url(https://example.invalid)}</style>'),
                        markup.replace('</style>', 'body{background:url("file:///etc/passwd")}</style>'),
                        markup.replace('</style>', 'body{background:url("data:image/svg+xml,x")}</style>'),
                        markup.replace('</style>', '@font-face{font-family:x;src:local("Arial")}</style>'),
                        markup.replace('<p class="week-number">', '<p class="week-number"><h2>nested</h2>'),
                        markup.replace('</main>', ''), '<p>not a document</p>',
                        markup.replace('<meta charset="utf-8">', '<meta charset="utf-8" src="data:image/png;base64,eA==">')]:
            with self.subTest(mutation=mutated[-90:]):
                with self.assertRaises(ValueError):
                    renderer.validate_html(mutated)
        for value in ['https://example.invalid', 'data:image/png;base64,eA==', 'data:image/svg+xml;base64,eA==']:
            with self.assertRaises(ValueError):
                renderer.embedded(value)

    def test_imageless_articles_omit_figures_and_still_validate_selected_images(self):
        original, images = representative()
        for omitted in ((0,), (1, 2), (0, 1, 2)):
            with self.subTest(omitted=omitted):
                c = deepcopy(original)
                selected = dict(images)
                for index in omitted:
                    article = c['articles'][index]
                    selected.pop(article['image_url'])
                    article.update(image_url='', image_alt='', caption='')
                markup = renderer.compose(c, selected)
                renderer.validate_html(markup)
                self.assertEqual(markup.count('<figure>'), 3 - len(omitted))
                for article in c['articles']:
                    self.assertIn(f'data-article-id="{article["id"]}"', markup)
                for field in ('image_alt', 'caption'):
                    invalid = deepcopy(c)
                    invalid['articles'][omitted[0]][field] = 'Orphan metadata'
                    with self.assertRaisesRegex(ValueError, 'requires a selected image'):
                        renderer.compose(invalid, selected)
                if selected:
                    url = next(iter(selected))
                    for invalid_image in ('https://external.test/image.png', renderer.data_url(b'corrupt image', 'image/png')):
                        with self.assertRaises(ValueError):
                            renderer.compose(c, {**selected, url: invalid_image})


class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = renderer.Server(('127.0.0.1', 0), 'test-private-token')
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def request(self, method, path, payload=None, auth=True, raw=None):
        headers = {'Content-Type': 'application/json'}
        if auth:
            headers['Authorization'] = 'Bearer test-private-token'
        connection = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            connection.request(method, path, body=raw if raw is not None else json.dumps(payload), headers=headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_health_auth_unknown_and_json_errors(self):
        self.assertEqual(self.request('GET', '/health', auth=False)[0], 200)
        self.assertEqual(self.request('POST', '/html', {}, auth=False)[0], 401)
        for method, route, payload in [('GET', '/other', {}), ('PUT', '/html', {}), ('TRACE', '/html', {}), ('POST', '/other', {}),
                                       ('POST', '/html', {}), ('POST', '/render', {'html': '<bad>'}),
                                       ('POST', '/render', {'html': '', 'extra': 1})]:
            self.assertEqual(self.request(method, route, payload)[0], 422)
        for raw in [b'{', b'[]', b'{"html":"x","html":"y"}', b'{"html":NaN}', b'\xff']:
            self.assertEqual(self.request('POST', '/render', raw=raw)[0], 422)

    def test_html_endpoint_and_shared_busy_lock(self):
        status, _, raw = self.request('POST', '/html', {'composition': empty_composition(), 'images': {}})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)['template_version'], renderer.VERSION)
        with renderer.WORK_LOCK:
            for path in ('/html', '/render'):
                self.assertEqual(self.request('POST', path, {})[0], 422)
            self.assertEqual(self.request('GET', '/health')[0], 200)

    def test_errors_do_not_leak_and_pdf_interface(self):
        markup = renderer.compose(empty_composition(), {})
        with patch.object(renderer, 'render', side_effect=RuntimeError('password=private-secret')):
            status, _, raw = self.request('POST', '/render', {'html': markup})
            self.assertEqual(status, 422)
            self.assertNotIn(b'private-secret', raw)
        with patch.object(renderer, 'render', return_value=(b'%PDF-test', {'pages': 2})):
            status, headers, raw = self.request('POST', '/render', {'html': markup})
            self.assertEqual(status, 200)
            self.assertEqual(headers['Content-Type'], 'application/pdf')
            self.assertEqual(json.loads(headers['X-Print-Checks']), {'pages': 2})
            self.assertEqual(raw, b'%PDF-test')

    def test_preview_mode_is_explicit_boolean_and_default_render_remains_strict(self):
        with patch.object(renderer, 'render', return_value=(b'%PDF-test', {'fits': False})) as render:
            for payload, preview in (({'html': 'saved'}, False), ({'html': 'saved', 'preview': True}, True)):
                self.assertEqual(self.request('POST', '/render', payload)[0], 200)
                render.assert_called_with('saved', preview=preview)
            render.reset_mock()
            for value in ('true', 1, None, {}):
                self.assertEqual(self.request('POST', '/render', {'html': 'saved', 'preview': value})[0], 422)
            render.assert_not_called()

    def test_token_required(self):
        with self.assertRaises(ValueError):
            renderer.Server(('127.0.0.1', 0), '')


@unittest.skipUnless(os.environ.get('CHROME_BIN'), 'CHROME_BIN required for actual browser/PDF checks')
class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.composition, cls.images = representative()
        cls.markup = renderer.compose(cls.composition, cls.images)
        cls.pdf, cls.checks = renderer.render(cls.markup)
        output = os.environ.get('PRINT_CHECK_OUTPUT')
        if output:
            import fitz
            out = Path(output)
            (out / 'runtime-classic.html').write_text(cls.markup)
            (out / 'runtime-classic.pdf').write_bytes(cls.pdf)
            (out / 'runtime-checks.json').write_text(json.dumps(cls.checks, indent=2))
            with fitz.open(stream=cls.pdf, filetype='pdf') as pdf:
                for index, side in enumerate(('front', 'back')):
                    pdf[index].get_pixmap(dpi=96).save(out / f'runtime-classic-{side}.png')

    def mutate_css(self, css):
        return self.markup.replace('</style>', css + '</style>')

    def test_cumulative_continuation_pdf_keeps_all_rows_notes_and_frozen_page_count(self):
        import fitz
        c = empty_composition()
        c.update(surveillance_format='cumulative',
                 surveillance=[{'place': f'بلد الاختبار Country{i}', 'disease': 'مرض الاختبار',
                                'figure': f'{i} حالة مشتبه بها\nوفاتان\nتاريخ التقرير: 2026-11-01'} for i in range(23)],
                 surveillance_note=('نطاق الرصد: من أول أسبوع صدرت فيه النشرة حتى 2026-11-01.\n'
                                    'https://who.test/report\n\n' * 35) + 'LASTSOURCE')
        markup = renderer.compose(c, {})
        expected_pages = markup.count('class="sheet ')
        self.assertGreater(expected_pages, 3)
        raw, checks = renderer.render(markup)
        self.assertTrue(checks['fits'], checks)
        self.assertEqual(checks['pages'], expected_pages)
        if os.environ.get('PRINT_CHECK_OUTPUT'):
            output = Path(os.environ['PRINT_CHECK_OUTPUT'])
            (output / 'surveillance-continuation.pdf').write_bytes(raw)
            (output / 'surveillance-continuation.html').write_text(markup)
        with fitz.open(stream=raw, filetype='pdf') as pdf:
            content = ''.join(page.get_text() for page in pdf)
            for i in range(23):
                self.assertIn(f'Country{i}', content)
            self.assertIn('LASTSOURCE', content)
            self.assertIn('https://who.test/report', content)
            if os.environ.get('PRINT_CHECK_OUTPUT'):
                pdf[2].get_pixmap(dpi=96).save(output / 'surveillance-first-continuation.png')
                pdf[-1].get_pixmap(dpi=96).save(output / 'surveillance-last-continuation.png')
        with patch.object(renderer, 'compose', side_effect=AssertionError('Frozen retry must not recompose')):
            _, retried = renderer.render_document(markup)
        self.assertEqual(retried['pages'], expected_pages)
        with self.assertRaisesRegex(ValueError, 'exactly two pages'):
            renderer.validate_pdf(raw)
        for mutated in (markup.replace('C-3-content', 'C-4-content'),
                        markup.replace('>3</p></footer>', '>8</p></footer>'),
                        markup.replace(renderer.VERSION, 'classic-newspaper-v2')):
            with self.subTest(mutation=mutated[-100:]), self.assertRaises(ValueError):
                renderer.render_document(mutated)

    def test_frozen_v2_illustrated_document_remains_renderable(self):
        c, images = illustrated_representative()
        legacy = renderer.compose(c, images).replace(renderer.VERSION, 'classic-newspaper-v2')
        with patch.object(renderer, 'compose', side_effect=AssertionError('Do not recompose frozen v2')):
            _, checks = renderer.render_document(legacy)
        self.assertEqual(checks['template_version'], 'classic-newspaper-v2')
        self.assertEqual(checks['pages'], 2)
        self.assertTrue(checks['fits'])

    def test_lifetime_note_above_twenty_thousand_renders_every_word(self):
        import fitz
        c = empty_composition()
        c['surveillance_note'] = 'Saved report. ' * 1500 + '\nhttps://who.test/LASTSOURCE'
        self.assertGreater(len(c['surveillance_note']), 20000)
        markup = renderer.compose(c, {})
        raw, checks = renderer.render(markup)
        self.assertTrue(checks['fits'], checks)
        self.assertEqual(checks['pages'], markup.count('class="sheet '))
        with fitz.open(stream=raw, filetype='pdf') as pdf:
            content = ''.join(page.get_text() for page in pdf)
        self.assertEqual(content.count('Saved'), 1500)
        # PDF extraction may separate punctuation at bidi-run/page boundaries.
        self.assertEqual(len(re.findall(r'\breport\b', content)), 1500)
        self.assertIn('https://who.test/LASTSOURCE', content)

    def test_approved_title_prints_exactly(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ['CHROME_BIN'])
            try:
                context = browser.new_context(java_script_enabled=False, service_workers='block')
                context.route('**/*', lambda route: route.abort())
                page = context.new_page()
                page.emulate_media(media='print')
                self.assertEqual(self.composition['title'], 'النشرة الوبائية الأسبوعية')
                for title in (self.composition['title'], 'صحة <خبر> & WHO'):
                    with self.subTest(title=title):
                        c = empty_composition()
                        c['title'] = title
                        page.set_content(renderer.compose(c, {}))
                        page.evaluate('async () => { await document.fonts.ready; await Promise.all([...document.images].map(i => i.decode())); }')
                        heading = page.locator('.masthead h1')
                        self.assertEqual(heading.text_content(), title)
                        self.assertTrue(heading.is_visible())
                        self.assertEqual(heading.locator('خبر').count(), 0)
                        self.assertEqual(heading.evaluate('e => getComputedStyle(e).fontSize'), '36px')
                        self.assertEqual(page.evaluate(renderer.GEOMETRY)['errors'], [])
            finally:
                browser.close()

    def test_overlong_approved_title_rejected(self):
        c = deepcopy(self.composition)
        c['title'] = 'النشرة الوبائية الأسبوعية ' * 100
        with self.assertRaisesRegex(ValueError, 'overflow|Overlapping|safe area'):
            renderer.render(renderer.compose(c, self.images))

    def test_overflow_preview_renders_actual_pdf_but_final_stays_strict(self):
        c = deepcopy(self.composition)
        c['opening'] = 'الصحة العامة WHO 2026 نص طويل يحتاج اختصارًا تحريريًا. ' * 100
        markup = renderer.compose(c, self.images)
        raw, checks = renderer.render(markup, preview=True)
        self.assertTrue(raw.startswith(b'%PDF-'))
        self.assertFalse(checks['fits'])
        self.assertTrue(any('overflow' in error for error in checks['layout_errors']))
        import fitz
        with fitz.open(stream=raw, filetype='pdf') as pdf:
            self.assertEqual(len(pdf), checks['pages'])
            self.assertTrue(all(page.get_text().strip() for page in pdf))
        with self.assertRaisesRegex(ValueError, 'overflow|Overlapping|safe area'):
            renderer.render(markup)

    def test_preview_keeps_non_layout_validation_and_reports_pdf_pagination(self):
        for css, expected in (('.opening { transform: scale(.5); }', 'shrinking'),
                              ('.sheet { width: 280mm; }', 'paper dimensions'),
                              ('.copy p { font-size: 8pt; }', '13pt')):
            with self.subTest(css=css), self.assertRaisesRegex(ValueError, expected):
                renderer.render(self.mutate_css(css), preview=True)
        import fitz
        with fitz.open(stream=self.pdf, filetype='pdf') as pdf:
            # Duplicate an existing text/font-bearing page, preserving all other PDF checks.
            pdf.fullcopy_page(0)
            checks = renderer.validate_pdf(pdf.tobytes(), preview=True)
            self.assertFalse(checks['fits'])
            self.assertEqual(checks['pages'], 3)
            self.assertIn('PDF must contain exactly two pages', checks['layout_errors'])

    def test_representative_pdf_and_frozen_retry(self):
        self.assertTrue(self.checks['fits'])
        self.assertEqual(self.checks['layout_errors'], [])
        self.assertEqual(self.checks['pages'], 2)
        self.assertEqual(self.checks['paper_mm'], [279, 432])
        self.assertTrue(self.checks['fonts_embedded'])
        self.assertEqual(len(self.checks['images']), 4)
        self.assertTrue(all(image['dpi'] >= 150 for image in self.checks['images']))
        # A frozen render must not read current local fonts, logo or template.
        with patch.object(renderer.Path, 'read_bytes', side_effect=AssertionError('live asset access')), \
             patch.object(renderer.Path, 'read_text', side_effect=AssertionError('live template access')):
            pdf, checks = renderer.render_document(self.markup)
        self.assertEqual(checks, self.checks)
        import fitz
        with fitz.open(stream=self.pdf, filetype='pdf') as first, fitz.open(stream=pdf, filetype='pdf') as retry:
            self.assertEqual([p.get_text() for p in first], [p.get_text() for p in retry])

    def test_blank_composition(self):
        pdf, checks = renderer.render(renderer.compose(empty_composition(), {}))
        self.assertTrue(pdf.startswith(b'%PDF'))
        self.assertEqual(checks['pages'], 2)

    def test_nine_photos_mixed_and_short_content_sized_spacing(self):
        from playwright.sync_api import sync_playwright
        measurements = {}
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ['CHROME_BIN'])
            try:
                context = browser.new_context(java_script_enabled=False, service_workers='block')
                context.route('**/*', lambda route: route.abort())
                page = context.new_page()
                page.emulate_media(media='print')
                for sample in ('full-nine', 'mixed', 'short'):
                    with self.subTest(sample=sample):
                        c, images = illustrated_representative()
                        if sample == 'mixed':
                            for item in (c['articles'][0], c['highlights'][1], c['highlights'][4], c['knowledge']['study']):
                                images.pop(item['image_url'])
                                item.update(image_url='', image_alt='', caption='')
                        if sample == 'short':
                            # Deliberately tiny synthetic spacing regression, not editorial proof.
                            for item in [*c['articles'], *c['highlights'], *c['knowledge'].values()]:
                                item['body'] = 'نص قصير.'
                            c['opening'] = 'نص قصير.'
                        markup = renderer.compose(c, images)
                        raw, checks = renderer.render(markup)
                        self.assertEqual(checks['pages'], 2)
                        self.assertTrue(checks['fits'])
                        self.assertEqual(len(checks['images']), 6 if sample == 'mixed' else 10)
                        page.set_content(markup)
                        page.evaluate('async () => { await document.fonts.ready; await Promise.all([...document.images].map(i => i.decode())); }')
                        bounds = page.evaluate('''() => {
                          const mm=96/25.4, box=s=>document.querySelector(s).getBoundingClientRect();
                          const lead=box('.lead'), news=box('.headlines'), main=box('.back-main'), support=box('.back-support'), knowledge=box('.knowledge'), footer=box('.back .footer');
                          return {lead_mm:lead.height/mm, reports_mm:Math.max(main.bottom,support.bottom)/mm-Math.min(main.top,support.top)/mm,
                            lead_news_gap_mm:(news.top-lead.bottom)/mm,
                            reports_knowledge_gap_mm:(knowledge.top-Math.max(main.bottom,support.bottom))/mm,
                            knowledge_footer_gap_mm:(footer.top-knowledge.bottom)/mm,
                            report_photo_cap:getComputedStyle(document.querySelector('.back-main .photo')).maxHeight,
                            brief_image_mm:[...document.querySelectorAll('.brief .photo,.study .photo')].map(e=>{const r=e.getBoundingClientRect();return [r.width/mm,r.height/mm];})};
                        }''')
                        measurements[sample] = bounds
                        self.assertAlmostEqual(bounds['lead_news_gap_mm'], 3, delta=.15)
                        self.assertAlmostEqual(bounds['reports_knowledge_gap_mm'], 6, delta=.15)
                        self.assertGreater(bounds['knowledge_footer_gap_mm'], 0)
                        self.assertAlmostEqual(float(bounds['report_photo_cap'].removesuffix('px')) * 25.4 / 96,
                                               75 if sample == 'mixed' else 50, delta=.1)
                        self.assertLess(bounds['lead_mm'], 96)
                        if sample == 'short':
                            self.assertLess(bounds['reports_mm'], 162)
                        for width, height in bounds['brief_image_mm']:
                            self.assertGreater(width, 65)
                            self.assertGreater(height, 30)
                            self.assertLessEqual(height, 44.1)
                        if os.environ.get('PRINT_CHECK_OUTPUT'):
                            out = Path(os.environ['PRINT_CHECK_OUTPUT'])
                            (out / f'{sample}.html').write_text(markup)
                            (out / f'{sample}.pdf').write_bytes(raw)
                if os.environ.get('PRINT_CHECK_OUTPUT'):
                    (Path(os.environ['PRINT_CHECK_OUTPUT']) / 'spacing.json').write_text(json.dumps(measurements, indent=2))
            finally:
                browser.close()

    @unittest.skipUnless(os.environ.get('PRINT_CURRENT_FIXTURE'), 'Optional exact current-edition fixture')
    def test_exact_current_edition_with_all_selected_images(self):
        fixture = json.loads(Path(os.environ['PRINT_CURRENT_FIXTURE']).read_text())
        original = deepcopy(fixture)
        markup = renderer.compose(fixture['composition'], fixture['images'])
        raw, checks = renderer.render(markup)
        self.assertEqual(fixture, original)
        self.assertTrue(raw.startswith(b'%PDF'))
        self.assertTrue(checks['fits'])
        self.assertEqual(checks['layout_errors'], [])
        self.assertEqual(checks['pages'], 2)
        composition = fixture['composition']
        selected = [*composition['articles'], *composition['highlights'], composition['knowledge']['study']]
        self.assertEqual(len(checks['images']), 1 + sum(bool(item.get('image_url')) for item in selected))

    def test_v1_frozen_geometry_retry_retains_version_and_image_limit(self):
        # Freeze the deployed v1 rules over the same full legacy 3/2-field copy.
        legacy = self.markup.replace(renderer.VERSION, 'classic-newspaper-v1')
        legacy = legacy.replace('</style>', '''
          .front { grid-template-rows:44mm 9mm 19mm 96mm 213mm 8mm; align-content:normal; }
          .back { grid-template-rows:18mm 162mm 198mm 8mm; align-content:normal; align-items:normal; }
          .lead { grid-template-rows:auto 1fr; row-gap:4mm; align-items:normal; }
          .photo { width:100%; max-width:none; max-height:none; margin-inline:0; }
          .lead .photo,.back-main .photo,.back-support .photo { max-height:none; }
          .headlines { grid-template-rows:10mm 1.06fr 1fr; row-gap:3mm; align-items:normal; }
          .back-main,.back-support { display:block; }
          .back-main figure,.back-support figure { width:calc((100% - 5mm)/2); float:right; margin:0 0 3mm 5mm; }
          .back-main figure { width:40%; }
          .knowledge { grid-template-rows:10mm auto 1fr; align-items:normal; }
          .knowledge-item.study,.knowledge-item.medical { grid-column:auto; grid-row:auto; }
          .knowledge-item.seasonal { grid-column:1/3; grid-row:auto; column-count:2; column-gap:6mm; }
          .knowledge-item.seasonal h3 { column-span:all; }
          .knowledge-item.history { grid-column:3; grid-row:auto; }
          .footer { position:static; grid-column:1/-1; inset-inline:auto; bottom:auto; height:auto; }
        </style>''')
        self.assertEqual(renderer.validate_html(legacy), 'classic-newspaper-v1')
        with patch.object(renderer.Path, 'read_bytes', side_effect=AssertionError('live asset access')), \
             patch.object(renderer.Path, 'read_text', side_effect=AssertionError('live template access')):
            raw, checks = renderer.render_document(legacy)
        self.assertEqual(checks['template_version'], 'classic-newspaper-v1')
        self.assertEqual(checks['pages'], 2)
        self.assertTrue(checks['fits'])
        figure = re.search(r'<figure>.*?</figure>', legacy).group()
        # v1 never acquires the v2 ten-image allowance.
        extra = legacy.replace('</article>', figure + '</article>', 1)
        with self.assertRaisesRegex(ValueError, 'Invalid print images'):
            renderer.render(extra, preview=True)

    def test_added_image_dpi_and_v2_placement_limit_remain_strict(self):
        from PIL import Image
        low = BytesIO()
        Image.new('RGB', (16, 9), 'white').save(low, 'PNG')
        for position in ('brief', 'study'):
            with self.subTest(position=position):
                c, images = illustrated_representative()
                item = c['highlights'][0] if position == 'brief' else c['knowledge']['study']
                images[item['image_url']] = renderer.data_url(low.getvalue(), 'image/png')
                with self.assertRaisesRegex(ValueError, '150 DPI'):
                    renderer.render(renderer.compose(c, images), preview=True)
        c, images = illustrated_representative()
        markup = renderer.compose(c, images)
        figure = re.search(r'<figure>.*?</figure>', markup).group()
        with self.assertRaisesRegex(ValueError, 'Invalid print images'):
            renderer.render(markup.replace('</article>', figure + '</article>', 1), preview=True)

    def test_mixed_and_fully_imageless_articles_fit_with_full_width_two_column_lead(self):
        from playwright.sync_api import sync_playwright
        import fitz
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ['CHROME_BIN'])
            try:
                context = browser.new_context(java_script_enabled=False, service_workers='block')
                context.route('**/*', lambda route: route.abort())
                page = context.new_page()
                page.emulate_media(media='print')
                for omitted in ((0,), (1, 2), (0, 1, 2)):
                    with self.subTest(omitted=omitted):
                        c, images = deepcopy(self.composition), dict(self.images)
                        for index in omitted:
                            article = c['articles'][index]
                            images.pop(article['image_url'])
                            article.update(image_url='', image_alt='', caption='')
                        markup = renderer.compose(c, images)
                        page.set_content(markup)
                        page.evaluate('async () => { await document.fonts.ready; await Promise.all([...document.images].map(i => i.decode())); }')
                        copy = page.locator('.lead .copy')
                        style = copy.evaluate('e => { const s = getComputedStyle(e); return [s.gridColumnStart, s.gridColumnEnd, s.columnCount]; }')
                        self.assertEqual(style, ['1', '-1', '2'] if 0 in omitted else ['3', 'span 4', '2'])
                        if 0 in omitted:
                            self.assertAlmostEqual(copy.bounding_box()['width'], page.locator('.lead').bounding_box()['width'], delta=1)
                        self.assertEqual(page.locator('article figure').count(), 3 - len(omitted))
                        self.assertEqual(page.evaluate(renderer.GEOMETRY)['errors'], [])
                        raw, checks = renderer.render(markup)
                        self.assertTrue(checks['fits'])
                        self.assertEqual(checks['layout_errors'], [])
                        self.assertEqual(checks['pages'], 2)
                        self.assertEqual(checks['paper_mm'], [279, 432])
                        self.assertEqual(len(checks['images']), 4 - len(omitted))
                        with fitz.open(stream=raw, filetype='pdf') as pdf:
                            self.assertEqual(len(pdf), 2)
                            self.assertTrue(all(side.get_text().strip() for side in pdf))
            finally:
                browser.close()

    def test_actual_http_pdf_roundtrip(self):
        server = renderer.Server(('127.0.0.1', 0), 'local-print-check')
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = HTTPConnection('127.0.0.1', server.server_port, timeout=75)
            connection.request('POST', '/render', json.dumps({'html': self.markup}),
                               {'Content-Type': 'application/json', 'Authorization': 'Bearer local-print-check'})
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.getheader('Content-Type'), 'application/pdf')
            self.assertEqual(json.loads(response.getheader('X-Print-Checks')), self.checks)
            self.assertTrue(response.read().startswith(b'%PDF'))
            connection.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_overfull_opening_headline_body_and_table(self):
        for section in ('opening', 'headline', 'body', 'table', 'brief', 'study'):
            with self.subTest(section=section):
                c = deepcopy(self.composition)
                long = 'الصحة العامة WHO 2026 نص طويل يحتاج اختصارًا تحريريًا. ' * 100
                if section == 'opening':
                    c['opening'] = long
                elif section == 'table':
                    c['surveillance'][0]['figure'] = long * 3
                elif section == 'brief':
                    c['highlights'][0]['body'] = long
                elif section == 'study':
                    c['knowledge']['study']['body'] = long
                else:
                    c['articles'][0][section] = long
                with self.assertRaisesRegex(ValueError, 'overflow|Overlapping|safe area'):
                    renderer.render(renderer.compose(c, self.images))

    def test_overlap_safe_area_clipping_shrinking_and_pagination(self):
        mutations = [('.back-support { position: relative; right: -100mm; }', 'Overlapping|safe area|overflow'),
                     ('.front { padding-left: 0; }', 'safe area|overflow'),
                     ('.opening { overflow: hidden; height: 1mm; }', 'Clipping|overflow'),
                     ('.opening { transform: scale(.5); }', 'shrinking'),
                     ('.copy p { font-size: 8pt; }', '13pt'),
                     ('.opening p { opacity: 0; }', 'hidden'),
                     ('.knowledge { grid-template-columns: repeat(6,1fr); }', 'Three-column|overflow'),
                     ('.sheet { width: 280mm; }', 'paper dimensions'),
                     ('@page { size: 279mm 216mm; }', 'exactly two pages|paper dimensions')]
        for css, expected in mutations:
            with self.subTest(css=css):
                with self.assertRaisesRegex(ValueError, expected):
                    renderer.render(self.mutate_css(css))

    def test_asset_failures_low_dpi_and_fallback_fonts(self):
        for prefix in ('data:font/ttf;base64,', 'data:font/woff2;base64,'):
            with self.subTest(font=prefix):
                markup = re_corrupt_font(self.markup, prefix)
                with self.assertRaisesRegex(ValueError, 'font/image'):
                    renderer.render(markup)
        from PIL import Image
        image = BytesIO()
        Image.new('RGB', (16, 9), 'white').save(image, 'PNG')
        low = dict(self.images)
        low[self.composition['articles'][0]['image_url']] = renderer.data_url(image.getvalue(), 'image/png')
        with self.assertRaisesRegex(ValueError, '150 DPI'):
            renderer.render(renderer.compose(self.composition, low))
        with self.assertRaisesRegex(ValueError, 'fallback font'):
            short = empty_composition()
            short['opening'] = 'نص قصير.'
            markup = renderer.compose(short, {}).replace('</style>', '.opening p { font-family: serif; }</style>')
            renderer.render(markup)

    def test_invalid_slot_and_page_numbers(self):
        for old, new in [('data-slot="B-study"', 'data-slot="B-missing"'),
                         ('aria-label="الصفحة 1">1', 'aria-label="الصفحة 1">3')]:
            with self.assertRaises(ValueError):
                renderer.render(self.markup.replace(old, new))

    def test_hard_timeout(self):
        with patch.object(renderer, 'RENDER_TIMEOUT', .001):
            with self.assertRaisesRegex(ValueError, 'timed out'):
                renderer.render(self.markup)

    def test_pdf_mutations(self):
        import fitz
        for kind in ('page', 'link', 'annotation', 'attachment'):
            with self.subTest(kind=kind), fitz.open(stream=self.pdf, filetype='pdf') as pdf:
                if kind == 'page':
                    pdf.new_page()
                elif kind == 'link':
                    pdf[0].insert_link({'kind': fitz.LINK_URI, 'from': fitz.Rect(50, 50, 100, 100), 'uri': 'https://example.invalid'})
                elif kind == 'annotation':
                    pdf[0].add_text_annot((50, 50), 'note')
                else:
                    pdf.embfile_add('extra', b'attachment')
                with self.assertRaises(ValueError):
                    renderer.validate_pdf(pdf.tobytes())


def re_corrupt_font(markup, prefix):
    import re
    return re.sub(re.escape(prefix) + r'[A-Za-z0-9+/=]+', prefix + base64.b64encode(b'not a font').decode(), markup, count=1)


if __name__ == '__main__':
    unittest.main()
