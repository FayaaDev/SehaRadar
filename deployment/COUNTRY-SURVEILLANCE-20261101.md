# Country surveillance aggregation deployment — 2026-11-01

User authorized production rollout and waived Docker staging. The reviewed
`digest.py` SHA-256 was
`95c30831977328a665608b43608954910e07a1283b1ce4cd50a767146c4b5bbb`.
Country attribution and the epidemiological comparability of distinct counts
remain model judgments; exact quotations, numeric membership and overlapping
evidence spans are checked, but do not prove semantic independence.

- Backend `sha256:241a1397039f17d4000ff065679e34470a7922048836b5dc15be13afd153ce41`
  (`epinews-backend:country-yzmy`) inherits the separate live backend base
  `sha256:64450b9a6e892188a3437562c66e4e9a373d806b78472c2959dd25688ba35617`.
  Worker `sha256:8fd27703604193fd08e457a221789986250a9cd0725e961ad920618fd17483f0`
  (`epinews-worker:country-yzmy`) inherits the separate live worker base
  `sha256:93bf1cd36365e8aaee330ffd0200ad685bfc445ae38a5befd3c27218fd46e246`.
  Package hashes confirmed only `/app/newsletter/digest.py` changed in each.
  The first candidate had an unreadable module; it was corrected and rebuilt
  before any running service was changed.
- Both final images passed all 56 `test_digest` tests, including the existing
  country and overlap regression, against disposable PostgreSQL. The local
  network-disabled source regression also passed. No Compose staging was run.
- All nine production overlays remain required. The existing ninth
  `/srv/docker/epinews/efficiency.compose.yml` persists the two image and
  build recipes, preserving monitor, browser and renderer definitions. Full
  merged Compose configurations matched apart from backend/worker image and
  build definitions. Only those two services were recreated.
- With the worker held, the complete rows of `newsletter_digests`,
  `newsletter_print_editions`, `newsletter_print_versions`, and MySQL Ghost
  posts checksum were identical across recreation and immediately after worker
  resumption. Fifty other running containers retained IDs, image, configuration,
  mounts and start times. Backend and worker run with zero restarts; all ten
  app services were running and the eight with health checks were healthy.
- The existing week 43 Ghost post `6ae66a6788a6a700017f908c` is published;
  its public page returned 200. Its print edition remained idle, current version
  3, no requested or artifact version. Public health, news, latest weekly and
  archive returned 200, retired weekly staff route 410 and unavailable print
  PDF 404. No issue preparation, publication, model request or print operation
  was initiated by this deployment.
- Monitoring overview returned 503 `database_unavailable` twice after rollout;
  a later read-only overview returned 200, fresh canonical collection and zero
  lag at 13:10:21Z. Coverage remained partial with
  `watch_freshness_unavailable` and missing monitoring API/native bot/Telegram/
  worker coverage. The transient 503 cause was not established; monitoring
  container ID and start time were unchanged.
- Private evidence and persistent recipes are in
  `/srv/backups/epinews-country-yzmy-20261101/`. PostgreSQL custom dump passed
  `pg_restore --list`; an online MySQL dump and previous overlay/configuration,
  base image tags, fingerprints, source status/diff, tests and deploy script
  were retained. Online dumps were taken independently with writers active and
  are not a coherent cross-database editorial restore point.
- Data-retaining rollback: `sudo python3 /srv/backups/epinews-country-yzmy-20261101/deploy.py rollback`.
  It checks that the ninth overlay and both original image tags still match the
  saved deployment state, holds the worker, restores the prior overlay, and
  recreates only backend and worker using all nine overlays. It retains current
  data and print artifacts. Review subsequent changes before running.

No commit, push, source checkout modification, or production issue regeneration
was performed. The pre-existing dirty local `deployment/FAYAALINK.md` was not
modified by this deployment.
