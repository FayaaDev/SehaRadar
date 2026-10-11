"""Dependency-free contract checks for bounded digest/assessment examples."""
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock

from newsletter.preferences import preference_examples, preference_tier


class PreferenceExampleTests(unittest.TestCase):
    def test_newest_balanced_omissions_and_utf8_budget(self):
        cutoff = datetime(2026, 10, 11, tzinfo=timezone.utc)
        rows = [{"id": i, "story_id": i, "label": "ignore" if i < 3 else "like",
                 "snapshot": {"headline": "خبر", "body": "ص" * 100}, "created_at": cutoff}
                for i in range(8, 0, -1)]
        db = Mock()
        db.execute.return_value.fetchall.return_value = rows
        result = preference_examples(db, cutoff=cutoff, exclude_story_ids=(99,), limit=4)
        self.assertEqual([e["event_id"] for e in result["examples"]], [8, 2, 7, 1])
        self.assertEqual(result["omitted"], 4)
        self.assertEqual(db.execute.call_args.args[1], (cutoff, [99]))
        limited = preference_examples(db, cutoff=cutoff, byte_budget=800)
        self.assertLessEqual(len(json.dumps(limited, ensure_ascii=False).encode()), 800)
        self.assertGreater(limited["omitted"], 0)
        self.assertEqual(preference_examples(db, cutoff=cutoff, limit=0)["omitted"], 8)

    def test_neutral_and_uncertain_tiers(self):
        self.assertEqual(preference_tier(None), 1)
        for choice, confidence, expected in (("favour", 0.7, 0), ("favour", 0.699, 1),
                                             ("neutral", 1, 1), ("downrank", 0.7, 2),
                                             ("downrank", 0.699, 1)):
            self.assertEqual(preference_tier({"choice": choice, "confidence": confidence}), expected)


if __name__ == "__main__":
    unittest.main()
