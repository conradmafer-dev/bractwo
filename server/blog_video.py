"""Verified official videos: one source for visible players and VideoObject data."""
from dataclasses import dataclass
from html import escape


VIDEO_MARKER = "<!-- ARTICLE_VIDEOS -->"


@dataclass(frozen=True)
class BlogVideo:
    youtube_id: str
    name: str
    upload_date: str
    duration: str
    duration_label: str
    author: str
    author_url: str
    source_url: str
    headings: dict[str, str]
    descriptions: dict[str, str]

    @property
    def watch_url(self):
        return f"https://www.youtube.com/watch?v={self.youtube_id}"

    @property
    def embed_url(self):
        return f"https://www.youtube-nocookie.com/embed/{self.youtube_id}"

    @property
    def thumbnail_url(self):
        return f"https://i.ytimg.com/vi/{self.youtube_id}/hqdefault.jpg"


VIDEOS = {
    "runescape_return": BlogVideo(
        "Xxy5QE9gJ0o", "There’s Never Been A Better Time to Return Home",
        "2026-12-02T05:07:16-08:00", "PT20M27S", "20:27", "RuneScape",
        "https://www.youtube.com/@runescape",
        "https://rs.runescape.com/news/19750-everything-you-need-to-know-about-returning-to-runescape",
        {
            "pl": "Powrót do RuneScape: Remastered Journey i Adventure Guide",
            "en": "Returning to RuneScape: Remastered Journey and Adventure Guide",
            "es": "Volver a RuneScape: Remastered Journey y Adventure Guide",
            "pt-BR": "Voltando ao RuneScape: Remastered Journey e Adventure Guide",
        },
        {
            "pl": "Oficjalny materiał RuneScape z 2 grudnia 2026 przedstawia Remastered Journey, Adventure Guide i zmiany dla nowych oraz wracających graczy. Uzupełnia porównanie o aktualny obraz RS3.",
            "en": "This official RuneScape video from 2 December 2026 presents the Remastered Journey, the Adventure Guide and changes for new and returning players. It adds a current look at RS3 to the comparison.",
            "es": "Este vídeo oficial de RuneScape, publicado el 2 de diciembre de 2026, presenta Remastered Journey, Adventure Guide y cambios para jugadores nuevos y veteranos que regresan. Complementa la comparación con una mirada actual a RS3.",
            "pt-BR": "Este vídeo oficial do RuneScape, publicado em 2 de dezembro de 2026, apresenta Remastered Journey, Adventure Guide e mudanças para jogadores novos e veteranos que estão voltando. Ele complementa a comparação com uma visão atual do RS3.",
        },
    ),
    "vampir_carnage": BlogVideo(
        "1xS7pl8jhB8", "[VAMPIR] Class Introduction | Carnage",
        "2026-08-26T18:58:37-07:00", "PT0M44S", "0:44", "VAMPIR",
        "https://www.youtube.com/@VAMPIRofficial_gb",
        "https://vampirgb.netmarble.com/en/gameinfo/classall",
        {
            "pl": "Carnage — oficjalna prezentacja klasy",
            "en": "Carnage — official class showcase",
            "es": "Carnage — presentación oficial de la clase",
            "pt-BR": "Carnage — apresentação oficial da classe",
        },
        {
            "pl": "Krótka prezentacja Carnage z oficjalnego globalnego kanału VAMPIR. Zobacz wygląd klasy, broń palną i animacje walki, zanim wybierzesz postać walczącą na dystans.",
            "en": "A short Carnage showcase from the official global VAMPIR channel. See the class design, firearms and combat animations before choosing a ranged character.",
            "es": "Una breve presentación de Carnage del canal global oficial de VAMPIR. Observa el diseño de la clase, las armas de fuego y las animaciones de combate antes de elegir un personaje a distancia.",
            "pt-BR": "Uma breve apresentação de Carnage do canal global oficial de VAMPIR. Veja o visual da classe, as armas de fogo e as animações de combate antes de escolher um personagem de longo alcance.",
        },
    ),
    "vampir_akasha": BlogVideo(
        "Z2fqKgOjgE4", "[VAMPIR] Class Introduction | Akasha",
        "2026-08-30T18:59:09-07:00", "PT0M45S", "0:45", "VAMPIR",
        "https://www.youtube.com/@VAMPIRofficial_gb",
        "https://vampirgb.netmarble.com/en/gameinfo/classall",
        {
            "pl": "Akasha — oficjalna prezentacja klasy",
            "en": "Akasha — official class showcase",
            "es": "Akasha — presentación oficial de la clase",
            "pt-BR": "Akasha — apresentação oficial da classe",
        },
        {
            "pl": "Krótka prezentacja Akashy z oficjalnego globalnego kanału VAMPIR. Przyjrzyj się tonfom z ostrzami i animacjom walki w zwarciu, aby porównać ten styl ze strzelcem Carnage.",
            "en": "A short Akasha showcase from the official global VAMPIR channel. Look at the bladed tonfas and close-combat animations to compare this style with the ranged Carnage class.",
            "es": "Una breve presentación de Akasha del canal global oficial de VAMPIR. Observa las tonfas con cuchillas y las animaciones de combate cuerpo a cuerpo para comparar este estilo con Carnage.",
            "pt-BR": "Uma breve apresentação de Akasha do canal global oficial de VAMPIR. Observe as tonfas com lâminas e as animações de combate corpo a corpo para comparar esse estilo com Carnage.",
        },
    ),
}

VIDEO_GROUPS = {
    "runescape_return": ("runescape_return",),
    "vampir_classes": ("vampir_carnage", "vampir_akasha"),
}

VIDEO_LABELS = {
    "pl": {
        "heading": "Oficjalne filmy", "intro": "Obejrzyj materiały twórców gry. Opisy poniżej przygotowaliśmy po polsku; filmy pozostają w oryginalnej wersji.",
        "watch": "Otwórz film w YouTube", "source": "Oficjalna strona gry", "published": "Publikacja filmu", "length": "Czas",
        "runescape_return": "Materiał dotyczy RuneScape 3. Porównanie z OSRS znajdziesz w pozostałych częściach poradnika.",
        "vampir_classes": "Te prezentacje z sierpnia 2026 pokazują wygląd i styl walki. Nie są aktualnym testem balansu ani rankingiem PvE lub PvP.",
    },
    "en": {
        "heading": "Official videos", "intro": "Watch videos from the game's creators. The notes below are in English; the videos are presented in their original versions.",
        "watch": "Watch on YouTube", "source": "Official game website", "published": "Video published", "length": "Length",
        "runescape_return": "This video covers RuneScape 3. The other sections of this guide compare it with OSRS.",
        "vampir_classes": "These August 2026 showcases illustrate class design and combat style. They are not current balance tests or PvE or PvP rankings.",
    },
    "es": {
        "heading": "Vídeos oficiales", "intro": "Mira los vídeos de los creadores del juego. Las explicaciones están en español; los vídeos se presentan en su versión original.",
        "watch": "Ver en YouTube", "source": "Web oficial del juego", "published": "Publicación del vídeo", "length": "Duración",
        "runescape_return": "Este vídeo trata sobre RuneScape 3. Las demás secciones de la guía lo comparan con OSRS.",
        "vampir_classes": "Estas presentaciones de agosto de 2026 muestran el diseño y el estilo de combate. No son pruebas del equilibrio actual ni clasificaciones de PvE o PvP.",
    },
    "pt-BR": {
        "heading": "Vídeos oficiais", "intro": "Assista aos vídeos dos criadores do jogo. As explicações estão em português do Brasil; os vídeos são apresentados em sua versão original.",
        "watch": "Assistir no YouTube", "source": "Site oficial do jogo", "published": "Publicação do vídeo", "length": "Duração",
        "runescape_return": "Este vídeo é sobre RuneScape 3. As outras seções do guia fazem a comparação com OSRS.",
        "vampir_classes": "Estas apresentações de agosto de 2026 mostram o visual e o estilo de combate. Não são testes do balanceamento atual nem rankings de PvE ou PvP.",
    },
}


def video_nodes(group, language, canonical):
    """Use source upload dates and embed URLs, never a watch page as contentUrl."""
    nodes = []
    for key in VIDEO_GROUPS.get(group, ()):
        video = VIDEOS[key]
        nodes.append({
            "@type": "VideoObject", "@id": canonical + "#video-" + video.youtube_id,
            "name": video.name, "description": video.descriptions[language],
            "thumbnailUrl": video.thumbnail_url, "uploadDate": video.upload_date,
            "duration": video.duration, "embedUrl": video.embed_url, "url": video.watch_url,
            "author": {"@type": "Organization", "name": video.author, "url": video.author_url},
            "isPartOf": {"@id": canonical + "#article"},
        })
    return nodes


def render_video_section(group, language):
    if not group:
        return ""
    labels = VIDEO_LABELS[language]
    cards = []
    for key in VIDEO_GROUPS[group]:
        video = VIDEOS[key]
        cards.append(f'''<figure class="article-video" id="video-{video.youtube_id}">
  <iframe src="{video.embed_url}" title="{escape(video.name, quote=True)}" width="560" height="315" loading="lazy" allow="encrypted-media; fullscreen; picture-in-picture" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>
  <figcaption>
    <h3>{escape(video.headings[language])}</h3>
    <p class="article-video__description">{escape(video.descriptions[language])}</p>
    <p class="article-video__meta"><a href="{video.author_url}">{escape(video.author)}</a> · {escape(labels["published"])}: <time datetime="{video.upload_date}">{video.upload_date[:10]}</time> · {escape(labels["length"])}: {video.duration_label}</p>
    <p class="article-video__links"><a href="{video.watch_url}">{escape(labels["watch"])}</a> · <a href="{video.source_url}">{escape(labels["source"])}</a></p>
  </figcaption>
</figure>''')
    return f'''<section class="article-videos" id="official-videos" aria-labelledby="official-videos-title">
  <h2 id="official-videos-title">{escape(labels["heading"])}</h2>
  <p class="article-videos__intro">{escape(labels["intro"])}</p>
  <div class="article-videos__list">{"".join(cards)}</div>
  <p class="article-videos__note">{escape(labels[group])}</p>
</section>'''
