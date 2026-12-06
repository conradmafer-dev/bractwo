# Video watch pages: RuneScape pilot and VAMPIR preview

Base: `22274745dd0ab704bb146a00527827075899ad04` (main as inspected on 6 December 2026).

The owner authorized deployment on 6 December 2026 after reviewing the audit ("Wdroż co uważasz za słuszne"). The first release registers only the RuneScape video in Polish, English, Spanish and Brazilian Portuguese. The two VAMPIR videos remain a local-only, eight-page preview. Expanding publication to VAMPIR is a separate editorial decision.

## Decision and scope

The eight current guides have working HTML embeds and matching VideoObject data. Their purpose is reading a guide; the RuneScape video follows five article sections and VAMPIR has two supplemental videos. A separate page focused on one video is a reasonable small SEO experiment, especially for the recent RuneScape presentation. Google does not guarantee video indexing, even for an indexed watch page. Twelve localized pages still represent only three original videos.

The 6 December Search Console inspection reports three indexed guides (RuneScape EN/ES and VAMPIR EN) and five crawled-but-not-indexed guides. Every reported last crawl predates the 5 December embed change. These observations cannot establish that Google has assessed the new video metadata. The separate audit report contains the per-URL evidence and source-access limitations.

## Files and responsibilities

| File | Purpose |
| --- | --- |
| `server/video_watch.py` | Twelve-page catalog, explicit four-page publication subset, HTML/metadata rendering and video sitemap |
| `server/video_watch_content.json` | Complete localized editorial copy and labels |
| `web/video-watch.css` | Responsive, compact watch-page layout |
| `tools/preview_video_watch.py` | Local-only preview app, existing-guide preview links, portable HTML export |
| `tests/test_video_watch_prototype.py` | Metadata, localization, noindex preview HTTP and export tests |
| `tests/test_video_watch_published.py` | Production routes, discovery, canonical redirects, draft isolation and sitemap tests |

Original media facts are imported from `server/blog_video.py`; the site does not download, host or modify the video files. `PUBLISHED_VIDEO_KEYS = ("runescape_return",)` selects four complete language variants. Production routing, discovery links and the video sitemap use that explicit subset. The eight pending VAMPIR paths and aliases remain 404. Deployment settings and existing article templates are unchanged.

## Run locally

From the repository root, with the project's Python requirements installed:

```bash
python tools/preview_video_watch.py --port 8765
```

Open `http://127.0.0.1:8765/`. The command binds only to loopback. It does not publish to Railway or submit URLs to any search engine. All responses, including errors and assets, carry `X-Robots-Tag: noindex, follow` and `Cache-Control: no-store`; HTML also contains `noindex`. The preview's robots.txt does not advertise a sitemap.

The eight associated guide URLs and four blog index URLs can be viewed locally with all twelve preview discovery links. The preview opts out of production-only discovery to avoid duplicating links. Their source templates remain unchanged.

## Export for review

```bash
python tools/preview_video_watch.py --export-dir /tmp/bractwo-video-review
```

Open the exported `index.html`. CSS and navigation between the twelve pages use relative file paths, so the layout can be reviewed without running the project. Existing-guide links go to the current public blog. Metadata retains the proposed canonical URLs, not file or localhost URLs. The export includes a Polish README with the complete URL map.

For iframe playback, serve the export over local HTTP as described in its README. YouTube can reject file-based embeds that lack a referring page; the source YouTube link remains available. No complete browser playback was verified during this work.

## Metadata contracts

Each page has one H1, one eager iframe with a real src in initial HTML, and one VideoObject. WebPage.mainEntity identifies the video, and VideoObject.mainEntityOfPage points back to the page. Localized titles and descriptions agree with visible text; the original video title remains visible and is recorded as alternateName.

Each localized page has its own canonical, reciprocal pl/en/es/pt-BR hreflang, correct page language, original thumbnail and author, source uploadDate/duration, and matching iframe/embedUrl/player_loc. Audio language is not guessed from the page language. There is no invented contentUrl, transcript, caption translation, Clip, SeekToAction, page publication date or lastmod.

`video_sitemap()` defaults to the four published RuneScape URLs. `/video-sitemap.xml` is advertised alongside `/sitemap.xml` in production robots.txt. The original general sitemap keeps its existing article/document registry; the separate video map provides the four canonical watch URLs with video:player_loc, thumbnail, title, description, original upload date and duration (1227 seconds). It contains no pending VAMPIR entries and no invented lastmod.

The local preview passes `pages=WATCH_PAGES` to export its full twelve-page draft map (durations 1227/44/45). Production renders only `PUBLISHED_WATCH_PAGES` with `indexable=True`; the preview keeps noindex defaults and there is no CLI publication switch.

## Production integration

The four language indexes and their corresponding RuneScape guides contain localized links to the published video. Index links appear before the article lists; guide links appear at the end of the guide. VAMPIR guides do not link to pending watch pages. Existing guide embeds, canonicals, article modification dates and guide language groups are preserved.

Public watch responses use the site's existing revalidation, ETag and gzip handling, configured PUBLIC_SITE_URL and Content-Language. Trailing slash and .html aliases redirect permanently to the canonical path while preserving query parameters. The shared watch CSS is served by the regular public asset route. The renderer supports both package imports and the production script entry point.

## Verification

```bash
python -m unittest tests.test_video_watch_prototype tests.test_video_watch_published tests.test_seo
git diff --check
```

The preview suite exercises twelve routes, HTML/JSON-LD consistency, original metadata, reciprocal languages, draft sitemap semantics, escaping, noindex defaults, HTTP headers, untrusted Host handling and portable export links. The production suite verifies the exact four published routes, eight pending VAMPIR paths and aliases returning 404, crawlable local-language discovery, canonical redirects, public video sitemap, robots discovery, compression, HEAD and cache validators. The existing SEO suite covers current public documents and regressions.

Tests are offline and do not call Google or YouTube. They are not Google's Rich Results Test and do not establish Google video indexing. Browser layout and full playback remain unverified: the local browser executable was unavailable, its standard download failed, and the cloud browser could not access the local preview. The HTML/CSS puts the player before editorial sections, but actual first-screen geometry still needs a visual check.

The earlier unpublished prototype passed 40 tests (18 prototype + 22 existing SEO tests). The approved publication change passed all 44 tests across the three suites on 6 December 2026 in 10.715 seconds. Whitespace validation and the production script entry point (`python server/server.py --help`) also passed. Deployment verification is recorded separately from these offline checks.

## Release verification and later expansion

1. Recheck the selected videos' playback, thumbnails and source metadata. Keep all four languages together for every video chosen for the pilot.
2. Verify the player on typical phone and desktop viewports; confirm it is prominent, unobscured and available without an interaction-based loader.
3. Register only the approved watch routes and CSS in production. Use the approved production origin and indexable rendering. Do not copy preview noindex headers into production.
4. Add localized discovery links to the relevant guides and the four indexes. Keep existing article URLs, canonicals and embeds. Do not canonicalize a watch page to its guide or all languages to English.
5. Add the approved canonical watch URLs to a published video sitemap and advertise that sitemap. Use real publication/update dates only when they exist. A four-page RuneScape pilot must publish only its four sitemap entries, not the eight pending VAMPIR entries.
6. Run all three test suites and review the exact deployment diff. The owner approved this RuneScape-only release on 6 December 2026; later expansion must retain complete language groups and a matching publication catalog.
7. After approved deployment, check live HTML and headers, Rich Results Test, Search Console URL Inspection and the Video indexing report. Separate page indexing, selected canonical, video detection, video indexing and subsequent impressions/clicks.

Approved first pilot: the RuneScape presentation in all four languages. The two short VAMPIR showcases can follow if their individual viewing pages prove useful. Current data does not establish additional video-search demand or a traffic forecast.

## Primary guidance

- [Google video SEO](https://developers.google.com/search/docs/appearance/video)
- [VideoObject](https://developers.google.com/search/docs/appearance/structured-data/video)
- [Video sitemaps](https://developers.google.com/search/docs/crawling-indexing/sitemaps/video-sitemaps)
- [Localized versions](https://developers.google.com/search/docs/specialty/international/localized-versions)
- [Video indexing report](https://support.google.com/webmasters/answer/9495631?hl=en)
- [Original video evidence](blog-video-sources.md)
