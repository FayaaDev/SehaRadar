"""Saved editorial examples shared by assessments and weekly digest selection."""

import json

EXAMPLE_BYTES = 8000
EXAMPLE_LIMIT = 12
COVERAGE_VERSION = "coverage-feedback-v1"
MEMORY_INPUT_VERSION = "editorial-memory-v1"
PREFERENCE = {
    "favour": "The saved like/ignore examples suggest the editor would favour this story.",
    "neutral": "Examples give no clear editorial preference for this story.",
    "downrank": "The saved like/ignore examples suggest the editor would ignore this story.",
}
NEUTRAL = {"choice": "neutral", "confidence": 1.0,
           "probabilities": {"favour": 0.0, "neutral": 1.0, "downrank": 0.0}}


def preference_examples(db, *, cutoff, exclude_story_ids=(), limit=EXAMPLE_LIMIT,
                        byte_budget=EXAMPLE_BYTES, semantics_version=None, use_memory=False):
    """Latest active labels as of cutoff, newest per label, balanced within bounds.

    Return JSON-compatible cutoff/examples/omitted; each example carries the label's
    frozen article snapshot, never current mutable story text. Clear removes an example.
    """
    if use_memory:
        return preference_context(db, cutoff=cutoff, exclude_story_ids=exclude_story_ids,
                                  semantics_version=semantics_version, limit=limit, byte_budget=byte_budget)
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


def preference_context(db, *, cutoff, exclude_story_ids=(), semantics_version=COVERAGE_VERSION,
                       limit=EXAMPLE_LIMIT, byte_budget=EXAMPLE_BYTES):
    """Freeze published DB memory, falling back to coverage examples before publication.

    A cumulative summary cannot be redacted per story. Omit the whole version if
    its active evidence includes an excluded story, rather than leak its own label.
    Failed/pending refreshes leave the last published version authoritative at cutoff.
    """
    # Memory's feedback writer imports assessment; resolve after module initialization.
    from newsletter.editorial_memory import memory_context

    # The caller may have spent time reading Ghost since capturing cutoff. Bound
    # history by the published pointer and timestamp, not the pointer's current value.
    version = db.execute("""SELECT v.id FROM newsletter_editorial_memory_versions v
        JOIN newsletter_editorial_memory_runs r ON r.id=v.run_id
        JOIN newsletter_editorial_memory_state s ON s.id=1 AND v.id<=s.version_id
        WHERE r.status='complete' AND v.created_at<=%s AND NOT EXISTS (
            SELECT 1 FROM newsletter_feedback_events e
            WHERE e.id=ANY(r.active_event_ids) AND e.created_at>%s)
        ORDER BY v.created_at DESC,v.id DESC LIMIT 1""", (cutoff, cutoff)).fetchone()
    memory = memory_context(db, version_id=version["id"]) if version else None
    status = "published" if memory else "not_published"
    excluded_version = None
    if memory and exclude_story_ids and db.execute("""SELECT 1
        FROM newsletter_editorial_memory_runs r JOIN newsletter_feedback_events e
        ON e.id=ANY(r.active_event_ids) WHERE r.id=%s AND e.story_id=ANY(%s::bigint[])
        LIMIT 1""", (memory["run_id"], list(exclude_story_ids))).fetchone():
        status, excluded_version, memory = "excluded_self", memory["version_id"], None
    context = ({"cutoff": cutoff.isoformat(), "examples": [], "omitted": 0,
                "semantics_version": COVERAGE_VERSION} if memory else
               preference_examples(db, cutoff=cutoff, exclude_story_ids=exclude_story_ids,
                                   semantics_version=semantics_version, limit=limit, byte_budget=byte_budget))
    return {**context, "input_version": MEMORY_INPUT_VERSION, "memory": memory,
            "memory_status": status, "excluded_memory_version_id": excluded_version}


def has_preference_evidence(context):
    """Historical inputs without the memory marker retain example-only semantics."""
    return bool(context.get("examples") or (
        context.get("input_version") == MEMORY_INPUT_VERSION
        and context.get("memory_status") == "published"
        and isinstance(context.get("memory"), dict) and context["memory"].get("content")))
