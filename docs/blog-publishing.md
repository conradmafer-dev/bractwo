# Publishing the MMO blog in four languages

New posts are published together in Polish (`pl`), English (`en`), Spanish (`es`) and Brazilian Portuguese (`pt-BR`). This applies to the blog, including its D&D articles. The game screens and the separate `/poradniki/` guides have their own scope.

| Language | Index | Article templates | Metadata |
| --- | --- | --- | --- |
| Polish | `/blog` | `web/blog/` | `PublicPage` in `server/seo.py` |
| English | `/en/blog` | `web/en/blog/` | `server/blog_en.json` |
| Spanish | `/es/blog` | `web/es/blog/` | `server/blog_es.json` |
| Brazilian Portuguese | `/pt-br/blog` | `web/pt-br/blog/` | `server/blog_pt_br.json` |

1. Verify the source material and write the Polish article and its `PublicPage` entry. Give each translation a descriptive URL, the same publication date and a complete template with one H1 plus the `SEO_HEAD` and `PUBLIC_HEADER` markers.
2. Key each translation's metadata by the Polish canonical path. Supply `path`, `title`, `description`, `name`, `category`, `image_alt` when the article has a hero image, and `modified_date`. Match `name` to the visible H1 and `image_alt` to the hero. Use `card_kicker` and `card_description` for the index copy.
3. Translate the complete content, including image descriptions, captions, tables, navigation and link labels. Preserve original publication dates, source dates and image attribution. Show the translation or update date separately and make `modified_date` match it. Keep official product, item and interface names when readers need them to find the feature.
4. Link each article from its language index. Use localized equivalents for related links. When an older link leads to a different language, identify that language in the link text. Review all existing versions when an article needs a factual correction.
5. For existing articles that have fewer languages, check that the advice still applies before translating. Keep expired or superseded announcements in their existing editions.
6. Run `python -m unittest tests.test_seo` and `git diff --check`. After deployment, verify the four indexes and the language links on the new article.

## Search metadata

Each published version has a canonical URL, server-rendered text, `Content-Language`, HTML `lang`, Open Graph labels and structured data in its own language. Reciprocal `hreflang` annotations and the visible language switch list the versions available for that article. The sitemap includes their canonical URLs. Spanish uses the language code `es` for readers across regions, while Brazilian Portuguese uses `pt-BR`.

[Google Search Central guidance on localized pages](https://developers.google.com/search/docs/specialty/international/localized-versions)

## Shared dropdown navigation

The public header includes a native `details`/`summary` menu on the landing page, blog indexes and guides. It works without JavaScript; all guide links are present in the server-rendered HTML. JavaScript adds dismissal with Escape, an outside click or focus leaving the menu.

Curated guide groups and short labels live in `PUBLIC_MENU_GROUPS` and `PUBLIC_MENU_LABELS` in `server/seo.py`. Each canonical Polish entry is resolved through `BLOG_LANGUAGE_PATHS`; only published versions in the current language are shown. Keep labels translated in PL, EN, ES and PT-BR when adding an entry. Empty groups are omitted, so untranslated D&D guides do not appear in the Spanish and Portuguese menus.

Dropdown navigation is separate from the existing `BreadcrumbList` structured data. It does not create another Search Console enhancement type or add new indexable URLs.

## Official videos in guides

`server/blog_video.py` holds verified video metadata and localized descriptions. A page's `video_group` connects the visible `<!-- ARTICLE_VIDEOS -->` section to its `VideoObject` nodes. Keep the marker in every translated template; the renderer refuses to emit a video-enabled page without its visible player section.

The iframe `src` is present in server HTML, with native lazy loading and no autoplay. Video titles, source upload timestamps, durations, thumbnails and channel attribution describe the original publisher's material. The article modification date records the addition to the blog separately. Keep translations for headings, descriptions and navigation in all four languages.

Use the player's URL as `embedUrl`. Do not put a YouTube watch page in `contentUrl`, invent a publication time or infer the audio language from an English title. These guide embeds supplement written articles; they are not dedicated watch pages and do not guarantee video indexing or a Google video result. See [Google's video guidance](https://developers.google.com/search/docs/appearance/video) and the [verified sources](blog-video-sources.md).

## Bing Webmaster Tools

The home page includes the `msvalidate.01` meta tag used to verify this site in Bing Webmaster Tools. Preserve it when editing `web/index.html`; Google verification remains configured separately. Submit [the XML sitemap](https://bractwo.up.railway.app/sitemap.xml) in Bing Webmaster Tools and check its processing status and last read date.

## IndexNow notifications

The public file `/feedf4e5396d4f7f890cd2146555ebc6.txt` verifies this host for IndexNow, including the blog's existing OpenSEO project. Keep the file available at that exact root path; it contains the public IndexNow key, not a private credential.

New and changed blog articles can be submitted automatically by the opt-in worker in `server/indexnow.py`, started only by the production launcher `run.py`. It uses the published article registry in all four languages and submits their canonical URLs directly to `https://api.indexnow.org/indexnow`. It checks the public key and each live page before sending, compares the live content with the deployed article, and records the result on the persistent volume. Do not also submit the same updates manually through OpenSEO.

The worker is disabled unless `INDEXNOW_ENABLED=1` and all production checks pass. **Obtain the owner's explicit approval before deploying or activating this change.** Preparing the code, running tests and viewing the dry run do not enable notifications. The initial plan contains the eight RuneScape and VAMPIR versions updated on 5 December 2026; older unchanged articles form the baseline and are not submitted in bulk.

Before a publication, run `python -m server.indexnow --dry-run` to review the candidate URLs and `python -m unittest tests.test_indexnow tests.test_seo`. The dry run makes no HTTP requests and does not write state. After deployment, review the worker log and persistent status as described in [IndexNow automation](indexnow-automation.md).

Only substantive article or article-metadata changes create a new notification. Shared menus, CSS/JavaScript, formatting and editorial-date-only changes do not. Keep article dates and sitemap `lastmod` accurate; do not change them merely to trigger a notification. An accepted notification does not guarantee indexing, and Google does not use IndexNow.

Redirects, removals and pages outside the blog-article registry remain a separate manual workflow: verify the intended public response, submit the affected canonical URLs through the blog's OpenSEO project and record the result. A temporary 404 is not treated as an automatic removal. Use the sitemap for unchanged older pages. See the [official IndexNow documentation](https://www.indexnow.org/documentation) and [FAQ](https://www.indexnow.org/faq).
