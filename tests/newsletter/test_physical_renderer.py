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


class CompositionTests(unittest.TestCase):
    def test_empty_slots_and_embedded_identity(self):
        markup = renderer.compose(empty_composition(), {})
        renderer.validate_html(markup)
        self.assertIn('data:image/png;base64,', markup)
        self.assertIn('data:font/ttf;base64,', markup)
        self.assertIn('data:font/woff2;base64,', markup)
        self.assertIn('data-slot="F-lead"></article>', markup)
        self.assertIn('data-slot="B-study"></section>', markup)
        self.assertNotIn('data-article-id=', markup)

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
        for section in ('opening', 'headline', 'body', 'table'):
            with self.subTest(section=section):
                c = deepcopy(self.composition)
                long = 'الصحة العامة WHO 2026 نص طويل يحتاج اختصارًا تحريريًا. ' * 100
                if section == 'opening':
                    c['opening'] = long
                elif section == 'table':
                    c['surveillance'][0]['figure'] = long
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
