---
description: Commit and push local changes, update Fayaalink source, and rebuild production images. Usage: /deploy <commit message>
agent: build
model: openai/gpt-5.6-terra
---

Deploy the current repository changes using this commit message: $ARGUMENTS

If no commit message was supplied, stop and ask for one. Otherwise:

1. Inspect `git status` and `git diff`; do not include unrelated changes or secrets. If there are no changes to commit, stop and report that fact.
2. Stage only the intended files, commit with the supplied message, and push the current branch to its configured upstream. Stop if any Git command fails.
3. Connect with `ssh fayaalink` and run `git pull --ff-only` in `/srv/apps/source/SehaRadar`.
4. On Fayaalink, build the production images from `/srv/docker/epinews` with:
   `docker compose --env-file /srv/docker/epinews/.env -f /srv/docker/epinews/docker-compose.yml -f /srv/docker/epinews/fayaalink.compose.yml build`
5. Recreate only the production containers related to the committed changes with the same Compose files, using `up -d --no-deps --no-build --force-recreate --wait <services>`; never recreate unrelated services or use `--remove-orphans`. Verify the recreated services are healthy.
6. Report the commit SHA, build result and recreated services.
