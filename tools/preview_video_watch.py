#!/usr/bin/env python3
"""Serve the unpublished watch prototype on localhost, or export review HTML.

  python tools/preview_video_watch.py --port 8765
  python tools/preview_video_watch.py --export-dir /tmp/bractwo-video-review

This command never registers production routes, publishes, submits a sitemap or
calls IndexNow. Every preview response carries noindex and Cache-Control:no-store.
The export is also noindex; open index.html for layout and navigation, or use a
local HTTP server for YouTube playback. Guide links in exported HTML point to
the existing public articles, while the running preview can render local copies
with return links to the watch pages.
"""
from __future__ import annotations

import argparse
from html import escape
from pathlib import Path
import posixpath
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aiohttp import web
from server import seo
from server.video_watch import (
    LABELS, LANGUAGES, PAGE_BY_PATH, WATCH_PAGES, render_watch_page,
    video_sitemap, watch_links,
)


PREVIEW_PAGES = {
    page.path: page for page in seo.PUBLIC_PAGES
    if page.path in {watch.guide_path for watch in WATCH_PAGES}
    or page.path in {index.path for index in seo.BLOG_INDEXES.values()}
}
CSS_PATH = ROOT / "web" / "video-watch.css"


def index_html():
    sections = []
    for language in LANGUAGES:
        sections.append(f'<section lang="{language}"><h2>{escape(seo.PUBLIC_LANGUAGES[language].name)}</h2>'
                        + watch_links(language, pages=WATCH_PAGES) + "</section>")
    return '''<!doctype html>
<html lang="pl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, follow"><title>Prototyp stron wideo — Bractwo Krain</title>
<link rel="stylesheet" href="/video-watch.css"></head><body><main class="preview-index">
<h1>Prototyp stron wideo</h1>
<p>Trzy oficjalne filmy, każdy z opisem w czterech językach. Wybierz stronę do obejrzenia i oceny.</p>
<p>To lokalny podgląd z blokadą indeksowania. Pilotaż RuneScape obejmuje cztery języki; osiem stron VAMPIR pozostaje nieopublikowanych.</p>
''' + "".join(sections) + '''
<p><a href="/video-sitemap.xml">Projekt mapy wideo (XML)</a></p>
</main></body></html>'''


def render_local_guide(page, origin=seo.DEFAULT_ORIGIN):
    """Demonstrate discovery links without editing any published template."""
    source = (ROOT / "web" / page.template).read_text(encoding="utf-8")
    rendered = seo.render_page(source, seo.SEOConfig(origin=seo.public_origin(origin)), page, include_watch_links=False)
    rendered = rendered.replace('content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1"',
                                'content="noindex, follow"')
    marker = "</article>" if page.published_date else "</main>"
    return rendered.replace(marker, watch_links(page.language, pages=WATCH_PAGES) + marker, 1)


@web.middleware
async def preview_headers(request, handler):
    try:
        response = await handler(request)
    except web.HTTPException as error:
        response = error
    response.headers["X-Robots-Tag"] = "noindex, follow"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if isinstance(response, web.HTTPException):
        raise response
    return response


def create_preview_app(origin=seo.DEFAULT_ORIGIN):
    """A separate application: production create_app never imports this tool."""
    origin = seo.public_origin(origin)
    app = web.Application(middlewares=[preview_headers])

    async def index(request):
        return web.Response(text=index_html(), content_type="text/html", headers={"Content-Language": "pl"})

    async def css(request):
        return web.Response(text=CSS_PATH.read_text(encoding="utf-8"), content_type="text/css")

    async def sitemap(request):
        return web.Response(text=video_sitemap(origin, pages=WATCH_PAGES), content_type="application/xml")

    async def watch(request):
        page = PAGE_BY_PATH[request.path]
        return web.Response(text=render_watch_page(page, origin), content_type="text/html",
                            headers={"Content-Language": page.language})

    async def guide(request):
        page = PREVIEW_PAGES[request.path]
        return web.Response(text=render_local_guide(page, origin), content_type="text/html",
                            headers={"Content-Language": page.language})

    async def robots(request):
        # Let any crawler see noindex. No sitemap is advertised by a preview.
        return web.Response(text="User-agent: *\nAllow: /\n", content_type="text/plain")

    app.router.add_get("/", index)
    app.router.add_get("/video-watch.css", css)
    app.router.add_get("/video-sitemap.xml", sitemap)
    app.router.add_get("/robots.txt", robots)
    for path in PAGE_BY_PATH:
        app.router.add_get(path, watch)
    for path in PREVIEW_PAGES:
        app.router.add_get(path, guide)
    for filename in ("guide.css", "blog.css", "public-header.css", "public-header.js", "favicon.ico"):
        async def asset(request, filename=filename):
            return web.FileResponse(ROOT / "web" / filename)
        app.router.add_get("/" + filename, asset)
    for directory in ("assets", "icons"):
        app.router.add_static("/" + directory + "/", ROOT / "web" / directory, show_index=False)
    return app


def export_prototype(directory, origin=seo.DEFAULT_ORIGIN):
    """Write file-openable review HTML; canonical metadata stays unchanged."""
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    origin = seo.public_origin(origin)
    exported_paths = {
        "/": "index.html", "/video-watch.css": "video-watch.css",
        "/video-sitemap.xml": "video-sitemap.xml",
        **{page.path: page.path.lstrip("/") + "/index.html" for page in WATCH_PAGES},
    }

    def portable_html(html, relative_file):
        parent = Path(relative_file).parent.as_posix()
        for url, target in exported_paths.items():
            relative = posixpath.relpath(target, parent)
            html = html.replace(f'href="{url}"', f'href="{escape(relative, quote=True)}"')
        # Public guides are not copied into the review bundle. Only navigation
        # changes; absolute canonical/hreflang links and JSON-LD remain intact.
        for url in PREVIEW_PAGES:
            html = html.replace(f'href="{url}"', f'href="{escape(origin + url, quote=True)}"')
        return html

    (directory / "index.html").write_text(portable_html(index_html(), "index.html"), encoding="utf-8")
    shutil.copyfile(CSS_PATH, directory / "video-watch.css")
    (directory / "video-sitemap.xml").write_text(video_sitemap(origin, pages=WATCH_PAGES), encoding="utf-8")
    for page in WATCH_PAGES:
        relative_file = exported_paths[page.path]
        target = directory / relative_file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(portable_html(render_watch_page(page, origin), relative_file), encoding="utf-8")
    rows = "\n".join(
        f"| {page.language} | [{page.title}]({exported_paths[page.path]}) | `{origin + page.path}` |"
        for page in WATCH_PAGES
    )
    readme = '''# Nieopublikowany prototyp stron wideo Bractwa Krain

## Otwieranie

Rozpakuj całe archiwum, zachowując katalogi, i otwórz `index.html` w przeglądarce.
Style, wybór filmu oraz przełączanie języka korzystają z lokalnych plików.
Linki do istniejących poradników prowadzą do działającego bloga.

Odtwarzanie YouTube wymaga połączenia z internetem. Przy otwieraniu przez
`file://` przeglądarka może nie przekazać identyfikacji strony (HTTP Referer),
co może spowodować błąd odtwarzacza 153. W takim przypadku uruchom lokalny
serwer w katalogu rozpakowanego prototypu, jeśli masz zainstalowany Python:

```bash
python -m http.server 8765 --bind 127.0.0.1 --directory .
```

Następnie otwórz <http://127.0.0.1:8765/>. Możesz również użyć umieszczonego
pod każdym filmem odnośnika „Otwórz w YouTube” lub jego odpowiednika językowego.
Pełnego odtwarzania filmów w tym podglądzie nie zweryfikowano.

Źródło opisu błędu 153: [YouTube IFrame Player API — onError](https://developers.google.com/youtube/iframe_api_reference#onError).

## Zakres

Pakiet zawiera 12 stron, wspólny CSS oraz projekt mapy `video-sitemap.xml`.
Wszystkie pliki HTML zachowują `noindex`. Canonical, hreflang, dane JSON-LD
i mapa pokazują adresy docelowe. Cztery wersje RuneScape należą do zatwierdzonego
pilotażu; osiem wersji VAMPIR pozostaje nieopublikowanych. Ten eksport nie jest
pakietem do publikacji i zawiera szerszy katalog niż produkcyjna mapa wideo.
Mapa nie została zgłoszona do wyszukiwarek. Film i jego dźwięk pozostają
w oryginalnej wersji wydawcy; tłumaczenia dotyczą opisu oraz interfejsu strony.

## Mapa 12 stron

Odnośniki w kolumnie „Podgląd lokalny” prowadzą do plików w tym pakiecie.
Adresy w ostatniej kolumnie odpowiadają katalogowi: RuneScape — pilotaż, VAMPIR — propozycja.

| Język | Podgląd lokalny | Planowany canonical |
| --- | --- | --- |
''' + rows + "\n"
    (directory / "README.md").write_text(readme, encoding="utf-8")
    return directory


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8765, help="Local HTTP port (default: 8765)")
    parser.add_argument("--origin", default=seo.DEFAULT_ORIGIN, help="Proposed canonical origin; never read from a request Host")
    parser.add_argument("--export-dir", type=Path, help="Export file-openable noindex review HTML and exit")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.export_dir:
        destination = export_prototype(args.export_dir, args.origin)
        print(f"Exported 12 noindex watch-page previews: {destination}")
        print(f"Open {destination / 'index.html'} for layout and navigation.")
        print(f"For YouTube playback, try: python -m http.server {args.port} --bind 127.0.0.1 --directory {destination}")
        return
    web.run_app(create_preview_app(args.origin), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
