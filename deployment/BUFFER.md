# Buffer → X

Newly public managed Ghost news is sent to **X only**, with the current article's
existing feature image, edited headline and canonical article link. No RSS,
Zapier, Instagram, second image generator or legacy social webhook sender is used.
Publication through staff/Telegram like, Telegram publish, native Ghost or the
direct-publication flow is observed from actual Ghost status, not draft-delivery
acknowledgements. Public-site publication never waits for Buffer.

## Configuration

Connect the intended X account in Buffer, then create a personal key in
<https://publish.buffer.com/settings/api>. Keep these values in the private app
`env_file` (`.env.local` on the Mac; the explicitly deployed private environment
on Fayaalink). Compose must supply them to the worker; an explicit `environment`
value overrides `env_file`, including an empty value. Never commit the key or add
it to Ghost settings. No real values belong in `.env.example`.

```dotenv
BUFFER_API_KEY=<private key>
BUFFER_X_CHANNEL_ID=
BUFFER_PUBLISHING_ENABLED=true
```

An empty channel ID selects exactly one connected, unlocked X (`twitter`)
channel across the key's organizations. Zero or multiple matches leave activation
unavailable with `x_channel_not_unambiguous`; set the intended ID explicitly.
First activation freezes the organization/channel. Later account changes need a
separately scoped migration, not a cleared activation row.

The worker uses `https://api.buffer.com` with Bearer authentication. `createPost`
uses `mode: shareNow`, `schedulingType: automatic` and one public image URL. The
headline is bounded to 90 characters; the link is retained. Buffer acceptance
is **submitted**, not confirmed X delivery; subsequent readback records **sent**
or the provider's error. Check the current [pricing](https://buffer.com/pricing)
and [API limits](https://developers.buffer.com/guides/api-limits.html) before
activation; the free plan currently includes three channels and 3,000 API
requests/month. No per-article AI calls are added by this integration.

## Activation and images

- Enable only when ready for prospective sharing. First activation reads all
  managed identities from Ghost; existing public news and historically delivered
  missing posts become excluded. A failed baseline does not activate partially.
- Existing drafts may qualify when newly published. A publication timestamp
  before activation is excluded, including explicit backdated publication.
  Ghost's second-precision publication clock is used for the cutoff.
- After activation, monitoring enrolls only identities with saved Ghost delivery
  evidence (`ghost_id`, `delivered_at` or positive `published_revision`). Blocked
  and uncertain, never-acknowledged Ghost intents do not consume recurring checks;
  Ghost reconciliation remains publication's responsibility. Delivered drafts
  still use actual Ghost status, so native editor publication remains detectable.
  Existing Buffer IDs and uncertain Buffer creates retain their recovery paths.
- Later published news waits for a feature image. Saved source photos, deferred
  generated illustrations and editor-added images all qualify; a separate image
  job completion flag is not required. The current public post and image are
  checked again before sending.
- Missing images stay `waiting/awaiting_image` and recheck after 30 seconds.
  Unavailable, invalid or oversized images remain visibly failed and retry with
  bounded backoff; no text-only fallback. Validation accepts the existing
  canonical Ghost PNG/JPEG/WebP media paths and at most 5 MiB, without following
  redirects. Buffer/X can still reject media after submission; that is recorded
  as an error, not silently treated as sent.
- Drafts, scheduled/private posts, pages, weekly issues and human-deleted
  identities never produce a new send. A final eligibility check precedes the
  durable write barrier. Ghost changes and remote posting are not atomic.

The worker checks at `POLL_INTERVAL_SECONDS` (normally 30 seconds), advancing up
to ten due records each pass. Buffer and X delivery are asynchronous; this is
prompt posting after readiness, not a guaranteed instantaneous deadline.

## Inspection and recovery

Query PostgreSQL through the existing authenticated operator/database procedure:

```sql
SELECT activated_at, organization_id, channel_id, error, checked_at
FROM newsletter_buffer_x_state;

SELECT story_id, status, reason_code, buffer_post_id, buffer_status,
       external_link, attempts, available_at, checked_at
FROM newsletter_buffer_x_outbox ORDER BY story_id;
```

| State | Meaning / action |
| --- | --- |
| `excluded` | Activation history, approved legacy cohort, pre-activation publication or accepted delete; no send |
| `waiting` | Not public news yet, no image, or Ghost changed before submission |
| `failed` | A read/image/configuration dependency failed; fixed reason code and bounded retry |
| `submitted` | Buffer ID saved; monitor the existing post, never create again |
| `sent` | Buffer confirms X publication; `external_link` stores its public URL |
| `error` | Buffer reports publication failure; inspect/recover the existing post in Buffer |
| `held` | Rejected/unknown create or provider approval attention; inspect before recovery |

Before each create the exact payload and an uncertain-write barrier are committed.
A timeout, malformed response or crash after that barrier **never authorizes an
automatic second create**. If an independently verified Buffer post exists,
check its X channel, exact text and image against the frozen payload before
attaching its ID:

```sql
UPDATE newsletter_buffer_x_outbox
SET buffer_post_id='<verified existing Buffer post ID>',
    available_at=clock_timestamp()
WHERE story_id=<approved story ID> AND status='held'
  AND mutation_pending AND buffer_post_id IS NULL;
```

Only readback follows. No-ID unknown outcomes remain held; absence from one list
is not proof nothing was posted. Definite create rejections also require operator
attention. Do not clear barriers, delete history, reset activation or manually
insert new submissions to force a resend. Database triggers preserve frozen
identities/payloads. Raw provider errors and API keys are not persisted or logged.

Edits, restarts and disable/re-enable do not generate another share. Deleting or
unpublishing an article before the final check prevents submission; after Buffer
has accepted it, deletion/unpublication does not retract the X post. Remove the
existing post through Buffer/X when needed. Disabling pauses this integration's
future work and monitoring; it does not cancel already accepted Buffer posts.

## Verification and rollout

### Authorized one-time operator check (`SehaRadar-h3u`)

`deployment/buffer_x_live_check.py` runs against the existing backend (including
`aef6a19`) through stdin; no rebuild or schema initialization. Supply **both**
verified `--story-id` and `--ghost-id`. Without `--submit`, it makes only read-only
Ghost/channel/image calls and enforces a read-only database session, returning the
exact current payload. At first create the selected article must be the latest
actual public, non-weekly managed Ghost post: GET `limit=all`, publication date
descending, ties by integration UUID descending. It requires confirmed delivery,
the frozen connected X channel, no delete action, and a pristine
`excluded/activation_baseline` outbox row. Normal activation/outbox and Ghost stay
unchanged.

Using the already verified deployed Compose files/environment and backend service:

```sh
# Run from the repository; use the established production Compose invocation.
docker compose --env-file /srv/docker/epinews/.env \
  -f /srv/docker/epinews/docker-compose.yml \
  -f /srv/docker/epinews/fayaalink.compose.yml \
  exec -T backend python - --story-id <verified-story-id> --ghost-id <verified-ghost-id> \
  < deployment/buffer_x_live_check.py
```

Append `--submit` to the Python arguments only for the authorized real share.
Lock `710307` covers the whole operation. Before HTTP creation, the helper commits
`buffer_x_live_check_barrier` to existing `newsletter_events(job_id,event,detail)`:
JSON authorization, stable request UUID, exact payload and job/story/Ghost/channel/
organization identities. This consumes the single authorization, even on rejection,
timeout or crash. Result events save a returned Buffer ID **before** validating
other fields; malformed responses remain held. No keys or raw provider errors are
recorded. Never edit/delete ledger events or reset the normal baseline to retry.

Subsequent invocations only reconcile a known ID with `GET_POST`, checking ID,
channel and frozen text. No-ID outcomes remain held permanently. No-submit
reconciliation stays database-read-only; `--submit` appends readback outcomes, never
another create. A different selection cannot reuse this authorization.

Focused regression command (no stack startup,
no rebuild; requires the existing isolated smoke PostgreSQL to be running):

```sh
docker compose -p epinews-smoke -f docker-compose.yml \
  -f tests/newsletter/compose.smoke.yml run --rm --no-deps \
  --workdir /repo -v "$PWD:/repo:ro" -e PYTHONPATH=/repo/backend:/repo:/repo/tests/newsletter \
  backend sh -c 'unset ASSESSMENT_ENABLED; TEST_DATABASE_URL="$DATABASE_URL" python -m unittest test_buffer_x_live_check test_buffer_x -v'
```

Tests use disposable schemas and synthetic HTTP, including committed barriers,
concurrency with the worker, lost results, read-only preview/reconciliation,
latest selection, duplicate prevention and unchanged baseline state.

`tests/newsletter/test_buffer_x.py` uses isolated PostgreSQL schemas and synthetic
Ghost/Buffer HTTP. `tests/newsletter/check_buffer_x_real.py` exercises actual
Ghost human routes, delayed image generation/upload, media reads and saved state
with synthetic Buffer transport. It supports `--prepare-persistence` and
`--verify-persistence` across scoped smoke service recreation; preserve the
credential-free `buffer-x-real.json` evidence in the smoke state volume.

Smoke Compose explicitly clears Buffer credentials and disables publishing even
when `.env.local` enables it. Test fixtures opt in with synthetic credentials.
Keep the smoke worker held and normal Mac installation stopped. Production
rollout and any live X post require separate authorization. A read-only channel
lookup proves account connectivity, not actual X delivery.

API references: [setup](https://developers.buffer.com/guides/getting-started.html),
[share modes](https://developers.buffer.com/types/ShareMode.html),
[image payload](https://developers.buffer.com/examples/create-image-post.html),
[post readback](https://developers.buffer.com/types/Post.html).

### Acceptance checkpoint — 2026-10-21 (`SehaRadar-csy`)

- Read-only live Buffer authentication/channel resolution passed with the private
  configured key: exactly one connected X account; no real Buffer post created.
- Built-image discovery: **642 tests in 153.597s, 3 skipped, 9 previously recorded
  date/freshness failure assertions across 7 methods**. All **43 Buffer tests** and
  the updated worker-thread wiring regression passed; full suite remains non-green.
- Real Ghost E2E passed on the built image: 10 managed fixtures, staff/Telegram
  like and Telegram publish, delayed generated image/upload, source/editor image
  reuse, four exclusions, readback recovery and no resend after an uncertain create.
  Buffer transport was synthetic: five creates, four confirmed sent and one held.
- Exact seven-table, Ghost-post and uploaded-media snapshots survived recreation
  of PostgreSQL, MySQL, Ghost, backend and UI. Backend and held worker match image
  `sha256:7570b84faefcf75972191b839ef82cd56496c54360a09cb919ccb91d5e7476eb`.
  Evidence remains in `epinews-smoke-acquisition-20261020_smoke_state`, file
  `/home/epinews/buffer-x-real.json`; retained schema/posts are named there.
- Native route-boundary regression and 16 live public/auth/privacy route-status
  checks passed, including blocked `/news/rss/`. The older full HTTP script stops
  at its exact navigation-label assertion: retained smoke uses absolute links and
  «أخبار اليوم», while that script expects relative links and «اخبار». No theme or
  unrelated navigation test was changed.
- Smoke credentials were verified empty/disabled. Services are stopped after
  verification with worker Created; normal Mac and production remain untouched.
   No commit, push, production rollout or live X delivery was performed.

### Production verification and first live share — 2026-10-21 (`SehaRadar-h3u`)

User authorized finishing the rollout, including pending implemented changes,
selected the latest published article for the real X check, and explicitly waived
a new backup. Inspection found production **already running `aef6a19`**; all 24
backend Python modules matched canonical source. Backend/worker share
`sha256:de7d1660b64886e0cb9e6b17bd918c7e3d41c3fcfd6f7b821513ca1383d1cc26`.
No rebuild, recreation, policy reset or worker/bot restart was needed or performed.
The existing SoloeJev boundary is `2026-10-19T19:32:55.478912Z`; this verification
did not perform a new cutover or representative live-Jev/human comparison.

- Buffer was enabled and activated at `2026-10-21T02:21:02Z`, with a connected,
  unlocked X channel. The baseline contains 49 public exclusions and 474 missing
  historical exclusions; 61 other managed identities await public news. No normal
  outbox submission existed before or after the check.
- Actual latest public managed news was story **792**, job **1088**, Ghost
  `6ad80c614b695100011bd608`: **دراسة: فقدان 5% من الوزن في منتصف العمر يرتبط بصحة قلبية أفضل**.
  Its current PNG, headline and canonical link were validated. A complete Buffer
  channel listing contained zero posts before submission.
- The one-time helper committed request `25825fd3-9d38-5326-bbb3-70fc42c8e063`
  before creating Buffer post **`6ad83132db7d8198214272d9`**. Initial response and
  independent readback both confirmed **sent**. The repeated `--submit` invocation
  read back the same ID without creating another post. Final channel listing
  contains exactly one sent post with the original PNG asset.
- Public result: <https://x.com/SehaRadar/status/2112747676693406202>.
  Ego-browser opened the post and confirmed @SehaRadar, the exact Arabic headline,
  article link and attached image. Ghost content/publication timestamp and the
  selected `excluded/activation_baseline` row remain unchanged.
- Durable append-only ledger: `newsletter_events` IDs **59691–59694**, comprising
  one barrier, saved ID/result and readback. Do not clear these to repeat the check.
- **67 focused tests passed** in isolated smoke, including the 43 original Buffer
  checks and 24 one-time-helper checks. Production public/auth/privacy checks passed
  ten routes; all eight services run, healthy where checked, with zero restarts.
  All **50** pre-existing running container IDs/start times/restart counts survived
  unchanged. Credential-free service-marker evidence is in
  `/srv/docker/epinews/buffer-x-live-check-20261021-services-{before,after}.json`.
- No new backup, commit or push. Mac smoke backend/database were already running
  and remain so; smoke worker stays Created. Normal Mac stack was not started.

### Historical undelivered cohort — deployed 2026-10-21 (`SehaRadar-5jm`)

The 61 `awaiting_public_news` records from activation were generated October
15–18, never delivered to Ghost and already blocked by freshness/assessment/
preference checks. They were not Ghost drafts or already-public articles. Their
repeated checks delayed story 794: Ghost delivery at `03:34:31Z`, confirmed Buffer
sent at `03:37:03Z`, post `6ad83358aff466fe09fd01b6`.

User authorized keeping all records and permanently excluding this fixed cohort
from Buffer. `deployment/buffer_x_exclude_legacy.py` contains the explicit 61-ID
allowlist. Run through backend stdin only with writers held and a verified backup;
it takes the shared lock, validates all original blocks/no-delivery/no-send fields,
and changes only Buffer `status/reason_code` to `excluded/legacy_undelivered`.
It compares full fingerprints of jobs, stories, publications, assessments, source
assessments, events, activation and every other Buffer row. A repeated invocation
verifies the same cohort without rewriting it. Do not reopen these exclusions.

- Exactly **61** changed; all compared fingerprints remained equal. Original
  blocks, captures, snapshots and assessment evidence remain. Exclusions survived
  backend/worker recreation; attempts/check timestamps stopped advancing while
  the Buffer heartbeat continued. Active never-delivered queue count: **zero**.
- Enrollment and claims now require saved Ghost delivery evidence for new sends.
  Baseline still reads actual Ghost history; missing never-delivered intents are
  omitted. Existing public/missing exclusions and Buffer uncertainty/readback stay
  intact, including delivery-marker compatibility for older acknowledged rows.
- **73 focused tests passed against the built image**, including backlog,
  acknowledgement/reconciliation, later human publication, permanent exclusion,
  exact/idempotent cohort migration and duplicate prevention. Actual smoke Ghost
  checks passed all three human routes, image readiness and failure recovery with
  synthetic Buffer transport. The full suite was not rerun.
- Production backend/worker share
  `sha256:2547436e7e13a3f11a6a07e2e23e6759685dc60e44a3bbb53b63eaa860a2f8ed`.
  Eight services run, healthy where checked, zero restarts; ten direct public/
  privacy route checks passed and native announcement polling recovered.
  All **46** unrelated running container markers remained unchanged.
- Coordinated PostgreSQL/MySQL/Ghost-content/ChangeDetection/configuration/source
  backup and evidence: `/srv/backups/epinews-buffer-eligibility-20261021-0358/`.
  Backend/worker were recreated; original Ghost/ChangeDetection containers were
  stopped for backup and restarted. No configuration, native plugin, commit, push
  or test post/message was changed/sent.

Rollback code only: hold the worker, restore `buffer_x.py` from that backup to its
canonical source path, retag retained `epinews-backend:before-buffer-5jm` as
`epinews-backend:fayaalink`, then recreate backend/worker with explicit deployed
Compose/environment files. Preserve the 61 exclusions and all delivery markers.
