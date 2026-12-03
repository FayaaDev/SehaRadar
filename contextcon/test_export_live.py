from datetime import datetime, timezone
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx

from export_live import export


class ExportTests(unittest.TestCase):
    def test_requires_matching_public_post_and_public_source_link(self):
        ghost_id = "a" * 24
        now = datetime(2026, 11, 8, tzinfo=timezone.utc)
        row = {
            "ghost_id": ghost_id, "source_url": "https://example.org/report?private_query=discard",
            "captured_at": now, "model": "jev-1.13.0", "policy": "source-editorial-v1",
            "completed_at": now, "health_confidence": 0.94, "drafted_at": now, "delivered_at": now,
        }
        post = {
            "id": ghost_id, "title": "Test article", "url": "https://seharadar.com/news-story/",
            "status": "published", "published_at": now.isoformat(),
        }
        origin = urlsplit("https://seharadar.com")
        with patch("export_live.publication.request", return_value=[post]) as ghost:
            for citation, status, success in (
                ("https://example.org/report?ref=seharadar.com", 200, True),
                ("https://example.org/other", 200, False),
                ("https://example.org/report", 404, False),
            ):
                with self.subTest(citation=citation, status=status):
                    transport = httpx.MockTransport(lambda request: httpx.Response(
                        status, text=f'<a href="{citation}">Cited source</a>'))
                    with httpx.Client(transport=transport) as client:
                        if success:
                            result = export(client, [row], origin, 1)
                            self.assertEqual("https://example.org/report", result[0]["source"])
                            self.assertNotIn(ghost_id, str(result))
                        else:
                            with self.assertRaisesRegex(ValueError, "Found 0"):
                                export(client, [row], origin, 1)
            self.assertIn("status:published", ghost.call_args.kwargs["params"]["filter"])
