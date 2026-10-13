"""Read-only Ghost staff workspace, using native session verification in Ghost."""
import os

import httpx
from fastapi import HTTPException

from newsletter.db import connect
from newsletter.digest import SELECTION_POLICY, epi_system, epi_week, newsroom_timezone


def weekly_posts(page, cookie, origin, referer):
    headers = {name: value for name, value in {
        "Cookie": cookie, "Origin": origin, "Referer": referer,
    }.items() if value}
    if not cookie:
        raise HTTPException(401, "Ghost staff session required")
    try:
        with httpx.Client(timeout=15, follow_redirects=False) as client:
            response = client.get(os.getenv("GHOST_API_URL", "http://ghost:2368").rstrip("/")
                                  + "/ghost/staff-data/", params={"page": page}, headers=headers)
        if response.status_code == 401:
            raise HTTPException(401, "Ghost staff session required")
        response.raise_for_status()
        result = response.json()
        ids = [post["id"] for post in result["posts"]]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(503, "Ghost staff workspace unavailable") from None
    system = epi_system()
    with connect() as db:
        records = {row["ghost_id"]: row for row in db.execute("""
            SELECT p.ghost_id, s.id AS story_id, COALESCE(j.source_published_at,
                (s.created_at AT TIME ZONE %s)::date) AS news_date
            FROM newsletter_publications p
            JOIN newsletter_stories s ON s.id=p.story_id
            JOIN newsletter_jobs j ON j.id=s.job_id
            WHERE p.ghost_id=ANY(%s) AND p.delivered_at IS NOT NULL
            """, (newsroom_timezone().key, ids))}
        starts = {epi_week(row["news_date"], system)[2] for row in records.values()}
        digests = {row["week_start"]: row for row in db.execute("""
            SELECT week_start, ghost_id, revision,
                selection_inputs->>'policy_version' AS policy_version,
                pending_update->'revision' AS pending_revision,
                COALESCE((SELECT jsonb_agg(jsonb_build_object(
                    'id', story->'id', 'headline', story->'headline'))
                    FROM jsonb_array_elements(selection_inputs->'stories') story
                    WHERE story->>'id'=ANY(%s)), '[]'::jsonb) AS packed_stories
            FROM newsletter_digests WHERE week_start=ANY(%s)
            """, ([str(row["story_id"]) for row in records.values()], list(starts)))} if starts else {}
    # Only the unassociated legacy landing record is excluded; real managed
    # articles retain their identity even if an editor chose the same slug.
    result["posts"] = [post for post in result["posts"]
                       if post.get("slug") != "weekly-newsletter" or post["id"] in records]
    for post in result["posts"]:
        record = records.get(post["id"])
        day = record["news_date"] if record else None
        post["news_date"] = day.isoformat() if day else None
        post["inclusion"] = {"state": "pending" if record else "unmanaged",
                             "confirmed_revision": None, "updating_revision": None,
                             "title_changed": False}
        if day:
            year, week, start, end = epi_week(day, system)
            post["week"] = {"year": year, "week": week, "system": system,
                            "start": start.isoformat(), "end": end.isoformat()}
            digest = digests.get(start)
            # ghost_id is saved only after delivery confirmation and survives
            # a failed/uncertain later update. selection_inputs remains that
            # confirmed revision until finish_update promotes pending_update.
            if digest and digest["ghost_id"] and digest["policy_version"] == SELECTION_POLICY:
                packed = next((story for story in digest["packed_stories"]
                               if story["id"] == record["story_id"]), None)
                if packed is not None:
                    post["inclusion"].update(state="included", confirmed_revision=digest["revision"],
                                             title_changed=packed["headline"] != post["title"])
                pending = digest["pending_revision"]
                if isinstance(pending, int) and pending > digest["revision"]:
                    post["inclusion"]["updating_revision"] = pending
        else:
            post["week"] = None
    return result
