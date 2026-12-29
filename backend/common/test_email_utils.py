from django.test import SimpleTestCase, override_settings

from common.email_utils import reply_to_list, sender_header, wrap_html


class EmailUtilsTests(SimpleTestCase):
    @override_settings(EMAIL_REPLY_TO='', DEFAULT_FROM_EMAIL='soetimetable@gmail.com', EMAIL_HOST_USER='soetimetable@gmail.com')
    def test_sender_header_adds_display_name(self):
        self.assertEqual(sender_header(), 'BBD Smart Scheduler <soetimetable@gmail.com>')
        self.assertEqual(reply_to_list(), ['soetimetable@gmail.com'])

    @override_settings(EMAIL_REPLY_TO='', DEFAULT_FROM_EMAIL='Custom Sender <sender@example.com>', EMAIL_HOST_USER='smtp@example.com')
    def test_sender_header_preserves_existing_display_name(self):
        self.assertEqual(sender_header(), 'Custom Sender <sender@example.com>')
        self.assertEqual(reply_to_list(), ['sender@example.com'])

    @override_settings(EMAIL_REPLY_TO='soetimetable@gmail.com', DEFAULT_FROM_EMAIL='BBD Smart Scheduler <timetable@elyqon.online>')
    def test_reply_to_uses_explicit_email_reply_to(self):
        self.assertEqual(reply_to_list(), ['soetimetable@gmail.com'])

    def test_wrap_html_produces_valid_document_and_escapes_title(self):
        html = wrap_html('<p>Hello</p>', 'Timetable <v1>')
        self.assertTrue(html.startswith('<!DOCTYPE html><html lang="en">'))
        self.assertIn('<title>Timetable &lt;v1&gt;</title>', html)
        self.assertIn('<body ', html)
        self.assertIn('<p>Hello</p>', html)
        self.assertIn('Babu Banarasi Das University', html)
        self.assertTrue(html.endswith('</body></html>'))
