import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from defusedxml.common import DTDForbidden

from feeds import opml_rows, parse, public_address, safe_url
from server import Reader

FEED = b"""<rss version="2.0"><channel><title>Weekly</title>
 <item><title>One</title><guid>first</guid><link>https://example.org/one</link>
 <description><![CDATA[<p>Some text.</p><script>invisible()</script>]]></description></item>
 </channel></rss>"""
OPML = """<opml version="2.0"><body>
 <outline text="Tech"><outline text="Weekly" xmlUrl="https://example.org/rss"/></outline>
 <outline text="Daily"><outline text="Weekly" xmlUrl="https://example.org/rss"/></outline>
 <outline text="Invalid" xmlUrl="file:///tmp/feed"/>
 </body></opml>"""


class FeedTests(unittest.TestCase):
    def test_rss_body_is_plain_text(self):
        title, articles = parse(FEED, 'https://example.org/rss')
        self.assertEqual(title, 'Weekly')
        self.assertEqual(articles[0][3], 'Some text.')

    def test_atom_relative_link(self):
        _, articles = parse(b'''<feed xmlns="http://www.w3.org/2005/Atom">
            <entry xml:base="https://example.org/archive/"><id>1</id><title>Example</title>
            <link rel="self" href="entry.xml"/><link href="article"/>
            <summary type="html">&lt;p&gt;Hello&lt;/p&gt;</summary></entry></feed>''',
            'https://example.org/feed')
        self.assertEqual(articles[0][2:4], ('https://example.org/archive/article', 'Hello'))

    def test_xml_and_private_destinations_are_rejected(self):
        with self.assertRaises(DTDForbidden):
            opml_rows('<!DOCTYPE opml><opml><body/></opml>')
        self.assertEqual(safe_url('https://user:pass@example.org/'), '')
        with self.assertRaises(ValueError):
            public_address('127.0.0.1', 80)


class ReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.reader = Reader(Path(temp.name) / 'reader.sqlite3')

    def test_opml_preview_reimport_and_export(self):
        rows, count = self.reader.preview(OPML)
        self.assertEqual(count, {'new': 1, 'existing': 0, 'folders': 2, 'skipped': 1})
        self.assertEqual(self.reader.store_feeds(rows), 1)
        self.assertEqual(self.reader.store_feeds(rows), 0)
        exported, skipped = opml_rows(self.reader.export())
        self.assertEqual(skipped, 0)
        self.assertEqual({row['folder'] for row in exported}, {'Tech', 'Daily'})

    def test_state_updates_repeat_safely_after_concurrency_and_refresh(self):
        rows, _ = self.reader.preview(OPML)
        self.reader.store_feeds(rows)
        with patch('server.fetch', return_value=(FEED, 'https://example.org/rss', 'v1', '')):
            self.reader.refresh()
        article = self.reader.state()['articles'][0]['id']
        self.reader.mutate([
            {'id': 'read-1', 'article': article, 'field': 'read', 'value': True},
            {'id': 'save-2', 'article': article, 'field': 'saved', 'value': True},
        ])
        self.reader.mutate([{'id': 'read-3', 'article': article, 'field': 'read', 'value': False}])
        self.reader.mutate([{'id': 'read-1', 'article': article, 'field': 'read', 'value': True}])
        with patch('server.fetch', return_value=(FEED, 'https://example.org/rss', 'v2', '')):
            self.reader.refresh()
        state = self.reader.state()['articles'][0]
        self.assertEqual((state['id'], state['read'], state['saved']), (article, 0, 1))

    def test_session_revocation(self):
        session = self.reader.session()
        self.assertTrue(self.reader.authorized(session))
        self.reader.logout(session)
        self.assertFalse(self.reader.authorized(session))


if __name__ == '__main__':
    unittest.main()
