"""Saved editorial examples shared by assessments and weekly digest selection."""

import json

EXAMPLE_BYTES = 8000
EXAMPLE_LIMIT = 12
COVERAGE_VERSION = "coverage-feedback-v1"
PREFERENCE = {
    "favour": "The saved like/ignore examples suggest the editor would favour this story.",
    "neutral": "Examples give no clear editorial preference for this story.",
    "downrank": "The saved like/ignore examples suggest the editor would ignore this story.",
}
NEUTRAL = {"choice": "neutral", "confidence": 1.0,
           "probabilities": {"favour": 0.0, "neutral": 1.0, "downrank": 0.0}}


def preference_examples(db, *, cutoff, exclude_story_ids=(), limit=EXAMPLE_LIMIT,
                        byte_budget=EXAMPLE_BYTES, semantics_version=None):
    """Latest active labels as of cutoff, newest per label, balanced within bounds.

    Return JSON-compatible cutoff/examples/omitted; each example carries the label's
    frozen article snapshot, never current mutable story text. Clear removes an example.
    """
    context = {"cutoff": cutoff.isoformat(), "examples": [], "omitted": 0}
    if semantics_version is not None:
        context["semantics_version"] = semantics_version
    rows = db.execute("""SELECT * FROM (SELECT DISTINCT ON (story_id)
        id,story_id,label,snapshot,created_at,semantics_version FROM newsletter_feedback_events
        WHERE created_at<=%s AND NOT (story_id=ANY(%s::bigint[]))
        ORDER BY story_id,id DESC) latest WHERE label<>'clear'
        ORDER BY created_at DESC,id DESC""", (cutoff, list(exclude_story_ids))).fetchall()
    # Resolve every label/clear first: a later legacy vote must not revive a coverage vote.
    if semantics_version is not None:
        rows = [row for row in rows if row["semantics_version"] == semantics_version]
    groups = {label: [row for row in rows if row["label"] == label] for label in ("like", "ignore")}
    per_label = limit // 2 if all(groups.values()) else limit
    selected = dict.fromkeys(groups, 0)
    # Alternate newest examples from each label; absent labels cannot be fabricated.
    for index in range(max((len(group) for group in groups.values()), default=0)):
        for group in groups.values():
            if index >= len(group):
                continue
            row = group[index]
            example = {"event_id": row["id"], "story_id": row["story_id"], "label": row["label"],
                       "labelled_at": row["created_at"].isoformat(), "snapshot": row["snapshot"]}
            candidate = {**context, "examples": [*context["examples"], example]}
            size = len(json.dumps(candidate, ensure_ascii=False, sort_keys=True,
                                  separators=(",", ":")).encode())
            if (selected[row["label"]] >= per_label or len(context["examples"]) >= limit
                    or size > byte_budget - 128):
                context["omitted"] += 1
            else:
                context["examples"].append(example)
                selected[row["label"]] += 1
    return context


def preference_tier(preference):
    """Confident favour first, neutral/uncertain next, confident downrank last."""
    if not preference or preference.get("confidence", 0) < 0.7:
        return 1
    return {"favour": 0, "neutral": 1, "downrank": 2}.get(preference.get("choice"), 1)
