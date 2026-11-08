"""Manual digital issues retain the existing digital-to-print copy contract."""
import unittest

from fastapi import HTTPException

from newsletter import digest, physical


class ManualPrintTests(unittest.TestCase):
    def test_native_article_section_preserves_copy_links_and_order(self):
        articles = ('<h2>جميع أخبار الأسبوع</h2><h3><a href="https://who.test/two">الثاني</a></h3>'
                    '<p>نص محرر.</p><figure><img src="https://who.test/photo.png"></figure>'
                    '<h3>الأول</h3><p>المصدر: <a href="https://who.test/one">WHO</a></p>')
        markup = '<p>افتتاحية محررة.</p>' + articles + '<h2>معلومة طبية</h2><p>فقرة مساندة.</p>'
        row = {"selection_inputs": {"weekly_editor": {"state": "converted"}}}
        self.assertEqual(physical.digital_article_section(row, markup), articles)
        self.assertEqual(list(physical.Headings(articles, 3).blocks())[0][0],
                         '<h3><a href="https://who.test/two">الثاني</a></h3>')
        outside = markup.replace(physical.digital_article_section(row, markup), '')
        self.assertIn('افتتاحية محررة.', outside)
        self.assertIn('فقرة مساندة.', outside)

    def test_manual_sections_require_unambiguous_original_heading(self):
        row = {"selection_inputs": {"weekly_editor": {"state": "pending"}}}
        for markup in ('<h2>عنوان مختلف</h2><h3>خبر</h3>',
                       '<h2>جميع أخبار الأسبوع</h2><p>نص</p><h2>جميع أخبار الأسبوع</h2>'):
            with self.subTest(markup=markup), self.assertRaises(HTTPException) as caught:
                physical.digital_article_section(row, markup)
            self.assertEqual(caught.exception.status_code, 422)

    def test_automatic_and_partial_markers_keep_existing_strict_contract(self):
        section = digest.SECTION_BEGIN + '<h2>جميع أخبار الأسبوع</h2>' + digest.SECTION_END
        for inputs in ({}, {"weekly_editor": {"state": "converted"}}):
            row = {"selection_inputs": inputs}
            self.assertEqual(physical.digital_article_section(row, '<p>Intro</p>' + section), section)
            with self.assertRaises(digest.GhostError):
                physical.digital_article_section(row, digest.SECTION_BEGIN + '<h2>جميع أخبار الأسبوع</h2>')
        with self.assertRaises(digest.GhostError):
            physical.digital_article_section({"selection_inputs": {}}, '<h2>جميع أخبار الأسبوع</h2>')
