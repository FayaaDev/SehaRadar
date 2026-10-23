"""Configure the pinned ChangeDetection store before starting its server."""
import json
import os
import runpy
import sys
from pathlib import Path

from changedetectionio.store import ChangeDetectionStore


class BootstrapStore(ChangeDetectionStore):
    def save_datastore(self):
        # The temporary store must not race our atomic write with its initial save.
        return


store = BootstrapStore(datastore_path="/datastore", include_default_watches=False)
store.data["settings"]["application"].update(
    api_access_token=os.environ["CHANGEDETECTION_API_KEY"],
    api_access_token_enabled=True,
)
target = Path("/datastore/url-watches.json")
temporary = target.with_suffix(".bootstrap.tmp")
temporary.write_text(json.dumps(store.data))
temporary.replace(target)
if os.getenv("EPINEWS_ALLOW_PRIVATE_SOURCES") != "true":
    from fetch_guard import install
    install()

import changedetectionio
from changedetectionio import flask_app
from epinews_render import EpiNewsRender
from epinews_render import log as renderer_log

try:
    from monitoring_logging import configure_producer_logging
except ImportError:
    # Compatibility with root-Dockerfile builds that do not install the helper.
    if os.environ.get("MONITORING_LOG_PATH"):
        try:
            os.write(2, b'{"monitoring_error":"producer_log_setup_unavailable"}\n')
        except OSError:
            pass
else:
    configure_producer_logging(renderer_log)

original_app = changedetectionio.changedetection_app


def newsroom_app(config=None, datastore_o=None):
    app = original_app(config=config, datastore_o=datastore_o)
    flask_app.watch_api.add_resource(
        EpiNewsRender, "/api/v1/epinews/render",
        resource_class_kwargs={"datastore": datastore_o},
    )
    return app


changedetectionio.changedetection_app = newsroom_app
sys.argv = ["./changedetection.py", "-d", "/datastore"]
runpy.run_path("./changedetection.py", run_name="__main__")
