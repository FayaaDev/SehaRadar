"""Offline safety check; does not establish live calibration quality."""
from contextlib import redirect_stdout
from io import StringIO
import unittest
from unittest.mock import MagicMock, patch

import check_assessment_live as live


class LiveCalibrationCheckTests(unittest.TestCase):
    def test_historical_labels_cannot_calibrate_new_draftability_gate(self):
        with patch.object(live, "saved_inputs") as saved, patch.object(live.a, "assess") as assess, redirect_stdout(StringIO()):
            self.assertEqual(live.run(), 1)
            saved.assert_not_called()
            assess.assert_not_called()

    @patch.object(live.a, "RUBRIC_VERSION", "health-v3")
    def test_read_only_freeze_identity_and_safe_live_failure(self):
        rows = [{"story": {"id": sid, "job_id": jid, "headline": "Saved brief",
                           "body": "Saved body", "column_id": "health",
                           "created_at": "2026-10-08T12:00:00+00:00"},
                 "job": {"id": jid, "raw_content": "Saved evidence", "source_title": name,
                         "source_url": "https://example.com/article", "captured_at": "2026-10-08T11:00:00+00:00"}}
                for sid, (jid, name, _) in live.SAMPLES.items()]
        db = MagicMock()
        db.transaction.return_value.__enter__.return_value = db
        db.execute.return_value.fetchall.return_value = rows
        with patch.object(live, "connect") as connect:
            connect.return_value.__enter__.return_value = db
            frozen = live.saved_inputs()
            self.assertEqual(db.execute.call_args_list[0].args,
                             ("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY",))
            self.assertEqual(db.execute.call_count, 2)
            self.assertTrue(db.execute.call_args_list[1].args[0].lstrip().startswith("SELECT"))
            self.assertTrue(all(s["context"]["coverage_status"] == "unknown"
                                and not s["context"]["stories"] for s in frozen.values()))
            self.assertIsNone(frozen[3]["brief"]["revision"])
            rows[0]["job"]["id"] = 999
            with self.assertRaises(ValueError):
                live.saved_inputs()
        output = StringIO()
        with patch.dict("os.environ", {"TYPESAFE_API_KEY": "SECRET",
                                       "TYPESAFE_MODEL": live.a.DEFAULT_MODEL}), \
                patch.object(live, "saved_inputs", return_value=frozen), \
                patch.object(live.a, "assess", side_effect=RuntimeError("SECRET provider payload")) as assess, \
                redirect_stdout(output):
            self.assertEqual(live.run(), 1)
        self.assertEqual(assess.call_count, 4)
        self.assertNotIn("SECRET", output.getvalue())
        self.assertNotIn("Saved evidence", output.getvalue())
        self.assertIn('"actual": null', output.getvalue())
        for mismatch in (False, True):
            results = [{"fidelity": {"choice": "supported" if mismatch else expected}}
                       for _, _, expected in live.SAMPLES.values()]
            with patch.dict("os.environ", {"TYPESAFE_API_KEY": "SECRET",
                                           "TYPESAFE_MODEL": live.a.DEFAULT_MODEL}), \
                    patch.object(live, "saved_inputs", return_value=frozen), \
                    patch.object(live.a, "assess", side_effect=results), \
                    redirect_stdout(StringIO()):
                self.assertEqual(live.run(), int(mismatch))


if __name__ == "__main__":
    unittest.main()
