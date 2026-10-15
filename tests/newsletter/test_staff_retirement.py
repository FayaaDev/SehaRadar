import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from newsletter.app import app


class StaffRetirementTests(unittest.TestCase):
    def test_retired_paths_and_methods_never_authenticate_or_read_storage(self):
        with TestClient(app) as client, patch('newsletter.app.connect', side_effect=AssertionError('Retired route read storage')):
            for path in ('/api/staff/weekly', '/api/staff/weekly/', '/api/staff/weekly/data?page=1'):
                for method in ('GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'HEAD'):
                    response = client.request(method, path)
                    self.assertEqual(response.status_code, 410)
                    self.assertEqual(response.headers['cache-control'], 'private, no-store')
