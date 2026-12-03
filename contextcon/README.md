# SehaRadar at ContextCon: Show Your Work

Start at the [live SehaRadar newsroom](https://seharadar.com/news/). The audit follows real published articles from their cited source, through the saved public-health assessment and Arabic drafting stage, to publication in Ghost. Click a headline in the generated report to see the actual article.

This is a retrospective audit of production decisions. SehaRadar recorded its source, assessment, drafting and delivery events first; this tool imports a public-safe account into Meko and generates the report from the conversations read back from Meko. Each conversation is one article, with each turn attributed to its original stage. The explanation states recorded facts and policy outcomes; it does not reconstruct hidden model reasoning. The audit covers published decisions only.

## 1. Export decisions from SehaRadar

Run the exporter in an existing backend container that has the newsroom database and Ghost configuration. Replace `BACKEND_CONTAINER` with that container's name. The command uses a read-only PostgreSQL transaction and Ghost GETs. It includes only articles on the configured public origin that return HTTP 200 without credentials and visibly link to their saved source.

```sh
mkdir -p out
docker exec -i BACKEND_CONTAINER python - < export_live.py > out/decisions.json
```

By default the exporter requires ten eligible articles. Review `out/decisions.json` before sending it to Meko. The export includes public headlines and URLs, original stage timestamps, the policy and classifier confidence. It excludes captured text, draft bodies, staff identifiers, diagnostic payloads, and URL query strings.

## 2. Archive the decisions and generate the report

Create a dedicated [Meko Cloud datapack](https://cloud.mekodata.ai/) and set `MEKO_DATAPACK_ID` and `MEKO_API_KEY` in your environment. The key needs permission to write conversations in that datapack.

```sh
docker build -t seharadar-contextcon .
docker run --rm \
  -e MEKO_DATAPACK_ID -e MEKO_API_KEY \
  -v "$PWD/out:/app/out" \
  seharadar-contextcon
```

Open `out/index.html`. It has no runtime credentials and can be hosted as a static page. To check the underlying turns, open your datapack's **Conversations** and find the article by title or the conversation ID in the report. Rerunning with the same input and code reuses the conversation and turn seeds.

## Judge walkthrough

Open one article's audit. Read the assessment outcome and its confidence, then follow the handoff to the draft and the recorded publication time. Open the article and its linked source; compare the public page with the corresponding conversation in Meko. The report provides ten such decisions.
