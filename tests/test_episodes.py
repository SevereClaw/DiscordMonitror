# -*- coding: utf-8 -*-
"""Серия на YummyAnime: история сайта в базе Firefox (IndexedDB) → «5 серия · название».

FF_RECORD_1 и FF_RECORD_2 — настоящие значения из IndexedDB Firefox (тестовые данные проекта
google/dfindexeddb, Apache License 2.0: test_data/indexeddb/firefox, записи id 1 и 2)."""
import base64
import os
import sqlite3
import struct
import sys
import tempfile
import time
import types

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="md-test-")
for m in ["pystray"]:
    sys.modules.setdefault(m, types.ModuleType(m))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vlc_discord as vd  # noqa: E402
vd.ANIME_SONGS.get = lambda track: None   # песни из аниме — в test_anime_songs.py; здесь без сети

fails = []


def check(name, got, want):
    ok = got == want
    print(("OK  " if ok else "FAIL"), name, "->", repr(got)[:150])
    if not ok:
        fails.append(name)


FF_RECORD_1 = base64.b64decode(
    "gAgEAwABAQTx/wEGNAgA//8CAACABAD//2lkARIoAAABAAAAAwD//woNGCR0ZXN0X3VuZGVmCSABARABAP//CS4gAAxudWxsARkV"
    "AQj//w4uIAAgYm9vbF90cnVlCWAQAgD//w9CIAAQZmFsc2UFQgEgAAsuIAAUc3RyaW5nBRwRWARhIAkVDCB2YWwBWDIwABRudW1i"
    "ZXIFMCAfhetRuB4JQBJGUAAYX29iamVjdAUnAAABkAgLAP8ZWA0dMjgACVgyOAABAQwMAP//EWgAGC5oAAH4CGVhbgX7DTYgAQAA"
    "AAoA//8ZTigAJQMNKQFZDQEBMDLgABBiaWdpbgkiQAIAAAAdAP//AADAmM4/ysiaAREIAAAAMqABDGRhdGUBFQ0BAAUBMByAP+F+"
    "ZHhCCC6IAARzZQVVDBIA//8BqEEIAU8BCAQDAEkYAUMMEwD//zI4AAhtYXABGAARCThFUABhAREAACnwAUAAAQ1oAGIBFQQAAAW4"
    "LhgAAGMBFQVkNmgAMvgAEHJlZ2V4BWsFAQgGAP8BmAVwCFx3KwUUMrgCEGFycmF5BRcYAAQAAAAHACEoCWAAew0IAAENCATIAQkY"
    "HfAFWARhYgmaAAMNKAADDcguEQMhEDKoAE08EQFhaAAEDTgIbmFtNYsBGAAFDRgUZmlyc3QABagFeAhKYW4FKBE4BGxhBR8BiAUg"
    "BERvBR8FAQGAEZgEYWcJGAAVDbABISwTAP//AAAAABMA//8=")
FF_RECORD_2 = base64.b64decode(
    "8AMEAwABAQTx/wEGNAgA//8CAACABAD//2lkARIoAAACAAAAAwD//wkNGCB0ZXN0X2RhdGUJHwUBMAUA//8AkD/hfmR4QhEuKAAs"
    "bmVzdGVkX2FycmF5BSoJAQFoAAgNKCBsZXZlbF9pZAENaAAFDRgMY2hpbA2DUjAAEZieMAAAA7pgAAAEujAAAAW6MAAABrowAAAH"
    "DTAhQgATIXAEAADSCAA=")

# ── разбор настоящих значений Firefox (snappy + structured clone) ──
r1 = vd.structured_clone(vd.snappy_raw(FF_RECORD_1))
check("Firefox: числа и строки", (r1["id"], r1["test_number"], r1["test_string"]), (1, 3.14, "a string value"))
check("Firefox: null, undefined, true/false",
      (r1["test_null"], r1["test_undef"], r1["test_bool_true"], r1["test_bool_false"]), (None, None, True, False))
check("Firefox: объекты-обёртки", (r1["test_string_object"], r1["test_number_object"],
                                   r1["test_boolean_true_object"]), ("a string object", 3.14, True))
check("Firefox: вложенный объект", r1["test_object"], {"name": {"first": "Jane", "last": "Doe"}, "age": 21})
check("Firefox: Map и Set", (r1["test_map"], r1["test_set"]), ({"a": 1, "b": 2, "c": 3}, [1, 2, 3]))
check("Firefox: массив — числовые ключи", r1["test_array"], {0: 123, 1: 456, 2: "abc", 3: "def"})
check("Firefox: дата — миллисекунды", r1["test_date"], 1676244030456.0)
check("Firefox: BigInt и RegExp", (r1["test_bigint"], r1["test_regexp"]), (12300000000000001048576, "\\w+"))
r2 = vd.structured_clone(vd.snappy_raw(FF_RECORD_2))
deep = r2["test_nested_array"]
for _ in range(6):
    deep = deep["child"]
check("Firefox: глубокая вложенность", (r2["id"], deep), (2, {"level_id": 7}))


# ── база YummyAnime в профиле Firefox ──
# Записываем так же, как Firefox: structured clone (header + пары) и snappy (тут — одними литералами).
def sc(v):
    def pair(tag, data=0):
        return struct.pack("<II", data, tag)

    def string(s):
        raw = s.encode("utf-16-le")
        return pair(0xFFFF0004, len(s)) + raw + b"\0" * (-len(raw) % 8)

    def val(x):
        if x is None:
            return pair(0xFFFF0000)
        if isinstance(x, bool):
            return pair(0xFFFF0002, int(x))
        if isinstance(x, int):
            return pair(0xFFFF0003, x & 0xFFFFFFFF)
        if isinstance(x, float):
            return struct.pack("<d", x)
        if isinstance(x, str):
            return string(x)
        body = b"".join((pair(0xFFFF0003, k) if isinstance(k, int) else string(k)) + val(w) for k, w in x.items())
        return pair(0xFFFF0008) + body + pair(0xFFFF0013)
    return pair(0xFFF10000, 3) + val(v)


def snappy_literals(data):
    n, head = len(data), bytearray()
    while True:
        head.append((n & 0x7F) | (0x80 if n > 0x7F else 0))
        n >>= 7
        if not n:
            break
    out = bytes(head)
    for i in range(0, len(data), 60000):
        chunk = data[i:i + 60000]
        out += bytes([61 << 2]) + (len(chunk) - 1).to_bytes(2, "little") + chunk
    return out


now = time.time()
SLUG = "neveroyatnye-priklyucheniya-dzhodzho-1"
records = [
    {"_id": 1, "id": 4700, "url": SLUG, "show_view_order": False,
     "watched_ep": {460408: {"time": 1400, "date": int(now - 86400)},            # 1-я вчера
                    460412: {"time": 312.5, "date": int(now - 5)}}},             # 5-я — прямо сейчас
    {"_id": 2, "id": 979, "url": "neveroyatnye-priklyucheniya-dzhodzho-tv-1", "show_view_order": False,
     "watched_ep": {500001: {"time": 10, "date": int(now - 2)}}},                # другое аниме
]
idb = os.path.join(os.environ["APPDATA"], "Mozilla", "Firefox", "Profiles", "abc.default-release", "storage",
                   "default", "https+++old.yummyani.me", "idb")
os.makedirs(idb)
con = sqlite3.connect(os.path.join(idb, "1840905418YummyDB.sqlite"))
con.executescript("""
CREATE TABLE database (name TEXT PRIMARY KEY, origin TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 0,
                       last_vacuum_time INTEGER NOT NULL DEFAULT 0, last_analyze_time INTEGER NOT NULL DEFAULT 0,
                       last_vacuum_size INTEGER NOT NULL DEFAULT 0) WITHOUT ROWID;
CREATE TABLE object_store (id INTEGER PRIMARY KEY, auto_increment INTEGER NOT NULL DEFAULT 0,
                           name TEXT NOT NULL, key_path TEXT);
CREATE TABLE object_data (object_store_id INTEGER NOT NULL, key BLOB NOT NULL, index_data_values BLOB DEFAULT NULL,
                          file_ids TEXT, data BLOB NOT NULL, PRIMARY KEY (object_store_id, key)) WITHOUT ROWID;
INSERT INTO database (name, origin, version) VALUES ('YummyDB', 'https://old.yummyani.me', 10);
INSERT INTO object_store VALUES (1, 1, 'animes', '_id');
""")
for i, r in enumerate(records):
    con.execute("INSERT INTO object_data VALUES (1, ?, NULL, NULL, ?)", (bytes([0x10, i]), snappy_literals(sc(r))))
con.execute("INSERT INTO object_data VALUES (1, x'1099', NULL, '.1', 4294967296)")   # значение в файле — пропуск
con.commit()
con.close()

got = vd.firefox_idb("https+++*yumm*", "YummyDB", "animes")
check("база Firefox: обе записи", sorted(r["id"] for r in got), [979, 4700])
check("база Firefox: история просмотров", got[[r["id"] for r in got].index(4700)]["watched_ep"][460412],
      {"time": 312.5, "date": int(now - 5)})
check("чужая база не читается", vd.firefox_idb("https+++*yumm*", "OtherDB", "animes"), [])
check("слаг из адреса вкладки", vd.yummy_slug("https://old.yummyani.me/catalog/item/" + SLUG + "?tab=1"), SLUG)
check("слаг: не YummyAnime", vd.yummy_slug("https://animego.org/catalog/item/" + SLUG), "")
check("сейчас идёт 5-я (id видео)", vd.yummy_last_watch(got, SLUG, now), (4700, 460412))
check("давно не смотрел — серии нет", vd.yummy_last_watch(got, SLUG, now + 3600), None)
check("другого аниме в истории нет", vd.yummy_last_watch(got, "net-takogo", now), None)
check("текст серии", vd.episode_text("5", "Dio the Invader"), "5 серия · Dio the Invader")
check("текст серии без названия", vd.episode_text("5", ""), "5 серия")
check("не число — как есть", vd.episode_text("OVA", ""), "OVA")
check("всего серий", vd.episode_text("5", "Dio the Invader", 26), "5 серия из 26 · Dio the Invader")
check("всего неизвестно (онгоинг)", vd.episode_text("1180", "", 0), "1180 серия")
check("серия дальше, чем «всего» — без «из»", vd.episode_text("13", "", 12), "13 серия")
check("фильм: не «1 серия из 1»", vd.episode_text("1", "", 1), "1 серия")
check("спешл 12.5 — без «из»", vd.episode_text("12.5", "", 24), "12.5 серия")
check("не число со «всего» — как есть", vd.episode_text("OVA", "", 26), "OVA")

# ── номер серии — из API YummyAnime, название — из MyAnimeList ──
calls = []


def fake_json(url, timeout=6):
    calls.append(url)
    if url.endswith("/anime/4700/videos"):
        return {"response": [{"video_id": 460408, "number": "1"}, {"video_id": 460412, "number": "5"}]}
    if url.endswith("/anime/" + SLUG):         # как отвечает api.yani.tv (лишнее убрано)
        return {"response": {"anime_id": 4700, "anime_url": SLUG,
                             "episodes": {"count": 26, "aired": 26, "next_date": 0, "prev_date": 0},
                             "remote_ids": {"shikimori_id": 14719, "myanimelist_id": 14719}}}
    if url.endswith("/anime/van-pis-tv"):       # онгоинг: всего серий неизвестно; Shikimori = MAL
        return {"response": {"anime_id": 1512, "episodes": {"count": 0, "aired": 1180},
                             "remote_ids": {"shikimori_id": 0, "myanimelist_id": 21}}}
    if url.endswith("/anime/14719/episodes/5"):
        return {"data": {"mal_id": 5, "title": "Dio the Invader", "title_romanji": "Shinryakusha Dio"}}
    raise AssertionError(url)


real_json, vd._get_json = vd._get_json, fake_json
URL = "https://old.yummyani.me/catalog/item/" + SLUG
ep = vd.AnimeEpisodes()
ep._refresh(SLUG)
check("серия из 26 и название", ep.get(URL), "5 серия из 26 · Dio the Invader")
check("строка в окне: серия найдена", ep.note(URL), "серия ✓ (5 серия из 26 · Dio the Invader)")
check("строка в окне: не YummyAnime — пусто", ep.note("https://jut.su/x"), "")
check("ссылка на Shikimori", ep.link(URL), "https://shikimori.io/animes/14719")
check("не YummyAnime — ссылки нет", ep.link("https://jut.su/x"), "")
n = len(calls)
ep._refresh(SLUG)
check("второй раз — без запросов в интернет", len(calls), n)
check("за серией — не по id из истории, а по адресу", any(u.endswith("/anime/4700") for u in calls), False)
OP = "https://old.yummyani.me/catalog/item/van-pis-tv"
ep._refresh("van-pis-tv")
check("серии нет в истории — серии нет", ep.get(OP), None)
check("…а кнопка Shikimori есть (id MAL)", ep.link(OP), "https://shikimori.io/animes/21")


def fake_404(url, timeout=6):                      # адрес страницы API не знает — ищем по id
    if url.endswith("/anime/" + SLUG):
        raise vd.urllib.error.HTTPError(url, 404, "Not Found", {}, None)
    if url.endswith("/anime/4700"):
        return {"response": {"episodes": {"count": 26}, "remote_ids": {"myanimelist_id": 14719}}}
    return fake_json(url, timeout)


vd._get_json = fake_404
ep404 = vd.AnimeEpisodes()
ep404._refresh(SLUG)
check("API не знает адрес — серия по id из истории", ep404.get(URL), "5 серия из 26 · Dio the Invader")
check("…и это не ошибка", ep404.status, "")
vd._get_json = real_json

# ── карточка «Смотрит YummyAnime» ──
vd.ANIME_EPISODES.now[SLUG] = ("5 серия · Dio the Invader", time.monotonic())
tr = {"app": "Firefox", "title": "Невероятное приключение ДжоДжо", "artist": "", "album": "", "playing": True,
      "time": 312, "length": 1422, "src": "firefox"}
vd.VIDEO_LINKS.cache[(tr["title"], "")] = {"url": URL, "src": "вкладка Firefox", "page": "x"}
SHIKI = {"label": "📋 На Shikimori", "url": "https://shikimori.io/animes/14719"}
WATCH = {"label": "▶ Смотреть", "url": URL}
act = vd.build_video_activity(tr, {})
check("карточка: Смотрит YummyAnime", act["name"], "YummyAnime")
check("карточка: серия и название", act["state"], "5 серия · Dio the Invader")
check("карточка: без Shikimori — одна кнопка", act["buttons"], [WATCH])
vd.ANIME_EPISODES.about[SLUG] = ({"mal": 14719, "shiki": 14719, "total": 26}, time.monotonic())
act = vd.build_video_activity(tr, {})
check("карточка: «Смотреть» и «На Shikimori»", act["buttons"], [WATCH, SHIKI])
check("подписи кнопок влезают (32 символа)", all(len(b["label"]) <= 32 for b in act["buttons"]), True)
cfg1 = {"lyrics": "off", "ytmusic": False, "covers": False, "buttons": ["youtube", "yandex"]}
one = vd.build_activity(tr, cfg1)
check("одна карточка: тоже серия", one["state"], "5 серия · Dio the Invader")
check("одна карточка: ссылка ищется по настоящему каналу", vd.VIDEO_LINKS.get(tr)["url"], URL)
check("одна карточка: аниме — «Смотреть» и Shikimori, а не Яндекс Музыка", one["buttons"], [WATCH, SHIKI])
check("одна карточка: кнопки выключены — их и нет",
      "buttons" in vd.build_activity(tr, dict(cfg1, buttons=[])), False)
song = dict(tr, app="AIMP", artist="Lyn", title="Last Surprise", src="system")
check("песня: кнопки как в настройках",
      [b["label"] for b in vd.build_activity(song, cfg1)["buttons"]], ["▶ Найти на YouTube", "Слушать в Яндекс Музыке"])
vd.ANIME_EPISODES.now[SLUG] = (None, time.monotonic())
check("серия неизвестна — имя сайта", vd.build_video_activity(tr, {})["state"], "YummyAnime")

# ── живое API YummyAnime — для сведения ──
try:
    live = vd.AnimeEpisodes()
    about, nums = live._about("neveroyatnye-priklyucheniya-dzhodzho-1"), live._numbers(4700, 460408)
    print("   API YummyAnime:", about, "· видео", len(nums), "· 460408 →", nums.get(460408))
except OSError as e:
    print("   API YummyAnime недоступен:", e)

print("ИТОГ:", "ошибок нет" if not fails else f"ошибки: {fails}")
sys.exit(1 if fails else 0)
