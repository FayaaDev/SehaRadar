# Current sources

Production inventory observed on **2026-11-03 at 19:48 Riyadh**: 21 configured sources, all enabled. Names and URLs match the application records and ChangeDetection watches; the watches' paused states were checked individually. These sequential reads are a snapshot, and enabled status does not establish that a source is reachable, fresh, or successfully producing articles.

| Source | Configured URL | Status |
| --- | --- | --- |
| Africa CDC | https://africacdc.org/news/ | Enabled |
| BBC News — Health | https://feeds.bbci.co.uk/news/health/rss.xml | Enabled |
| CDC — MMWR | https://tools.cdc.gov/api/v2/resources/media/342778.rss | Enabled |
| CDC — Newsroom | https://tools.cdc.gov/api/v2/resources/media/132608.rss | Enabled |
| CIDRAP — topic feed | https://www.cidrap.umn.edu/news/45/rss | Enabled |
| CNN — Health | http://rss.cnn.com/rss/cnn_health.rss | Enabled |
| ECDC — Epidemiological updates | https://www.ecdc.europa.eu/en/taxonomy/term/1310/feed | Enabled |
| ECDC — News/press releases | https://www.ecdc.europa.eu/en/taxonomy/term/1307/feed | Enabled |
| NPR — Health | https://feeds.npr.org/1128/rss.xml | Enabled |
| Outbreak News Today | https://outbreaknewstoday.substack.com/feed | Enabled |
| ReliefWeb — health headlines | https://reliefweb.int/updates/rss.xml?view=headlines&search=theme.exact%3A%22Health%22 | Enabled |
| STAT News | https://www.statnews.com/feed/ | Enabled |
| Saudi Ministry of Health — news | https://www.moh.gov.sa/en/Ministry/MediaCenter/News/Pages/default.aspx | Enabled |
| The Guardian — Health | https://www.theguardian.com/society/health/rss | Enabled |
| UKHSA blog | https://ukhsa.blog.gov.uk/feed/ | Enabled |
| WAS — Health | https://www.spa.gov.sa/news/categories-news/15?page=1 | Enabled |
| WHO Africa — Press Releases | https://www.afro.who.int/rss/featured-news.xml | Enabled |
| WHO EMRO — news | https://www.emro.who.int/media/news/ | Enabled |
| WHO — Disease Outbreak News | https://www.who.int/emergencies/disease-outbreak-news | Enabled |
| WHO — news | https://www.who.int/news | Enabled |
| https://beaconbio.org/en | https://beaconbio.org/en | Enabled |

The BeaconBio watch has no title in ChangeDetection; the application uses its URL as the source name.

For source management, see the [operator CLI documentation](../deployment/OPERATORS.md#sources-watches-and-topics). A manual `sync` forces discovery and can enqueue generation; it is not a read-only health check. With `DISCOVERY_NEW_ONLY=true`, first discovery records existing articles, while later new articles can be generated.
