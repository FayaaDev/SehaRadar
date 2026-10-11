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
if os.getenv("NEWSROOM_ALLOW_PRIVATE_SOURCES") != "true":
    from fetch_guard import install
    install()

import changedetectionio
from changedetectionio import flask_app
from newsroom_render import NewsroomRender

original_app = changedetectionio.changedetection_app


def newsroom_app(config=None, datastore_o=None):
    app = original_app(config=config, datastore_o=datastore_o)
    flask_app.watch_api.add_resource(
        NewsroomRender, "/api/v1/newsroom/render",
        resource_class_kwargs={"datastore": datastore_o},
    )
    return app


changedetectionio.changedetection_app = newsroom_app
sys.argv = ["./changedetection.py", "-d", "/datastore"]
runpy.run_path("./changedetection.py", run_name="__main__")
