# -*- coding: utf-8 -*-
"""Определение сайта ролика по вкладкам: Rutube, аниме-сайты, скрытые сайты."""
import os
import sys
import types

for m in ["pystray"]:
    sys.modules.setdefault(m, types.ModuleType(m))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vlc_discord as vd  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print(("OK  " if ok else "FAIL"), name, "->", got)
    if not ok:
        fails.append(name)


H = vd.HIDDEN_SITES_DEFAULT
tabs = [("Почта", "https://mail.ru/"),
        ("Магическая битва 2 сезон 5 серия смотреть онлайн — AnimeGO", "https://animego.org/anime/jujutsu-5"),
        ("Как устроен двигатель — смотреть видео онлайн от «Гараж» в хорошем качестве", "https://rutube.ru/video/abc/")]
check("аниме — по словам", vd.match_tab("Магическая битва 2 сезон 5 серия", "", tabs, H), tabs[1][1])
check("rutube — целиком", vd.match_tab("Как устроен двигатель", "", tabs, H), tabs[2][1])
one = [tabs[0], ("Наруто: Ураганные хроники 120 серия — Jut.su", "https://jut.su/naruuto/episode-120.html")]
check("плеер с чужим названием — единственный видеосайт", vd.match_tab("Kodik Player", "", one, H), one[1][1])
check("скрытый сайт открыт — не гадаем",
      vd.match_tab("Kodik Player", "", one + [("x", "https://rt.pornhub.com/view")], H), None)
jo = [("YouTube", "https://www.youtube.com/"),
      ("Невероятные приключения ДжоДжо / JoJo no Kimyou na Bouken смотреть онлайн", "https://old.yummyani.me/catalog/item/jojo")]
check("падежи не мешают найти вкладку", vd.match_tab("Невероятное приключение ДжоДжо", "", jo, H), jo[1][1])
# Скриншот: смотрю на YummyAnime, а в Firefox открыта и серия на YouTube с тем же названием.
# Раньше бралась вкладка YouTube (совпала дословно): «Смотрит YouTube», её превью и длина 23:42.
jo2 = [("Невероятное приключение ДжоДжо 1 серия [озвучка] - YouTube", "https://www.youtube.com/watch?v=abcdefghijk"),
       ("Невероятные приключения ДжоДжо 1 сезон 5 серия смотреть онлайн — YummyAnime",
        "https://yummyanime.tv/catalog/item/jojo/video/5")]
check("без канала — не вкладка YouTube (YouTube первая)",
      vd.match_tab("Невероятное приключение ДжоДжо", "", jo2, H, skip_youtube=True), jo2[1][1])
check("без канала — не вкладка YouTube (YouTube вторая)",
      vd.match_tab("Невероятное приключение ДжоДжо", "", jo2[::-1], H, skip_youtube=True), jo2[1][1])
check("без канала и без другой вкладки — ничего",
      vd.match_tab("Невероятное приключение ДжоДжо", "", jo2[:1], H, skip_youtube=True), None)
check("ролик с каналом — вкладка YouTube как раньше",
      vd.match_tab("Невероятное приключение ДжоДжо 1 серия [озвучка]", "Канал", jo2, H), jo2[0][1])
check("YouTube: www, music, m, youtu.be",
      [vd.is_youtube(u) for u in ("https://www.youtube.com/watch?v=x", "https://music.youtube.com/watch?v=x",
                                   "https://m.youtube.com/x", "https://youtu.be/x")], [True] * 4)
check("не YouTube: yummyanime, notyoutube.com",
      [vd.is_youtube(u) for u in ("https://yummyanime.tv/x", "https://notyoutube.com/x", "")], [False] * 3)
real_tabs, vd.firefox_tabs = vd.firefox_tabs, lambda: jo2
vd.VIDEO_LINKS._find(("Невероятное приключение ДжоДжо", ""), "Firefox")
vd.firefox_tabs = real_tabs
got = vd.VIDEO_LINKS.cache.pop(("Невероятное приключение ДжоДжо", ""), {})
check("поиск ссылки: вкладка YummyAnime, без превью и длины с YouTube",
      (got.get("url"), got.get("page"), got.get("thumb"), got.get("length")),
      (jo2[1][1], jo2[1][0], None, None))
check("название сайта Rutube", vd.site_name("https://rutube.ru/video/abc/"), "Rutube")
check("название сайта Jut.su", vd.site_name("https://jut.su/x"), "Jut.su")
check("незнакомый сайт — адресом", vd.site_name("https://www.anime-sama.fr/x"), "anime-sama.fr")

# неизвестный сайт: пока ищем — скрыт, не нашли — показываем
tr = {"app": "Chrome", "title": "Какое-то аниме 3 серия", "artist": "", "album": ""}
cfg = {"hide_unknown_sites": True}
vd.VIDEO_LINKS.busy.add((tr["title"], ""))           # «ищем»
check("пока ищем — скрыто", vd.is_hidden_site(tr, cfg), True)
vd.VIDEO_LINKS.cache[(tr["title"], "")] = {"_t": 9e18}   # «не нашли»
check("не нашли — показываем", vd.is_hidden_site(tr, cfg), False)
check("слово из скрытых в названии — скрыто",
      vd.is_hidden_site(dict(tr, title="hentai 3"), cfg) if vd.VIDEO_LINKS.cache.setdefault(("hentai 3", ""), {"_t": 9e18}) else None, True)

# ── пиратские сайты: нормальное название вместо заголовка страницы ──
P = [("Смотреть Магическая битва 2 сезон 5 серия онлайн бесплатно в хорошем качестве HD 720 — AnimeGO",
      ("Магическая битва", "2 сезон · 5 серия", "AnimeGO")),
     ("Наруто: Ураганные хроники 120 серия — Jut.su", ("Наруто: Ураганные хроники", "120 серия", "Jut.su")),
     ("Во все тяжкие (2008) смотреть онлайн бесплатно в хорошем качестве HD 720", ("Во все тяжкие (2008)", "", None)),
     ("Сериал Во все тяжкие / Breaking Bad (2008) смотреть онлайн в HD 1080 на LordFilm",
      ("Во все тяжкие (2008)", "LordFilm", "LordFilm")),
     ("Фильм Дюна: Часть вторая (2024) смотреть онлайн бесплатно в HD 1080p - LordFilm",
      ("Дюна: Часть вторая (2024)", "LordFilm", "LordFilm")),
     ("Смотреть Ведьмак 3 сезон 2 серия онлайн бесплатно | HDrezka", ("Ведьмак", "3 сезон · 2 серия", "HDrezka")),
     ("Пацаны S04E03 смотреть онлайн — rezka.ag", ("Пацаны", "4 сезон · 3 серия", "HDrezka")),
     ("Атака титанов [ТВ-1] 1-25 серия смотреть онлайн в русской озвучке", ("Атака титанов [ТВ-1]", "", None)),
     ("Interstellar (2014) Watch Online Free Full HD", ("Interstellar (2014)", "", None))]
for raw, want in P:
    check("пират: " + want[0], (vd.pirate_fix(raw, "") or ())[:3], want)
check("YouTube с каналом — не трогаем", vd.pirate_fix("Rick Astley - Never Gonna Give You Up", "Rick Astley"), None)
check("обычный ролик без канала — не трогаем", vd.pirate_fix("Как устроен двигатель", ""), None)
win = ["Почта", "Смотреть Магическая битва 2 сезон 5 серия онлайн — AnimeGO"]
check("Kodik Player → вкладка браузера", vd.pirate_fix("Kodik Player", "", win)[:3],
      ("Магическая битва", "2 сезон · 5 серия", "AnimeGO"))
check("заглушка Edge → вкладка браузера", vd.pirate_fix("A site is playing media", "", ["Чужой (1979) смотреть онлайн — HDrezka"])[:3],
      ("Чужой (1979)", "HDrezka", "HDrezka"))
check("заглушка, вкладки не узнали — пропустить", vd.pirate_fix("A site is playing media", "", ["YouTube"])[0], "")
check("две разные вкладки — не угадываем", vd.page_for_player(["Дюна смотреть онлайн", "Чужой смотреть онлайн"]), "")
check("окно Edge", vd.tidy_window_title("Смотреть Ведьмак 3 сезон онлайн | HDrezka и ещё 3 страницы - Личный — Microsoft\u200b Edge"),
      "Смотреть Ведьмак 3 сезон онлайн | HDrezka")
check("окно Edge (англ.)", vd.tidy_window_title("Во все тяжкие (2008) смотреть онлайн and 2 more pages - Personal - Microsoft\u200b Edge"),
      "Во все тяжкие (2008) смотреть онлайн")
check("окно Chrome", vd.tidy_window_title("Дюна (2021) — LordFilm - Google Chrome"), "Дюна (2021) — LordFilm")
check("не браузер", vd.tidy_window_title("Блокнот"), "")

check("yummyani в заголовке", vd.pirate_fix("Невероятное приключение ДжоДжо 2 сезон 12 серия смотреть онлайн — old.yummyani.me", "")[:3],
      ("Невероятное приключение ДжоДжо", "2 сезон · 12 серия", "YummyAnime"))
check("сайт old.yummyani.me", vd.site_name("https://old.yummyani.me/catalog/item/jojo"), "YummyAnime")

# постер: выбор среди найденного (без сети)
check("постер: падежи не мешают", vd._pick([(("Невероятные приключения ДжоДжо", "JoJo no Kimyou na Bouken"), "2012", "A"),
                                           (("ДжоДжо: Золотой ветер", None), "2018", "B")],
                                          "Невероятное приключение ДжоДжо", ""), "A")
check("постер: год решает", vd._pick([(("Дюна",), "1984", "old"), (("Дюна",), "2021", "new")], "Дюна", "2021"), "new")
check("постер: чужое — не берём", vd._pick([(("Дюна: Пророчество",), "2024", "x")], "Дюна", ""), None)
# постер из Википедии — на ответах в её формате (без сети)
_real = vd._get_json
calls = []


def fake_wiki(url, timeout=6):
    calls.append(url)
    if "generator=search" in url:
        return {"query": {"pages": {
            "1": {"index": 1, "title": "Дюна (роман)", "pageprops": {"page_image": "Dune-book.jpg"}},
            "2": {"index": 2, "title": "Дюна (фильм, 1984)", "pageprops": {"page_image": "Dune1984.jpg"}},
            "3": {"index": 3, "title": "Дюна (фильм, 2021)", "pageprops": {"page_image": "Dune2021.jpg"}},
            "4": {"index": 4, "title": "Вильнёв, Дени", "pageprops": {"page_image_free": "Villeneuve.jpg"}}}}}
    f = urllib.parse.unquote(url.split("titles=")[1])
    return {"query": {"pages": {"-1": {"imageinfo": [{"thumburl": "https://upload.wikimedia.org/x/600px-"
                                                                  + f.split(":")[1] + "?utm=1"}]}}}}


import urllib.parse  # noqa: E402
vd._get_json = fake_wiki
check("Википедия: фильм нужного года, не роман", vd.wiki_poster("Дюна", "2021"),
      "https://upload.wikimedia.org/x/600px-Dune2021.jpg")
check("Википедия: не нашли подходящее — ничего", vd.wiki_poster("Пацаны", ""), None)
vd._get_json = _real

vd.TITLE_POSTERS.cache[("Ведьмак", "HDrezka")] = "https://example.com/witcher.jpg"

pt = {"app": "Edge", "title": "Ведьмак", "artist": "3 сезон · 2 серия", "album": "", "playing": True,
      "time": 10, "length": 0, "src": "msedge", "pirate": True, "site": "HDrezka", "page": "x"}
a = vd.build_video_activity(pt, {})
check("карточка: Смотрит HDrezka", a["name"], "HDrezka")
check("карточка: название", a["details"], "Ведьмак")
check("карточка: серия", a["state"], "3 сезон · 2 серия")
check("карточка: нет превью — постер", a["assets"].get("large_image"), "https://example.com/witcher.jpg")
check("карточка: постер главнее картинки сайта", vd.build_video_activity(pt, {}, thumb="https://example.com/ad.jpg")
      ["assets"]["large_image"], "https://example.com/witcher.jpg")
# как на скриншоте: название от сайта уже чистое, сайт узнали по вкладке Firefox
ff = {"app": "Firefox", "title": "Невероятное приключение ДжоДжо", "artist": "", "album": "", "playing": False,
      "time": 47, "length": 0, "src": "firefox"}
vd.VIDEO_LINKS.cache[(ff["title"], "")] = {"url": "https://old.yummyani.me/catalog/item/jojo", "src": "вкладка Firefox"}
vd.TITLE_POSTERS.cache[(ff["title"], "YummyAnime")] = "https://shikimori.io/system/animes/original/14719.jpg"
fa = vd.build_video_activity(ff, {}, thumb="https://example.com/ad.jpg")
check("Firefox + YummyAnime: Смотрит YummyAnime", fa["name"], "YummyAnime")
check("Firefox + YummyAnime: постер, а не картинка сайта", fa["assets"]["large_image"],
      "https://shikimori.io/system/animes/original/14719.jpg")
check("Firefox + YummyAnime: вместо «Firefox» — сайт", fa["state"], "⏸ На паузе · YummyAnime")
vd.VIDEO_LINKS.cache[(ff["title"], "")]["page"] = jo2[1][0]
fb = vd.build_video_activity(dict(ff, playing=True), {"badge": "app"})
check("Firefox + YummyAnime: серия из заголовка вкладки", fb["state"], "1 сезон · 5 серия")
check("Firefox + YummyAnime: значок сайта, а не YouTube", "yummyani.me" in fb["assets"].get("small_image", ""), True)
check("Firefox + YummyAnime: кнопка ведёт на серию", fb["buttons"][0]["url"], "https://old.yummyani.me/catalog/item/jojo")
yt = {"app": "Firefox", "title": "Какой-то ролик", "artist": "Канал", "album": "", "playing": True,
      "time": 1, "length": 0, "src": "firefox"}
vd.VIDEO_LINKS.cache[("Какой-то ролик", "Канал")] = {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                                    "thumb": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hq720.jpg"}
check("YouTube: постер не ищем", vd.TITLE_POSTERS.wanted(yt), False)
check("YouTube: превью ролика", vd.build_video_activity(yt, {})["assets"]["large_image"],
      "https://i.ytimg.com/vi/dQw4w9WgXcQ/hq720.jpg")
check("карточка: Кинопоиск, а не YouTube", a["buttons"][0]["label"], "🎬 На Кинопоиске")

print("ИТОГ:", "ошибок нет" if not fails else f"ошибки: {fails}")
sys.exit(1 if fails else 0)
