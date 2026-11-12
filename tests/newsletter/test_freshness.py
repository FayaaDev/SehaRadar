"""Calendar-day freshness; missing dates use the newsroom calendar date."""
import os
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

from newsletter.services import ServiceError, SourceFreshnessError, require_fresh_source, source_max_age_days


class FreshnessTests(unittest.TestCase):
    def test_default_inclusive_cutoff_missing_future_and_stale(self):
        with patch.dict(os.environ, {}, clear=True), patch("newsletter.digest.local_today", return_value=date(2026, 10, 16)):
            self.assertEqual(source_max_age_days(), 7)
            for day in (date(2026, 10, 16), date(2026, 10, 10), date(2026, 10, 9)):
                self.assertEqual(require_fresh_source(day), day)
            self.assertEqual(require_fresh_source(None), date(2026, 10, 16))
            for day, reason in ((date(2026, 10, 8), "stale"), (date(2026, 10, 17), "future")):
                with self.subTest(day=day), self.assertRaises(SourceFreshnessError) as error:
                    require_fresh_source(day)
                self.assertEqual(error.exception.reason, reason)
                self.assertIn(reason, str(error.exception))

    def test_configured_window_and_invalid_configuration(self):
        with patch("newsletter.digest.local_today", return_value=date(2026, 10, 16)):
            with patch.dict(os.environ, {"SOURCE_MAX_AGE_DAYS": "2"}):
                require_fresh_source(date(2026, 10, 14))
                with self.assertRaises(SourceFreshnessError):
                    require_fresh_source(date(2026, 10, 13))
            for value in ("0", "-1", "7.5", "nan", "", "invalid"):
                with self.subTest(value=value), patch.dict(os.environ, {"SOURCE_MAX_AGE_DAYS": value}):
                    with self.assertRaisesRegex(ServiceError, "positive integer"):
                        require_fresh_source(date(2026, 10, 16))

    def test_newsroom_midnight_changes_calendar_age_not_elapsed_hours(self):
        instant = datetime(2026, 10, 15, 21, 0, tzinfo=timezone.utc)
        with patch.dict(os.environ, {"SOURCE_MAX_AGE_DAYS": "7", "EPINEWS_TIMEZONE": "Asia/Riyadh"}), \
                patch("newsletter.digest.datetime") as clock:
            clock.now.side_effect = lambda zone: instant.astimezone(zone)
            require_fresh_source(date(2026, 10, 9))
            with self.assertRaises(SourceFreshnessError):
                require_fresh_source(date(2026, 10, 8))
            with patch.dict(os.environ, {"EPINEWS_TIMEZONE": "UTC"}):
                require_fresh_source(date(2026, 10, 8))
                with self.assertRaises(SourceFreshnessError) as error:
                    require_fresh_source(date(2026, 10, 16))
                self.assertEqual(error.exception.reason, "future")
