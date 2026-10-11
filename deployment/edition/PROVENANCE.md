# Edition — EpiNews Arabic overlay

Actual upstream theme: https://github.com/TryGhost/Edition

- Commit: `ea97608b985137e8439e96776a57328702e5b81b` (2025-08-22)
- Upstream package version: `1.0.0`; requires Ghost `>=5.0.0`.
- Archive: `https://codeload.github.com/TryGhost/Edition/tar.gz/ea97608b985137e8439e96776a57328702e5b81b`
- SHA-256: `b7004576007e4be9468ea7be92f38db1fd1cfc49d6d6948342a50a6806bdd3d7`
- Copyright: Ghost Foundation. MIT license retained as upstream `LICENSE` in the installed theme.

Docker verifies the archive checksum and uses upstream's versioned compiled CSS/JS, templates, icons and images. No floating package install or reconstructed Edition layout. `adapt.py` applies checked template edits; the remaining files in this directory are the focused overlay. The packaged name is `edition-newsroom-ea97608`.

Arabic labels, RTL document flow, local font, native pagination and empty-state copy are EpiNews adaptations. Membership prompts and member discussions are removed. Upstream attribution remains in the footer. Fonts are copied from the existing `frontend/fonts/` assets during the build; Edition's MIT license does not grant rights to those separately supplied fonts.

Startup installs this packaged directory into the persistent Ghost content volume, including existing volumes. Activate it once through Ghost Admin. Package updates replace this managed directory; make changes in this overlay rather than in the running volume. Other installed themes, uploaded images and Ghost settings are preserved.
