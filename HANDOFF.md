# Handoff — illustrated Classic weekly PDF

## Resume here

The user approved improving the Classic print template after its PDF showed large
empty areas and photos only on the three main reports. Implementation and local
verification are complete; **the illustrated Classic v2 revision is not deployed**.

The last response opened the revised local PDF in Ego and asked:
**“This is the local proof; production is unchanged. Shall I deploy it?”**
The user requested this handoff instead of answering. Await explicit deployment
authorization. Earlier authorization deployed a separate PDF-preview correction;
it does not authorize this new rollout, a commit, or a push.

## Authoritative references — do not recreate

- Start with root `AGENTS.md` and `docs/physical-weekly/AGENTS.md`.
- `bd prime`, then `bd show SehaRadar-7386`: main feature, implementation contracts,
  exact verification evidence, review correction, rollout compatibility and proof
  measurements. It remains **in progress** pending rollout.
- `bd show SehaRadar-wd0w`: image defaults and deliberate image omission, now
  implemented together with the main feature; also pending rollout.
- `bd show SehaRadar-hn8s`: unresolved production recreation/network configuration
  issue; inspect before any deployment.
- `deployment/print-weekly/README.md`: source-only v2 behavior, compatibility and
  operations. `docs/physical-weekly/layouts/DESIGN.md`: approved v2 revision versus
  historical fixed v1 geometry. `PhysicalNewsletter.md`: product contract.
- `deployment/FAYAALINK.md`: prior production deployments, image/overlay inventory,
  rollback and the later renderer-network repair. Re-inventory live state rather
  than treating older image pins as current.
- `bd show SehaRadar-y15j`: completed editorial curation; the saved production
  print edition was version **5**, unapproved, without a final exported artifact.
  This source implementation did not modify that edition.

The user wants the existing story lineup preserved, materially less wasted space,
and existing photos selected by default with individual opt-out. The current proof
uses the exact saved copy and eight editorial images (study photo omitted at the
user's request). The rule between the lead story's text columns is also removed.
The history section now spans the two lower-left columns with flowing two-column
text and no internal rule. Seasonal advice is stacked directly below the number
section in an independent right-hand column with a 3 mm gap; the number-only cyan
border is removed. Knowledge row gaps are 3 mm. The revised back page was visually
inspected and the PDF regenerated; nine renderer composition checks passed.
Both revised pages passed strict Docker rendering and visual inspection, still
fitting two pages without layout errors. Full selection details are
already captured in the curation issue and the proof fixture below.

## Working tree

Changes are **uncommitted**. Inspect `git status` and the diff before editing.
Feature code is in `backend/newsletter/physical.py`,
`deployment/epinews-print-v1.js`, `deployment/print-bridge-v1.cjs`, and
`deployment/print-weekly/runtime{.py,-template.html}`; corresponding checks are in
`tests/newsletter/{test_physical.py,test_physical_renderer.py,check_print_bridge.cjs}`.
The referenced product/design/operations documents were updated as source-only.

`deployment/FAYAALINK.md` already had a separate dirty network-repair entry before
v2 implementation. Preserve it. Other concurrent work previously changed live
backend/Ghost images; do not overwrite that work using an older surgical base.

## Proof files and browser handoff

Local temporary evidence directory:

```text
/var/folders/2q/1rqmfh096px8z_t_bpn660dr0000gn/T/opencode/renderer-7386/
```

- `current.pdf`, `current-front.png`, `current-back.png`: final exact-copy v2 proof;
  both pages were visually inspected.
- `current-fixture.json`: read-only export of saved version 5, with proposed
  brief/study associations and eight selected images embedded for offline proof.
  These additions have **not** been saved to production.
- `current-proof.py`, `current-spacing.json`: reproducible proof and geometry.
- `ui-native-check.py`, `ui-native-results.json`, `ui-native-*.png`: real Chromium
  controls/layout checks with mocked transport.

These files are temporary, not repository artifacts. Preserve them if continuing
later. The optional renderer regression uses `PRINT_CURRENT_FIXTURE`; see
`tests/newsletter/test_physical_renderer.py` and the main issue comments for exact
Docker evidence and image/runtime details. Recorded PostgreSQL integration checks
were skipped; do not describe the verification as a full application suite.

Ego space **2**, `dashboard-template-verification`, was finished with pages kept:
`p1` was the production weekly editor and `p2` the **local v2 PDF proof**, left on
page 1 at fit-to-page. An older PDF tab remained unmanaged/protected. Discover
current tabs/ownership before operating; do not assume labels survive a new claim.
The editor URL identifies post `6add1c884b1af1000177ced4`.

## If deployment is authorized

Use the established production workflow in `AGENTS.md` and
`deployment/FAYAALINK.md`. Preserve the current images, persistent data, curated
copy, existing frozen versions, native plugin and all deployed overlays. The new
API and renderer `/html` protocol are version-pinned and require a coordinated
cutover; the new renderer must retain frozen v1 support. Recheck current worker
compatibility instead of assuming it needs replacement.

After rollout, create a **new changed print version** for the illustrated proof;
do not re-prepare the curated issue from digital content or rewrite frozen v5.
Verify the actual native UI/PDF and both pages. Do not approve, publish or request
final export without the user's instruction. Previous monitoring degradation is
documented separately and prevents a blanket whole-system health claim.

## Suggested skills

- **beads** — recover the task state and record rollout/verification evidence.
- **ego-browser** — view the proof and verify native Ghost/PDF behavior; run its
  current usage guide before browser commands.
- **systematic-debugging** — investigate any rollout or rendering failure.
- **ponytail** and **simplify** — keep remaining changes surgical and reuse the
  existing controls, rendering and immutable-version flow.
- **multi-stage-dockerfile** — if new surgical build recipes are needed.
- **arabic-writing** — only if changing Arabic copy or UI wording.
- **paramiko-ssh** — consult its applicability before remote work; its helper is
  restricted to test-server use, whereas this repository explicitly documents
  production access through the `fayaalink` SSH alias.

Carry forward the user's staging waiver. Use Bun for JavaScript and Docker for
focused checks; do not start normal local or staging Compose stacks implicitly.

No credentials, tokens, passwords or personal contact details are included here.
