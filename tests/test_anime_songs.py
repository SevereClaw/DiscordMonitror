# -*- coding: utf-8 -*-
"""Песня из аниме: опенинг/эндинг по базе AnimeThemes → «OP 1 · Магическая битва» в статусе.
Ответы — в формате их GraphQL (graphql.animethemes.moe; схема — animethemes-server/graphql);
в конце — живой запрос для сведения."""
import json
import os
import sys
import tempfile
import time
import types
import urllib.error

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="md-test-")
for m in ["pystray"]:
    sys.modules.setdefault(m, types.ModuleType(m))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vlc_discord as vd  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print(("OK  " if ok else "FAIL"), name, "->", repr(got)[:120])
    if not ok:
        fails.append(name)


def anime(name, slug, year, mal=0, english=None):
    nodes = [{"site": "ANILIST", "externalId": 113415}] + ([{"site": "MAL", "externalId": mal}] if mal else [])
    return {"title": {"romaji": name, "english": english, "native": None}, "slug": slug, "year": year,
            "resources": {"nodes": nodes}}


def theme(kind, seq, an):
    return {"type": kind, "sequence": seq, "anime": an}


def perf(name, native=None, as_=None):
    return {"as": as_, "artist": {"name": {"main": name, "native": native}}}


def song(romaji, native, perfs, themes):
    return {"title": {"romaji": romaji, "native": native}, "performances": perfs, "animethemes": themes}


JJK = anime("Jujutsu Kaisen", "jujutsu_kaisen", 2020, 40748, "JUJUTSU KAISEN")
KAIKAI = song("Kaikai Kitan", "廻廻奇譚", [perf("Eve")], [theme("OP", 1, JJK)])
COVER = song("Kaikai Kitan", None, [perf("Some Cover Band")], [theme("ED", 3, anime("Other", "other", 2022, 1))])
KICK = song("KICK BACK", None, [perf("Kenshi Yonezu", "米津玄師")],
            [theme("OP", None, anime("Chainsaw Man", "chainsaw_man", 2022, 44511))])
LOOP = song("Kyō mo Sakura", None, [perf("Sumire Uesaka", None, "Nyaruko")],
            [theme("ED", 2, anime("Late Show", "late", 2015)), theme("ED", 1, anime("First Show", "first", 2012)),
             theme("OP", 1, anime("First Show", "first", 2012))])
INSERT = song("Sono Chi no Kioku", None, [perf("JO☆STARS")], [theme("IN", 1, anime("JoJo", "jojo", 2016, 31933))])
SONGS = [COVER, KAIKAI, KICK, LOOP, INSERT]

pick = vd.anime_song_pick
check("та же песня, тот же исполнитель", pick(SONGS, "Eve", "Kaikai Kitan"),
      {"kind": "OP 1", "anime": "JUJUTSU KAISEN", "slug": "jujutsu_kaisen", "mal": 40748})
check("японское название из базы — без ромадзи", (pick(SONGS, "Eve", "廻廻奇譚") or {}).get("mal"), 40748)
check("японское имя из базы — без ромадзи", (pick(SONGS, "米津玄師", "KICK BACK") or {}).get("anime"), "Chainsaw Man")
check("чужой исполнитель с тем же названием — не берём", pick([COVER], "Eve", "Kaikai Kitan"), None)
check("исполнителя нет — не угадываем", pick(SONGS, "", "Kaikai Kitan"), None)
check("приписка (TV Size)", (pick(SONGS, "Eve", "Kaikai Kitan (TV Size)") or {}).get("kind"), "OP 1")
check("регистр и знаки", (pick(SONGS, "eve", "kaikai-kitan!") or {}).get("mal"), 40748)
check("имя в другом порядке", (pick(SONGS, "Yonezu Kenshi", "Kick Back") or {}).get("anime"), "Chainsaw Man")
check("без номера — просто OP", (pick(SONGS, "Kenshi Yonezu", "KICK BACK") or {}).get("kind"), "OP")
check("feat. в исполнителе", (pick(SONGS, "Kenshi Yonezu feat. someone", "KICK BACK") or {}).get("kind"), "OP")
check("долгота: Kyou = Kyō", (pick(SONGS, "Sumire Uesaka", "Kyou mo Sakura") or {}).get("anime"), "First Show")
check("самое раннее аниме, опенинг раньше эндинга", (pick(SONGS, "Sumire Uesaka", "Kyō mo Sakura") or {}).get("kind"),
      "OP 1")
check("исполнитель — персонаж («as»)", (pick(SONGS, "Nyaruko", "Kyō mo Sakura") or {}).get("kind"), "OP 1")
check("вставка — Insert", (pick(SONGS, "JO☆STARS", "Sono Chi no Kioku") or {}).get("kind"), "Insert 1")
check("другое название — нет", pick(SONGS, "Eve", "Dramaturgy"), None)
P5 = song("BREAK IN TO BREAK OUT", None, [], [theme("OP", 1, anime("Persona 5 the Animation", "persona5", 2018, 36023))])
HERO = song("Hero", None, [], [theme("ED", 1, anime("Some Show", "some", 2010, 1))])
check("исполнитель в базе не записан — длинное название целиком", (pick([P5], "Lyn", "Break in to Break out") or {}).get("mal"),
      36023)
check("…версия в скобках — та же песня", (pick([P5], "Lyn", "Break in to Break out (TV Size)") or {}).get("mal"), 36023)
check("…но не ремикс", pick([P5], "Lyn", "Break in to Break out - Remix"), None)
check("…и не короткое название", pick([HERO], "Anyone", "Hero"), None)
check("мусор в ответе не мешает", pick([None, {"title": None}, {"title": {}}, KAIKAI], "Eve", "Kaikai Kitan")["mal"],
      40748)

# японское название и имя — через ромадзи (чтение даёт Windows; здесь — как она отвечает)
READ = {"廻廻奇譚": [("廻廻奇譚", "かいかいきたん", True)], "米津玄師": [("米津", "よねづ", True), ("玄師", "けんし", True)],
        "ＫＩＣＫ ＢＡＣＫ": [("ＫＩＣＫ", "", True), ("　", "", False), ("ＢＡＣＫ", "", True)]}
real_words = vd._ja_words
vd._ja_words = lambda text: READ[text]
vd.romaji.cache_clear()
NO_NATIVE = [song("Kaikai Kitan", None, [perf("Eve")], [theme("OP", 1, JJK)]),
             song("KICK BACK", None, [perf("Kenshi Yonezu")], KICK["animethemes"])]
check("японское название → ромадзи", (pick(NO_NATIVE, "Eve", "廻廻奇譚") or {}).get("mal"), 40748)
check("японское имя → ромадзи", (pick(NO_NATIVE, "米津玄師", "KICK BACK") or {}).get("anime"), "Chainsaw Man")

# ── поиск в фоне: AnimeThemes (GraphQL) → русское название с Shikimori ──
calls = []
gql = []
answers = {}


def fake_json(url, timeout=6):
    calls.append(url)
    for part, ans in answers.items():
        if isinstance(part, str) and part in url:
            if isinstance(ans, Exception):
                raise ans
            return ans
    raise AssertionError(url)


def fake_gql(query, variables):
    gql.append((query, variables))
    key = ("search" if "search(" in query else "native" if "titleNative" in query else "romaji",
           next(iter(variables.values())))
    ans = answers.get(key, [])
    if isinstance(ans, Exception):
        raise ans
    return {"search": {"songs": ans}} if key[0] == "search" else {"songPagination": {"data": ans}}


real_json, vd._get_json = vd._get_json, fake_json
real_gql, vd.animethemes_gql = vd.animethemes_gql, fake_gql
answers = {("search", "Kaikai Kitan"): [COVER, KAIKAI],
           "/api/animes/40748": {"id": 40748, "name": "Jujutsu Kaisen", "russian": "Магическая битва"}}
s = vd.AnimeSongs()
s._find(("eve", "kaikai kitan (tv size)"), "Kaikai Kitan (TV Size)", "Eve")
hit = s.cache[("eve", "kaikai kitan (tv size)")]
check("текст", hit["text"], "OP 1 · Магическая битва")
check("ссылка — Shikimori", (hit["url"], hit["site"]), ("https://shikimori.io/animes/40748", "Shikimori"))
check("ищем по основе названия, без (TV Size)", gql[0][1], {"q": "Kaikai Kitan"})
check("в запросе — названия, исполнители, аниме и MyAnimeList",
      all(x in gql[0][0] for x in ("title { romaji native }", "performances", "animethemes", "externalId")), True)
check("из кэша — без запросов", (s.get({"app": "AIMP", "title": "Kaikai Kitan (TV Size)", "artist": "Eve"}) or {}).get("text"),
      "OP 1 · Магическая битва")
check("видео не ищем", s.get({"app": "Firefox", "title": "Kaikai Kitan", "artist": "Eve"}), None)

gql.clear()
answers = {("romaji", "Kyō mo Sakura"): [LOOP]}
s._find(("nyaruko", "kyō mo sakura"), "Kyō mo Sakura", "Nyaruko")
check("поиск пуст — точное название", s.cache[("nyaruko", "kyō mo sakura")]["text"], "OP 1 · First Show")
check("нет MyAnimeList — ссылка на AnimeThemes", s.cache[("nyaruko", "kyō mo sakura")]["url"],
      "https://animethemes.moe/anime/first")
check("запросов к AnimeThemes два", len(gql), 2)

gql.clear()
answers = {("native", "廻廻奇譚"): [KAIKAI], "/api/animes/40748": {"russian": "Магическая битва"}}
vd._ja_words = lambda text: READ[text]
vd.romaji.cache_clear()
s._find(("eve", "廻廻奇譚"), "廻廻奇譚", "Eve")
check("японское название: поиск латиницей, потом точное японское",
      [("search" if "search(" in q else "songPagination", v) for q, v in gql],
      [("search", {"q": "kaikaikitan"}), ("songPagination", {"t": "廻廻奇譚"})])
check("…и нашлось", s.cache[("eve", "廻廻奇譚")].get("text"), "OP 1 · Магическая битва")
vd._ja_words = real_words
vd.romaji.cache_clear()

calls.clear()
gql.clear()
answers = {}
s._find(("кино", "группа крови"), "Группа крови", "Кино")
miss = s.cache[("кино", "группа крови")]
check("не из аниме — запомнили надолго", miss.get("_retry", 0) > time.time() + 6 * 86400, True)
check("…и не спрашиваем снова", s.get({"app": "AIMP", "title": "Группа крови", "artist": "Кино"}), None)
check("…без лишних запросов", (len(gql), len(calls)), (2, 0))

answers = {("search", "Dramaturgy"): urllib.error.HTTPError("u", 503, "Service Unavailable", {}, None)}
s._find(("eve", "dramaturgy"), "Dramaturgy", "Eve")
check("AnimeThemes не отвечает — причина видна", s.status.startswith("HTTPError"), True)
check("…и повторим через 10 минут", s.cache[("eve", "dramaturgy")]["_retry"] < time.time() + 700, True)

answers = {("search", "KICK BACK"): [KICK], "/api/animes/44511": urllib.error.URLError("нет связи")}
s._find(("kenshi yonezu", "kick back"), "KICK BACK", "Kenshi Yonezu")
check("Shikimori не ответил — название из AnimeThemes", s.cache[("kenshi yonezu", "kick back")]["text"],
      "OP · Chainsaw Man")
vd._get_json = real_json
vd.animethemes_gql = real_gql

# ── карточка «Слушает» ──
vd.ANIME_SONGS = s
tr = {"app": "AIMP", "title": "Kaikai Kitan (TV Size)", "artist": "Eve", "album": "Kaikai Kitan / Ao No Waltz",
      "playing": True, "time": 5, "length": 90, "src": "system"}
cfg = {"lyrics": "off", "covers": False, "ytmusic": False, "file_covers": False, "buttons": ["youtube", "yandex"]}
act = vd.build_activity(tr, cfg)
check("статус: исполнитель и аниме", act["state"], "Eve · OP 1 · Магическая битва")
check("на обложке — аниме", act["assets"]["large_text"], "OP 1 · Магическая битва")
check("кнопки: поиск и аниме", [b["label"] for b in act["buttons"]], ["▶ Найти на YouTube", "📺 Аниме на Shikimori"])
check("кнопка ведёт на аниме", act["buttons"][1]["url"], "https://shikimori.io/animes/40748")
check("одна кнопка в настройках — она и становится аниме",
      [b["label"] for b in vd.build_activity(tr, dict(cfg, buttons=["youtube"]))["buttons"]], ["📺 Аниме на Shikimori"])
check("кнопки выключены — их нет", "buttons" in vd.build_activity(tr, dict(cfg, buttons=[])), False)
check("свой шаблон — не трогаем, но есть {anime}",
      vd.build_activity(tr, dict(cfg, fmt_state="{artist} — {anime}"))["state"], "Eve — OP 1 · Магическая битва")
check("текст песни во второй строке — он главнее",
      vd.build_activity(tr, dict(cfg, lyrics="state"), "Kaikai kitan")["state"], "♪ Kaikai kitan")
off = vd.build_activity(tr, dict(cfg, anime_songs=False))
check("выключено — как раньше", (off["state"], off["assets"]["large_text"]), ("Eve", "Kaikai Kitan / Ao No Waltz"))
check("обычная песня — как раньше", vd.build_activity(dict(tr, title="Группа крови", artist="Кино"), cfg)["state"], "Кино")

# ── живой AnimeThemes — для сведения (REST у них сейчас отвечает 503, GraphQL работает) ──
try:
    raw = vd.animethemes_songs("Kaikai Kitan")
    print("   AnimeThemes: песен", len(raw))
    if raw:
        print("   первая:", json.dumps(raw[0], ensure_ascii=False)[:700])
    print("   точное японское 廻廻奇譚:", len(vd.animethemes_exact("廻廻奇譚")))
    live = vd.AnimeSongs()
    for key, title, art in [(("eve", "kaikai kitan"), "Kaikai Kitan", "Eve"), (("lisa", "gurenge"), "Gurenge", "LiSA"),
                            (("eve", "廻廻奇譚"), "廻廻奇譚", "Eve"), (("lyn", "break in to break out"),
                                                                 "Break in to Break out", "Lyn")]:
        live._find(key, title, art)
        print(f"   {art} — {title} →", live.cache.get(key), live.status)
except Exception as e:
    print("   AnimeThemes недоступен:", type(e).__name__, e)

print("ИТОГ:", "ошибок нет" if not fails else f"ошибки: {fails}")
sys.exit(1 if fails else 0)
