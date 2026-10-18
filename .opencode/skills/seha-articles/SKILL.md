---
name: seha-articles
description: Use when asked to run Seha production statistics and list the captured articles or their titles. Runs only read-only production queries.
---

# Seha Articles

Use this skill only for production statistics and the captured-article cohort.

1. Run the existing summary command exactly:

```sh
bash deployment/sehastats.sh
```

2. If the user asks for the articles or titles, run this read-only production query. It selects the same six-hour eligible cohort as `sehastats.sh`.

```sh
ssh fayaalink 'docker exec -i epinews-backend-1 python -' <<'PY'
from newsletter.db import connect

with connect() as db, db.transaction():
    db.execute("SET TRANSACTION READ ONLY")
    rows = db.execute("""
        SELECT j.id, j.article_url
        FROM newsletter_jobs j
        JOIN newsletter_sources s ON s.id = j.source_id
        WHERE j.article_captured_at >= clock_timestamp() - interval '6 hours'
          AND j.article_captured_at <= clock_timestamp()
          AND j.article_url IS NOT NULL
          AND s.enabled AND s.present AND s.article_mode
        ORDER BY j.id
    """).fetchall()

for row in rows:
    print(f"{row['id']}\t{row['article_url']}")
PY
```

3. List every result as a numbered title. Retrieve the public article page when its title is not evident from its URL. Use `agent-reach` for public web retrieval. If retrieval fails, make the title a readable conversion of the URL slug and include the URL; do not invent missing words or claim it was retrieved.

4. State that the result came from a read-only production query and that no production changes were made.

Never run write queries, Docker Compose commands, worker commands, or deployment commands.
