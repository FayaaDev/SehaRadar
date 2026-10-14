"""Test-only configuration loader; execute the actual worker module and loops."""

import json
import os
from pathlib import Path
import runpy
from unittest.mock import patch

from assessment_fixture import FixtureClient, classifier_request


state_file = Path("/home/epinews/ghost-smoke.json")
crash_file = Path("/home/epinews/crash-once")
if state_file.exists():
    state = json.loads(state_file.read_text())
    if state.get("automatic"):
        os.environ.update(GHOST_PUBLISHING_ENABLED="true", GHOST_ADMIN_API_KEY=state["key"])
        if crash_file.exists():
            from newsletter import publication

            target = int(crash_file.read_text())
            original_finish = publication.finish

            def crash_after_accept(db, row, token, post):
                if row["story_id"] == target:
                    crash_file.unlink()
                    os._exit(73)
                original_finish(db, row, token, post)

            publication.finish = crash_after_accept

with patch("typesafe_sdk.TypeSafeClient", FixtureClient), patch("newsletter.screening.bounded_json", classifier_request):
    runpy.run_module("newsletter.worker", run_name="__main__")
