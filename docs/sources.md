# Sources to test

A clickable list of suggested sources to test before adding them through the authenticated [operator CLI](../deployment/OPERATORS.md#sources-watches-and-topics) (`source-add`) or ChangeDetection. The EpiNews source UI is retired; Ghost is the sole editorial dashboard. The list was compiled without live access, so some addresses may have moved.

**How to test each source**

1. Click **Open**. A working feed shows a page of text or code with titles, links and dates (Chrome shows raw XML; Safari may offer to subscribe; some browsers download the file instead, which is also fine). A landing page should show a list of recent articles.
2. For feeds, click **Check** to run the W3C feed validator. "This is a valid RSS feed" (or Atom) means EpiNews can read it; warnings are usually harmless.
3. Look at the newest date. If nothing is newer than about two weeks, the feed is stale: skip it.
4. Open one article from the list. If it asks you to log in, pay or prove you are human, EpiNews will fail on it too.
5. Tick the box in the **Result** column of your copy (or note it in the review checklist), then add working sources with operator `source-add` or ChangeDetection import. Run operator `sync` after import. With `DISCOVERY_NEW_ONLY=true`, first discovery only records existing articles; later new articles are generated. Automatic Ghost draft intent additionally requires opt-in `NEWSROOM_GHOST_ONLY=true` and activation eligibility.

## Official health agencies

| # | Source | Open | Check | Type | What you should see | Result |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | WHO — news | [Open](https://www.who.int/rss-feeds/news-english.xml) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Fwww.who.int%2Frss-feeds%2Fnews-english.xml) | RSS | Items dated within the last week. | ☐ |
| 2 | CDC — Newsroom | [Open](https://tools.cdc.gov/api/v2/resources/media/132608.rss) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Ftools.cdc.gov%2Fapi%2Fv2%2Fresources%2Fmedia%2F132608.rss) | RSS | Recent press releases; item links go to www.cdc.gov (allowed). | ☐ |
| 3 | CDC — MMWR | [Open](https://tools.cdc.gov/api/v2/resources/media/342778.rss) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Ftools.cdc.gov%2Fapi%2Fv2%2Fresources%2Fmedia%2F342778.rss) | RSS | Weekly reports, usually Thursdays. | ☐ |
| 4 | ECDC — feed list | [Open](https://www.ecdc.europa.eu/en/rss-feeds) | — | Feed list | Pick one or two feeds (news, epidemiological updates, Communicable Disease Threats Report) and add their own addresses. | ☐ |
| 5 | UN News — Health | [Open](https://news.un.org/feed/subscribe/en/news/topic/health/feed/rss.xml) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Fnews.un.org%2Ffeed%2Fsubscribe%2Fen%2Fnews%2Ftopic%2Fhealth%2Ffeed%2Frss.xml) | RSS | Health stories from the last few days. | ☐ |
| 6 | ReliefWeb — health updates | [Open](https://reliefweb.int/updates/rss.xml?search=theme.exact%3A%22Health%22) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Freliefweb.int%2Fupdates%2Frss.xml%3Fsearch%3Dtheme.exact%253A%2522Health%2522) | RSS | Many items per day. Choose this one or the headlines feed, not both. | ☐ |
| 7 | ReliefWeb — health headlines | [Open](https://reliefweb.int/updates/rss.xml?view=headlines&search=theme.exact%3A%22Health%22) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Freliefweb.int%2Fupdates%2Frss.xml%3Fview%3Dheadlines%26search%3Dtheme.exact%253A%2522Health%2522) | RSS | Fewer, editor-picked items. | ☐ |
| 8 | WHO Africa (AFRO) — feed list | [Open](https://www.afro.who.int/rss-feeds) | — | Feed list | Pick a feed and add its own address. | ☐ |
| 9 | CIDRAP — topic feed (example) | [Open](https://www.cidrap.umn.edu/news/45/rss) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Fwww.cidrap.umn.edu%2Fnews%2F45%2Frss) | RSS | Infectious-disease news; other topics have their own feeds. | ☐ |
| 10 | UKHSA blog | [Open](https://ukhsa.blog.gov.uk/feed/) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Fukhsa.blog.gov.uk%2Ffeed%2F) | RSS | Posts from the last month. | ☐ |
| 11 | Africa CDC | [Open](https://africacdc.org/feed/) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Fafricacdc.org%2Ffeed%2F) | RSS | Press releases and statements. | ☐ |
| 12 | WHO — Disease Outbreak News | [Open](https://www.who.int/emergencies/disease-outbreak-news) | — | Landing page | A list of outbreak reports with dates; no feed, so the browser reads the page. | ☐ |
| 13 | WHO EMRO — news | [Open](https://www.emro.who.int/media/news/) | — | Landing page | Regional (Eastern Mediterranean) news list. | ☐ |
| 14 | Saudi Ministry of Health — news | [Open](https://www.moh.gov.sa/en/Ministry/MediaCenter/News/Pages/default.aspx) | — | Landing page | News list; may block automated browsers. The Arabic page is also an option. | ☐ |

## News agencies (health sections)

| # | Source | Open | Check | Type | What you should see | Result |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | BBC News — Health | [Open](https://feeds.bbci.co.uk/news/health/rss.xml) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Ffeeds.bbci.co.uk%2Fnews%2Fhealth%2Frss.xml) | RSS | Items from the last day or two. | ☐ |
| 2 | The Guardian — Health | [Open](https://www.theguardian.com/society/health/rss) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Fwww.theguardian.com%2Fsociety%2Fhealth%2Frss) | RSS | Items from the last day or two. | ☐ |
| 3 | NPR — Health | [Open](https://feeds.npr.org/1128/rss.xml) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Ffeeds.npr.org%2F1128%2Frss.xml) | RSS | Items from the last few days. | ☐ |
| 4 | CNN — Health | [Open](http://rss.cnn.com/rss/cnn_health.rss) | [Check](https://validator.w3.org/feed/check.cgi?url=http%3A%2F%2Frss.cnn.com%2Frss%2Fcnn_health.rss) | RSS | Check the dates: this feed has been stale at times. Drop it if the newest item is old. | ☐ |
| 5 | STAT News | [Open](https://www.statnews.com/feed/) | [Check](https://validator.w3.org/feed/check.cgi?url=https%3A%2F%2Fwww.statnews.com%2Ffeed%2F) | RSS | Some articles are paywalled and will fail as jobs. | ☐ |

## Not available as sources

| Source | Why |
| --- | --- |
| Reuters — Health | No public RSS since 2020. Google News links redirect through Google, which EpiNews does not follow, and Reuters blocks automated browsers. |
| AP — Health ([hub page](https://apnews.com/hub/health)) | No public RSS; the hub page may block automated browsers. Worth one test as a landing page. |

## Adding many at once

ChangeDetection's **Import** page (default local `http://localhost:5000` → Import) accepts one address per line. After importing, run authenticated operator `sync`; it forces discovery and can enqueue generation, so it is not a read-only health check. Copy only addresses that passed your test:

```text
https://www.who.int/rss-feeds/news-english.xml
https://tools.cdc.gov/api/v2/resources/media/132608.rss
https://tools.cdc.gov/api/v2/resources/media/342778.rss
https://news.un.org/feed/subscribe/en/news/topic/health/feed/rss.xml
https://reliefweb.int/updates/rss.xml?search=theme.exact%3A%22Health%22
https://reliefweb.int/updates/rss.xml?view=headlines&search=theme.exact%3A%22Health%22
https://www.cidrap.umn.edu/news/45/rss
https://ukhsa.blog.gov.uk/feed/
https://africacdc.org/feed/
https://www.who.int/emergencies/disease-outbreak-news
https://www.emro.who.int/media/news/
https://www.moh.gov.sa/en/Ministry/MediaCenter/News/Pages/default.aspx
https://feeds.bbci.co.uk/news/health/rss.xml
https://www.theguardian.com/society/health/rss
https://feeds.npr.org/1128/rss.xml
http://rss.cnn.com/rss/cnn_health.rss
https://www.statnews.com/feed/
```

Agency articles are summarized with attribution and a link to the original; never copy their full text or photos. See README → Sources for feed limits and ReliefWeb search tips.
