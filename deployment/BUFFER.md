# Buffer → X (source/smoke implementation)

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
| `excluded` | Activation history, pre-activation publication or accepted delete; no send |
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
