# Weekly supporting-content dictionary

Catalog: [`backend/newsletter/weekly-content.json`](../backend/newsletter/weekly-content.json).

**Source review date: 2026-11-13. Starter catalog; user editorial review is pending.**
The Arabic copy is a concise editorial paraphrase of authoritative guidance, not a quotation or a personalized treatment plan. Source verification is complete for the listed facts; this does not imply editorial approval or print-layout acceptance.

## Format

The UTF-8 JSON object has `version: 1` and an `entries` array. Each entry contains:

- `id`: unique, stable lowercase hyphenated identifier; preserve it when correcting the same item.
- `kind`: `medical`, `seasonal`, or `history`.
- `body`: publishable plain-text Modern Standard Arabic, at most **350 characters**, including spaces and punctuation. No HTML or Markdown.
- `source_title` and `source_url`: human-readable source credit and direct authoritative HTTPS page.
- `months`: seasonal entries only; a nonempty pool of Gregorian month numbers from 1 through 12.
- `event_date`: history entries only; the documented original event date in `YYYY-MM-DD` form, not the article publication date.

This is locally maintained content. Reviewing or using the dictionary does not require runtime browsing or a model call. Editorial review is a maintenance activity, not a new runtime approval gate.

## Selection and saved issues

New issue inputs save the chosen entries, catalog version and rotation under `selection_inputs.knowledge`, before model or Ghost calls. Medical entries are eligible year-round. Seasonal entries are eligible when a listed month overlaps any day of the reporting week, including weeks crossing a month or year boundary. Historical events must precede the anniversary year and match an actual day in that week; February 29 is not shifted in non-leap years.

Selection randomly uses an eligible ID not yet used. Once all currently eligible IDs have been used, only those IDs are reset; other seasons and temporarily removed IDs retain their history. Adding an entry makes it available without resetting the pool. Rotation follows preparation order, including saved preparations whose later model call failed, rather than issue-date order. The existing global preparation lock serializes this selection.

Retries reuse the saved text even if the catalog changes. Existing saved inputs without this policy keep their previous behavior. Article refresh preserves the supporting copy and rotation; print preparation reads current digital text, including manual edits. Digital citations retain source links; the existing print parser carries their visible source titles. No schema migration or automatic edit of existing issues is needed.

## Coverage and verified sources

The starter contains **28 entries: 8 medical, 12 seasonal, and 8 historical**. All source pages below were read through web retrieval or authoritative-page search excerpts on the review date. Exa search/page retrieval was used first; direct WHO page reads and Jina Reader were used after Exa's rate limit. Arabic titles are descriptive translations of the source titles.

### Medical knowledge

| ID suffix (prefix `medical-`) | Verified source and scope |
| --- | --- |
| `blood-pressure` | [WHO: Hypertension](https://www.who.int/news-room/fact-sheets/detail/hypertension): often asymptomatic; measurement and organ complications. |
| `antimicrobial-resistance` | [WHO: Antimicrobial resistance](https://www.who.int/news-room/fact-sheets/detail/antimicrobial-resistance): microbes become resistant; misuse and overuse accelerate resistance. |
| `dietary-fibre` | [WHO: Healthy diet](https://www.who.int/news-room/fact-sheets/detail/healthy-diet): natural fibre sources and at least 25 g/day for people older than 10. |
| `every-movement-counts` | [WHO: Physical activity](https://www.who.int/news-room/fact-sheets/detail/physical-activity): everyday movement counts; any activity is better than none. |
| `type-two-diabetes` | [WHO: Diabetes](https://www.who.int/news-room/fact-sheets/detail/diabetes): prevention or delay applies to type 2, not a promise to prevent every form of diabetes. |
| `tobacco-exposure` | [WHO: Tobacco and nicotine](https://www.who.int/news-room/fact-sheets/detail/tobacco): all tobacco forms are harmful, including waterpipes; second-hand smoke harms others. |
| `tooth-decay` | [WHO: Oral health](https://www.who.int/news-room/fact-sheets/detail/oral-health): plaque, sugars, fluoride and preventable oral disease. |
| `diarrhoea-dehydration` | [WHO: Diarrhoeal disease](https://www.who.int/news-room/fact-sheets/detail/diarrhoeal-disease): fluid/salt loss, oral rehydration and hygiene. No home-mixed solution recipe or drug dose is supplied. |

### Seasonal tips

Month pools are **editorial scheduling choices**, not source-validated Saudi weather forecasts or claims that a risk exists only in those months. Saudi regions vary; conditional wording such as “when dust blows” and “on hot days” is intentional. Several choices are available each month, and every month from January through December is covered.

| ID suffix (prefix `seasonal-`) | Months | Source |
| --- | --- | --- |
| `safe-heating` | 1, 2, 11, 12 | [CDC: Carbon monoxide poisoning basics](https://www.cdc.gov/carbon-monoxide/about/index.html) |
| `respiratory-etiquette` | 1, 2, 10, 11, 12 | [WHO: Seasonal influenza](https://www.who.int/news-room/fact-sheets/detail/influenza-(seasonal)) |
| `dust-indoors` | 3, 4, 5, 6 | [Saudi MOH: Dust](https://www.moh.gov.sa/en/awarenessplateform/seasonalandfestivalhealth/pages/dust.aspx) |
| `asthma-readiness` | 3, 4, 5, 6 | Saudi MOH: Dust |
| `heat-timing` | 5, 6, 7, 8, 9 | [WHO: Heat and health](https://www.who.int/news-room/fact-sheets/detail/climate-change-heat-and-health) |
| `heat-hydration` | 5, 6, 7, 8, 9 | WHO: Heat and health; no universal fluid volume is prescribed, and existing clinician-directed restrictions are respected. |
| `children-parked-cars` | 5, 6, 7, 8, 9 | WHO: Heat and health |
| `food-chilling` | 4, 5, 6, 7, 8, 9 | [CDC: Preventing food poisoning](https://www.cdc.gov/food-safety/prevention/index.html); 90°F is approximately 32°C. |
| `picnic-food-separation` | 1, 2, 3, 10, 11, 12 | CDC: Preventing food poisoning |
| `school-hand-hygiene` | 1, 2, 3, 8, 9, 10, 11, 12 | WHO: Seasonal influenza; no particular school opening date is asserted. |
| `influenza-vaccination` | 9, 10, 11, 12, 1, 2 | WHO: Seasonal influenza; annual vaccination and higher-risk groups, without claiming local vaccine availability or a fixed campaign date. |
| `cool-weather-movement` | 1, 2, 3, 4, 10, 11, 12 | WHO: Physical activity; outdoor activity is conditional on suitable weather. |

There are deliberately **no fixed Gregorian Ramadan or Hajj tips**: those observances move through the Gregorian calendar. Any future observance-specific selection needs an accurate year-specific date rather than a hard-coded month pool.

### Historical anniversaries

These are eight documented events, **not 52 weeks of historical coverage**. Match the anniversary's month/day to the issue's actual date interval. **Weeks with no matching anniversary retain the existing editorial placeholder**; do not relabel an unrelated event as “this week,” choose a nearest date, or invent a date to fill the slot. More than one anniversary can occur within one week.

| Entry | Exact original date | Verified evidence |
| --- | --- | --- |
| Koch announces the tuberculosis bacterium | 1882-03-24 | [WHO: World TB Day](https://www.who.int/campaigns/world-tb-day) explicitly connects 24 March to the 1882 announcement. |
| WHO constitution signed | 1946-07-22 | [WHO: History](https://www.who.int/about/history/) gives 22 July 1946 and 51 UN members plus 10 other nations. |
| WHO constitution enters into force | 1948-04-07 | WHO: History distinguishes this date from the 1946 signature. |
| Salk vaccine trial results and licensing | 1955-04-12 | [WHO: History of polio vaccination](https://www.who.int/news-room/spotlight/history-of-vaccination/history-of-polio-vaccination/) gives both events on 12 April 1955. |
| Global commission certifies smallpox eradication | 1979-12-09 | [WHO: Commemorating smallpox eradication](https://www.who.int/news/item/08-05-2020-commemorating-smallpox-eradication-a-legacy-of-hope-for-covid-19-and-other-diseases), “Smallpox Eradication dates.” |
| World Health Assembly declares smallpox eradicated | 1980-05-08 | The same WHO article explicitly gives 8 May 1980; this is distinct from the commission's certification. |
| Ottawa Charter presented | 1986-11-21 | [WHO: First International Conference on Health Promotion](https://www.who.int/teams/health-promotion/enhanced-wellbeing/first-global-conference), opening charter text. |
| Tobacco convention enters into force | 2005-02-27 | [WHO FCTC: Convention](https://fctc.who.int/convention); adoption was 21 May 2003, not the entry-into-force date. |

## Maintenance

1. Before adding or changing a claim, read the authoritative source itself. Prefer Saudi MOH for local guidance and WHO/CDC or equivalent public-health authorities for general facts. Confirm that the page supports the exact statement, population and date.
2. Recheck links and guidance at least annually and when an authority changes its advice. Record the new review date and affected IDs in this document; do not change the review date merely because a build ran.
3. Keep Arabic concise and natural, preserve qualifications, and avoid unsupported superlatives, individualized treatment instructions and time-sensitive statistics. Recheck character limits after editing.
4. For anniversaries, require a source giving the exact day, month and year. A year-only timeline is insufficient. Distinguish discovery, announcement, trial results, licensing, signature and legal entry into force.
5. Preserve stable IDs for the same subject. Review month coverage after removing seasonal entries. Expand sparse history only when evidence exists; placeholders are an intentional outcome.
6. Review the starter copy with the user/editor before considering it editorially approved. Inspect the resulting digital and print slots in isolated smoke testing; a character limit alone does not prove visual fit. Catalog edits should not be treated as permission to overwrite saved issues or editorial text.

## Packaging and deployment maintenance

The standard Dockerfile copies the backend package, so it includes `weekly-content.json` automatically. Production uses separate surgical image recipes: when this feature is separately deployed, **both backend and worker recipes must include `weekly_knowledge.py`, `digest.py`, and `weekly-content.json`**, each over its **own current live base**. Do not assume backend and worker share a base or that updating only one recipe is sufficient.

This catalog task performs **no deployment**. Existing deployment authorization, current overlay inventory and verification procedures still belong to the deployment owner.

## Verification — 2026-11-13

- Baseline: 129 focused digest, supporting-content and print tests passed.
- Final: 139 tests passed, including real disposable PostgreSQL checks for saved retry inputs, selection-order rotation, preparation-lock exclusion and preserved editorial changes. Docker used the retained `epinews-smoke-backend:in86` runtime with this worktree's code/tests mounted read-only and a separate temporary PostgreSQL instance.
- Actual catalog: 53 consecutive weekly selections and HTML renderings passed; medical and seasonal entries were available every week, with eight historical matches.
- Independent code review found no actionable defects.

Compose staging was waived. No full application suite, image build, real Ghost round trip, browser/PDF visual inspection or production verification ran. The source catalog still awaits user editorial review.
