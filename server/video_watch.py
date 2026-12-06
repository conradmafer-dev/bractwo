"""Official video watch pages with an explicit, four-language publication catalog.

Source video facts come from blog_video.VIDEOS. Localized editorial copy is kept
separate from the unchanged publisher video. Preview rendering stays noindex;
production explicitly renders only PUBLISHED_WATCH_PAGES as indexable.
"""
from __future__ import annotations

from dataclasses import dataclass
from html import escape
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

if __package__:
    from .blog_video import VIDEOS
    from . import seo
else:
    from blog_video import VIDEOS
    import seo


LANGUAGES = ("pl", "en", "es", "pt-BR")
PREFIXES = {"pl": "/wideo/", "en": "/en/videos/", "es": "/es/videos/", "pt-BR": "/pt-br/videos/"}
GUIDES = {
    "runescape_return": "/blog/runescape-3-czy-osrs-od-czego-zaczac",
    "vampir_carnage": "/blog/vampir-swiat-klasy-mechaniki",
    "vampir_akasha": "/blog/vampir-swiat-klasy-mechaniki",
}
SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
VIDEO_NS = "http://www.google.com/schemas/sitemap-video/1.1"
XHTML_NS = "http://www.w3.org/1999/xhtml"
ET.register_namespace("", SITEMAP_NS)
ET.register_namespace("video", VIDEO_NS)
ET.register_namespace("xhtml", XHTML_NS)


@dataclass(frozen=True)
class WatchPage:
    key: str
    language: str
    path: str
    title: str
    description: str
    context: str
    watch_for: tuple[str, ...]
    limits: str
    guide_label: str

    @property
    def video(self):
        return VIDEOS[self.key]

    @property
    def guide_path(self):
        return seo.BLOG_LANGUAGE_PATHS[GUIDES[self.key]][self.language]


def _read_content():
    data = json.loads(Path(__file__).with_name("video_watch_content.json").read_text(encoding="utf-8"))
    if set(data["labels"]) != set(LANGUAGES) or set(data["videos"]) != set(GUIDES):
        raise ValueError("The watch catalog requires three videos and four languages")
    pages = []
    for key, translations in data["videos"].items():
        if set(translations) != set(LANGUAGES):
            raise ValueError(f"Incomplete watch translations: {key}")
        for language in LANGUAGES:
            copy = translations[language]
            if not re.fullmatch(re.escape(PREFIXES[language]) + r"[a-z0-9]+(?:-[a-z0-9]+)*", copy["path"]):
                raise ValueError(f"Invalid watch path: {copy['path']}")
            text_fields = ("title", "description", "context", "limits", "guide_label")
            if any(not isinstance(copy.get(name), str) or not copy[name].strip() for name in text_fields):
                raise ValueError(f"Missing watch copy: {key}/{language}")
            if (not isinstance(copy.get("watch_for"), list) or not copy["watch_for"]
                    or any(not isinstance(item, str) or not item.strip() for item in copy["watch_for"])):
                raise ValueError(f"Missing viewing notes: {key}/{language}")
            pages.append(WatchPage(key=key, language=language, **{**copy, "watch_for": tuple(copy["watch_for"])}))
    if len({page.path for page in pages}) != len(pages):
        raise ValueError("Duplicate watch URL")
    return data["labels"], tuple(pages)


LABELS, WATCH_PAGES = _read_content()
PAGE_BY_PATH = {page.path: page for page in WATCH_PAGES}

# Approved on 6 December 2026: start with the RuneScape video in all four
# languages. VAMPIR entries remain available only in the local preview.
PUBLISHED_VIDEO_KEYS = ("runescape_return",)
PUBLISHED_WATCH_PAGES = tuple(page for page in WATCH_PAGES if page.key in PUBLISHED_VIDEO_KEYS)
PUBLISHED_PAGE_BY_PATH = {page.path: page for page in PUBLISHED_WATCH_PAGES}
if any({page.language for page in PUBLISHED_WATCH_PAGES if page.key == key} != set(LANGUAGES)
       for key in PUBLISHED_VIDEO_KEYS):
    raise ValueError("Every published video requires all four languages")


def alternatives(page):
    return {other.language: other.path for other in WATCH_PAGES if other.key == page.key}


def _json_script(value):
    payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def structured_data(page, origin=seo.DEFAULT_ORIGIN):
    origin = seo.public_origin(origin)
    canonical = origin + page.path
    video = page.video
    video_id = canonical + "#video"
    webpage_id = canonical + "#webpage"
    return {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebPage", "@id": webpage_id, "url": canonical,
                "name": page.title, "description": page.description,
                "inLanguage": seo.PUBLIC_LANGUAGES[page.language].tag,
                "isPartOf": {"@id": origin + "/#website"},
                "mainEntity": {"@id": video_id},
                "primaryImageOfPage": {"@type": "ImageObject", "url": video.thumbnail_url},
                "breadcrumb": {"@id": canonical + "#breadcrumb"},
            },
            {
                "@type": "VideoObject", "@id": video_id,
                "name": page.title, "alternateName": video.name,
                "description": page.description,
                "thumbnailUrl": video.thumbnail_url,
                "uploadDate": video.upload_date, "duration": video.duration,
                "embedUrl": video.embed_url, "url": canonical,
                "sameAs": video.watch_url,
                "author": {"@type": "Organization", "name": video.author, "url": video.author_url},
                "mainEntityOfPage": {"@id": webpage_id},
                "isPartOf": {"@id": webpage_id},
            },
            {
                "@type": "BreadcrumbList", "@id": canonical + "#breadcrumb",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": LABELS[page.language]["blog"],
                     "item": origin + seo.BLOG_INDEXES[page.language].path},
                    {"@type": "ListItem", "position": 2, "name": page.title, "item": canonical},
                ],
            },
        ],
    }


def metadata_head(page, origin=seo.DEFAULT_ORIGIN, *, indexable=False):
    """The local preview and public pages share metadata, with explicit robots mode."""
    origin = seo.public_origin(origin)
    canonical = origin + page.path
    video = page.video
    locale = seo.PUBLIC_LANGUAGES[page.language]
    robots = "index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1" if indexable else "noindex, follow"
    lines = [
        f"<title>{escape(page.title)} | Bractwo Krain</title>",
        f'<meta name="description" content="{escape(page.description, quote=True)}">',
        f'<meta name="robots" content="{robots}">',
        f'<link rel="canonical" href="{escape(canonical, quote=True)}">',
    ]
    for language, path in alternatives(page).items():
        lines.append(f'<link rel="alternate" hreflang="{language}" href="{escape(origin + path, quote=True)}">')
    attributes = [
        ("property", "og:type", "video.other"),
        ("property", "og:site_name", "Bractwo Krain"),
        ("property", "og:locale", locale.open_graph),
        ("property", "og:title", page.title),
        ("property", "og:description", page.description),
        ("property", "og:url", canonical),
        ("property", "og:image", video.thumbnail_url),
        ("property", "og:image:alt", LABELS[page.language]["thumbnail"].format(title=page.title)),
        ("property", "og:video", video.embed_url),
        ("property", "og:video:secure_url", video.embed_url),
        ("property", "og:video:type", "text/html"),
        ("property", "og:video:width", "960"),
        ("property", "og:video:height", "540"),
        ("name", "twitter:card", "summary_large_image"),
        ("name", "twitter:title", page.title),
        ("name", "twitter:description", page.description),
        ("name", "twitter:image", video.thumbnail_url),
        ("name", "twitter:image:alt", LABELS[page.language]["thumbnail"].format(title=page.title)),
    ]
    attributes.extend(("property", "og:locale:alternate", seo.PUBLIC_LANGUAGES[language].open_graph)
                      for language in LANGUAGES if language != page.language)
    lines.extend(f'<meta {kind}="{name}" content="{escape(value, quote=True)}">' for kind, name, value in attributes)
    lines.append(f'<script type="application/ld+json">{_json_script(structured_data(page, origin))}</script>')
    return "\n".join(lines)


def watch_links(language, *, pages=None):
    """Link only published pages unless the local preview passes its catalog."""
    pages = PUBLISHED_WATCH_PAGES if pages is None else pages
    items = "".join(f'<li><a href="{escape(page.path, quote=True)}">{escape(page.title)}</a></li>'
                    for page in pages if page.language == language)
    if not items:
        return ""
    return f'<section class="watch-discovery related"><h2>{escape(LABELS[language]["videos"])}</h2><ul>{items}</ul></section>'


def discovery_links_for(page):
    """Relevant links for published guides and indexes, never pending videos."""
    is_index = page.path == seo.BLOG_INDEXES.get(page.language, seo.BLOG_PAGE).path
    pages = tuple(watch for watch in PUBLISHED_WATCH_PAGES
                  if watch.language == page.language and (is_index or watch.guide_path == page.path))
    return watch_links(page.language, pages=pages)


def render_watch_page(page, origin=seo.DEFAULT_ORIGIN, *, indexable=False):
    labels = LABELS[page.language]
    video = page.video
    switch = "".join(
        f'<a href="{escape(path, quote=True)}" hreflang="{language}" lang="{language}"'
        + (' aria-current="page"' if language == page.language else "")
        + f'>{language.upper()}</a>' for language, path in alternatives(page).items()
    )
    notes = "".join(f"<li>{escape(note)}</li>" for note in page.watch_for)
    related = [f'<li><a href="{escape(page.guide_path, quote=True)}">{escape(page.guide_label)}</a></li>']
    for other in WATCH_PAGES:
        if other.language == page.language and other.key != page.key and other.key.startswith("vampir") and page.key.startswith("vampir"):
            related.append(f'<li><a href="{escape(other.path, quote=True)}">{escape(other.title)}</a></li>')
    source_date = video.upload_date[:10]
    source_offset = "UTC" + video.upload_date[-6:]
    return f'''<!doctype html>
<html lang="{page.language}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#10231e">
  {metadata_head(page, origin, indexable=indexable)}
  <link rel="stylesheet" href="/video-watch.css">
</head>
<body>
  <a class="skip-link" href="#watch-player">{escape(labels["skip"])}</a>
  <header class="watch-header">
    <a class="watch-brand" href="{seo.BLOG_INDEXES[page.language].path}">BRACTWO <span>KRAIN</span></a>
    <nav class="watch-languages" aria-label="{escape(labels["language"], quote=True)}">{switch}</nav>
  </header>
  <main class="watch-main">
    <div class="watch-title">
      <p class="watch-eyebrow">{escape(labels["videos"])} · {escape(video.author)}</p>
      <h1>{escape(page.title)}</h1>
      <p class="watch-meta"><a href="{escape(video.author_url, quote=True)}">{escape(video.author)}</a><span>{escape(labels["duration"])}: {escape(video.duration_label)}</span><span>{escape(labels["published"])}: <time datetime="{escape(video.upload_date, quote=True)}">{escape(source_date)}</time> <small>({escape(source_offset)})</small></span></p>
    </div>
    <figure class="watch-video">
      <iframe id="watch-player" src="{escape(video.embed_url, quote=True)}" title="{escape(page.title, quote=True)}" width="960" height="540" loading="eager" allow="encrypted-media; fullscreen; picture-in-picture" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>
      <figcaption>{escape(labels["original"])}: <span>{escape(video.name)}</span></figcaption>
    </figure>
    <p class="watch-description">{escape(page.description)}</p>
    <p class="watch-source-links"><a href="{escape(video.watch_url, quote=True)}">{escape(labels["youtube"])}</a><a href="{escape(video.source_url, quote=True)}">{escape(labels["source"])}</a></p>
    <div class="watch-details">
      <section><h2>{escape(labels["context"])}</h2><p>{escape(page.context)}</p><p>{escape(page.limits)}</p></section>
      <section><h2>{escape(labels["watch_for"])}</h2><ul>{notes}</ul></section>
    </div>
    <p class="watch-version">{escape(labels["version"])}</p>
    <section class="watch-related"><h2>{escape(labels["next"])}</h2><ul>{"".join(related)}</ul></section>
  </main>
  <footer class="watch-footer"><p>{escape(labels["credit"].format(author=video.author))}</p><a href="{seo.BLOG_INDEXES[page.language].path}">{escape(labels["blog"])}</a></footer>
</body>
</html>
'''


def duration_seconds(value):
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value)
    if not match or not any(match.groups()):
        raise ValueError("Expected an ISO 8601 video duration")
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    total = hours * 3600 + minutes * 60 + seconds
    if not 1 <= total <= 28800:
        raise ValueError("Video duration is outside Google's sitemap range")
    return total


def video_sitemap(origin=seo.DEFAULT_ORIGIN, *, pages=None):
    """Only published watch URLs by default; preview passes its full catalog."""
    origin = seo.public_origin(origin)
    pages = PUBLISHED_WATCH_PAGES if pages is None else pages
    root = ET.Element(f"{{{SITEMAP_NS}}}urlset")
    for page in pages:
        url = ET.SubElement(root, f"{{{SITEMAP_NS}}}url")
        ET.SubElement(url, f"{{{SITEMAP_NS}}}loc").text = origin + page.path
        for language, path in alternatives(page).items():
            ET.SubElement(url, f"{{{XHTML_NS}}}link", rel="alternate", hreflang=language, href=origin + path)
        video = ET.SubElement(url, f"{{{VIDEO_NS}}}video")
        for name, value in (
            ("thumbnail_loc", page.video.thumbnail_url), ("title", page.title),
            ("description", page.description), ("player_loc", page.video.embed_url),
            ("duration", str(duration_seconds(page.video.duration))), ("publication_date", page.video.upload_date),
        ):
            ET.SubElement(video, f"{{{VIDEO_NS}}}{name}").text = value
    return ET.tostring(root, encoding="unicode", xml_declaration=True) + "\n"
