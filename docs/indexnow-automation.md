# Automatic IndexNow notifications for the MMO blog

## Scope and approval

The worker submits newly published and substantively changed blog articles in Polish (`pl`), English (`en`), Spanish (`es`) and Brazilian Portuguese (`pt-BR`). It uses `seo.BLOG_ARTICLES_BY_LANGUAGE`, so each existing localized canonical URL is handled separately. It does not invent translations for older articles that were published in fewer languages.

**Deployment and activation require the owner's explicit approval.** The implementation is opt-in. Preparing it, running tests, viewing a plan or reading status does not activate notifications. Keep `INDEXNOW_ENABLED` unset or set to `0` until the approved activation.

The worker sends directly to the shared IndexNow endpoint, `https://api.indexnow.org/indexnow`, using the existing public key. This replaces manual OpenSEO submissions for article additions and updates once automation is active. Do not submit the same update through both channels. A single IndexNow notification is shared with participating search engines; separate notifications to each engine are unnecessary. Acceptance does not guarantee crawling or indexing. Google does not use IndexNow. See the [IndexNow FAQ](https://www.indexnow.org/faq).

Blog indexes, the home page and separate `/poradniki/` guides are outside this worker's scope. Redirects and removals require the existing manual procedure after verifying the intended live response. The worker does not infer a permanent deletion from an unavailable page or a temporary 404.

## The first eight URLs

The baseline is anchored to commit `22274745dd0ab704bb146a00527827075899ad04` from 5 December 2026. It covers the 80 existing article versions: 32 Polish, 32 English, 8 Spanish and 8 Brazilian Portuguese. Baseline entries represent pre-existing content, not successful IndexNow submissions.

The initial queue explicitly includes the two guides updated with official videos on that date, in all four languages. All paths below use `https://bractwo.up.railway.app`:

| Guide | Language | Canonical path |
| --- | --- | --- |
| RuneScape 3 vs OSRS | PL | `/blog/runescape-3-czy-osrs-od-czego-zaczac` |
| RuneScape 3 vs OSRS | EN | `/en/blog/runescape-3-vs-osrs-which-to-play` |
| RuneScape 3 vs OSRS | ES | `/es/blog/runescape-3-vs-osrs-que-jugar` |
| RuneScape 3 vs OSRS | PT-BR | `/pt-br/blog/runescape-3-vs-osrs-qual-jogar` |
| VAMPIR classes | PL | `/blog/vampir-swiat-klasy-mechaniki` |
| VAMPIR classes | EN | `/en/blog/vampir-world-classes-gameplay` |
| VAMPIR classes | ES | `/es/blog/vampir-mejor-clase-pve-pvp` |
| VAMPIR classes | PT-BR | `/pt-br/blog/vampir-melhor-classe-pve-pvp` |

The repository does not contain receipts confirming a previous submission of these eight updates. The initial queue is a one-time catch-up for these explicit changes, not a bulk resubmission of the archive. Keep the baseline fixed; replacing it with every release could hide new content changes before they are submitted.

## Detecting changes without unnecessary submissions

Each canonical URL has a content fingerprint. It is calculated from the rendered article and relevant article metadata, including visible video content and the matching `VideoObject` data. A change to one translation only changes that translation's fingerprint. A shared film change affects the versions that actually use the film.

The fingerprint excludes the shared header and menu, CSS and JavaScript, formatting, the generated link back to the latest articles, and editorial-date-only changes in metadata and `.article-meta`. Article `datePublished` and `dateModified` fields are excluded; dates that are part of the article's subject matter and original video upload dates remain significant.

The worker compares rendered HTML and selected article, page, image and video schemas. It does not download and hash media files. When replacing an image or another media file with substantively different content, use a new versioned filename and update the article's URL and metadata. Replacing bytes under an unchanged URL alone does not change the article fingerprint.

The public HTTP ETag is deliberately not the change detector: it covers the complete rendered page, including shared navigation. An ETag change alone therefore does not imply a substantive article update.

The state records acknowledged fingerprints. A restart, repeated deployment of the same content or another worker pass does not resubmit an acknowledged version. Unsubmitted changes remain pending across restarts. The worker uses a process lock to prevent concurrent notification workers from using the same state file.

## Runtime and persistent state

`run.py` starts the asynchronous worker. Calling `create_app()` directly does not start it. The first worker pass waits 30 seconds; the worker then waits 60 seconds between passes. If no eligible article change is pending, the worker makes no HTTP requests.

The state database is `indexnow.sqlite3`, in the same directory as the configured game database, on the existing Railway volume. For the standard game path `/data/world.sqlite3`, the notification state is `/data/indexnow.sqlite3`. It is a separate SQLite database and does not modify the game database. Retain the state across deployments; deleting it discards submission receipts and retry history.

An existing empty, damaged or incompatible state file stops the notification worker for inspection; it is not silently replaced with a fresh baseline. The failure is logged and does not stop the game. Preserve the file and restore the notification history before restarting the worker.

All of these conditions must hold before the production launcher enables the worker:

| Setting or check | Required value |
| --- | --- |
| `INDEXNOW_ENABLED` | `1` |
| `RAILWAY_ENVIRONMENT_NAME` | `production` |
| `RAILWAY_GIT_BRANCH` | `main` |
| `RAILWAY_PUBLIC_DOMAIN` | `bractwo.up.railway.app` |
| Effective `PUBLIC_SITE_URL` | `https://bractwo.up.railway.app` |
| Game database location | A file on the actual mounted Railway volume |

Use the Railway-provided environment, branch, domain and volume values. Do not forge production markers to run the worker from a development machine or preview deployment. The existing launcher continues to require one game process and one persistent volume.

## Public verification before sending

For eligible pending changes, the worker checks the public key file at:

`https://bractwo.up.railway.app/feedf4e5396d4f7f890cd2146555ebc6.txt`

The response must be successful and contain the expected key. The key is public verification material, not a private credential. Keep the route and file available at that exact path.

Before a page can be submitted, the worker requires a successful direct HTML response at its canonical URL, the correct language and canonical metadata, and no `noindex` instruction. It compares the live page's content fingerprint with the expected version in the running deployment. Redirects, errors, old content still served during rollout and mismatched metadata defer the notification.

This check prevents a process start or a successful response from an older deployment from being mistaken for publication of the new article. Live-page verification retries are distinct from IndexNow submission attempts; a failed check does not send a POST or acknowledge the article.

The POST uses the fixed endpoint and public key with `host`, `key`, `keyLocation` and `urlList` as described in the [official protocol documentation](https://www.indexnow.org/documentation). Only verified canonical article URLs are submitted.

## Results and retries

| Result | Handling |
| --- | --- |
| HTTP `200` | Record the acknowledged fingerprint and response status; do not resubmit unchanged content. |
| HTTP `202` | Record acceptance with key validation pending; do not resubmit merely because validation is pending. |
| Permanent HTTP `4xx`, except `429` | Block further submissions for intervention; review the cause before explicitly retrying. |
| HTTP `429`, HTTP `5xx`, network failure or timeout | Retain pending state and schedule a retry with increasing delay. |
| Live-page/key verification failure | Defer without sending to IndexNow; check again in a later worker pass. |

Automatic POST retries wait at least 600 seconds. A valid `Retry-After`, expressed either as seconds or an HTTP date, extends that wait when necessary. Retry state persists across restarts. The worker stops automatic POST attempts after six failures; an operator must investigate and explicitly re-enable the failed entries.

HTTP `200` and `202` are notification outcomes, not statements that a page is indexed. A network timeout can occur after the service received the request, so retries cannot provide an absolute exactly-once delivery guarantee. Persistent fingerprints and conservative retry delays avoid routine duplicate submissions.

## Review and operating commands

Run the following from the repository root. The standard state path shown here assumes the game database is `/data/world.sqlite3`; use the actual sibling `indexnow.sqlite3` path if the game database is configured elsewhere.

Review the initial candidate list without network access or state writes:

```bash
python -m server.indexnow --dry-run
```

Compare the current article versions with an existing persistent state, still without network access or state writes:

```bash
python -m server.indexnow --dry-run --state /data/indexnow.sqlite3
```

Without `--state`, the comparison uses the committed baseline and therefore still includes the eight initial candidates even if a production worker has already acknowledged them. With `--state`, it uses the saved acknowledgements. The plan lists content awaiting acknowledgement, including entries delayed by a cooldown or blocked for intervention; it does not promise that every listed URL is eligible to send immediately. Use status to inspect those conditions.

Read recorded status without changing it:

```bash
python -m server.indexnow --status --state /data/indexnow.sqlite3
```

After fixing the cause of blocked or exhausted submissions, explicitly make those failures eligible for retry:

```bash
python -m server.indexnow --retry-failed --state /data/indexnow.sqlite3
```

`--retry-failed` changes state but makes no HTTP requests. It can run while the worker is active: SQLite transactions serialize the change, and active in-flight claims remain untouched. Existing cooldowns and the global `Retry-After` deadline are retained. An enabled production worker can act on unblocked entries in a later eligible pass; stopping the game is unnecessary. The command does not put unchanged, already acknowledged articles back into the queue.

## Approval, activation and verification

1. Review the code, the dry-run candidate list and tests with the owner. Obtain explicit approval for deployment and activation, including the eight initial notifications.
2. Deploy the approved changes to the existing production service and retain its volume. Set `INDEXNOW_ENABLED=1` only as part of the approved activation; leave all existing production and game settings intact.
3. Check the worker log and state after the first pass. The initial eight should be acknowledged only after the public key and each live version pass verification. Investigate pending or blocked entries using the recorded status.
4. Run the dry run against the production state again. Acknowledged, unchanged pages should no longer be candidates. Later publications follow the normal four-language publishing procedure; their new fingerprints create the next candidates automatically.
5. To pause automation, unset `INDEXNOW_ENABLED` or set it to `0` and restart the service. Retain the state database so a later approved restart preserves acknowledgements and retry history.

## Tests

The relevant local checks are:

```bash
python -m unittest tests.test_indexnow tests.test_seo
git diff --check
```

IndexNow tests use simulated HTTP responses and temporary state. They must not send real notifications. Coverage should include the initial eight URLs, new and changed localized content, restart deduplication, ignored presentation/date changes, video changes, production gating, live-content verification and failure/retry behavior. The existing SEO suite remains the publishing gate for canonical URLs, language alternates, rendering and sitemap metadata.
