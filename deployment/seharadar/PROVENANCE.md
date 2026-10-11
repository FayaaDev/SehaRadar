# SehaRadar public theme

Separate theme `seharadar-newsroom`, derived from EpiNews's Arabic adaptation of Ghost Foundation's Edition. Original MIT `LICENSE` and `NEWSROOM-PROVENANCE.md` are retained.

- Edition commit: `ea97608b985137e8439e96776a57328702e5b81b`.
- Upstream archive SHA-256: `b7004576007e4be9468ea7be92f38db1fd1cfc49d6d6948342a50a6806bdd3d7`.
- Built from a copy of adapted Edition; `edition-newsroom-ea97608` remains separately installed.
- Rebranded from the earlier Manfath theme for SehaRadar «رادار صحة» (<https://x.com/SehaRadar>). Sizing and layout are inherited; the light/dark palette derives from the SehaRadar logo (see `DESIGN.md`). Manfath's logo and links were removed.
- `seharadar-logo.png` is the owner-supplied SehaRadar radar logo, cut to a circle with transparent corners and resized to 256px (other sizes and variants are in `docs/brand/`). Without a Ghost site logo, the header and footer show it beside the Ghost site title; Ghost's configured site logo replaces it.
- `fonts/` holds Noto Naskh Arabic 400/700 (Arabic and Latin subsets, woff2) from the `@fontsource/noto-naskh-arabic` 5.3.0 package, under the SIL Open Font License 1.1 (`fonts/OFL.txt`, copied into the theme). Edition's MIT license does not grant rights to SehaRadar branding. The Thmanyah files inherited from the Edition adaptation remain in the package but are no longer used by this theme.
- Upstream compiled JavaScript/CSS, Ghost search, navigation menu and PhotoSwipe remain bundled. Member prompts remain removed by the EpiNews overlay.

The Docker build applies `deployment/seharadar/adapt.py` and packages root-level installable theme files in `/opt/seharadar-newsroom.zip`. Source adapters are excluded from the archive. Startup installs the separate managed theme directory; activation remains a Ghost Admin setting.
