# -*- coding: utf-8 -*-
"""Счётчик {plays}, долгая пауза, «Недавно», итоги недели, копирование трека."""
import datetime as dt
import os
import sys
import tempfile
import time
import types

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="md-test-")     # чистые настройки и история
for m in ["pystray"]:
    sys.modules.setdefault(m, types.ModuleType(m))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vlc_discord as vd  # noqa: E402
vd.ANIME_SONGS.get = lambda track: None   # песни из аниме — в test_anime_songs.py; здесь без сети

fails = []


def check(name, got, want):
    ok = got == want
    print(("OK  " if ok else "FAIL"), name, "->", repr(got)[:120])
    if not ok:
        fails.append(name)


# ── {plays} ──
check("1 → впервые", vd.plays_text(1), "впервые")
check("27 → в 27-й раз", vd.plays_text(27), "в 27-й раз")
check("0 → пусто", vd.plays_text(0), "")
check("мусор → пусто", vd.plays_text("x"), "")
t = {"title": "Группа крови", "artist": "Кино", "album": "", "app": "Spotify", "plays": "в 5-й раз"}
check("шаблон с {plays}", vd.render_tpl("{artist} · {plays}", t), "Кино · в 5-й раз")
check("пустой {plays} — без хвоста", vd.render_tpl("{artist} · {plays}", dict(t, plays="")), "Кино")

# ── история ──
h = vd.History(os.path.join(os.environ["APPDATA"], "h.db"))
now = time.mktime(dt.datetime(2026, 12, 16, 15, 0).timetuple())        # среда
mon = time.mktime(dt.datetime(2026, 12, 14, 0, 0).timetuple())         # понедельник этой недели
song = {"artist": "Кино", "title": "Группа крови", "album": "", "app": "Spotify", "length": 287}
for i in range(4):                                                     # прошлая неделя
    h.add(song, 200, mon - 86400 * (i + 1), -1)
h.add({"artist": "Ария", "title": "Беспечный ангел", "length": 300}, 250, mon - 3 * 86400, -1)
h.add(song, 180, now - 3600, -1)                                       # эта неделя
check("count без учёта регистра", h.count("КИНО ", "группа крови"), 5)
check("count чужого трека", h.count("Кино", "Звезда"), 0)
check("недавно — сначала новое", [r[1:] for r in h.recent(2)],
      [("Кино", "Группа крови"), ("Кино", "Группа крови")])
since, until, week = vd.last_week(now)
check("прошлая неделя с понедельника", week, "2026-12-07")
check("итоги: только прошлая неделя", h.totals(since, until)[0], 5)
d = vd.week_digest(h, now)
print("   итоги:", d)
check("итоги: число треков", "5 треков" in (d or ""), True)
check("итоги: топ исполнитель", "Чаще всего — Кино (4)" in (d or ""), True)
check("итоги: трек недели", "Трек недели: Кино — Группа крови" in (d or ""), True)
check("мало слушал — итогов нет", vd.week_digest(h, now + 14 * 86400), None)
check("время: сегодня", vd.when_text(now - 3600, now), "14:00")
check("время: вчера", vd.when_text(now - 86400, now), "вчера 15:00")
check("время: раньше", vd.when_text(now - 5 * 86400, now), "11.12 15:00")
check("сегодня с полуночи", vd.day_start(now), int(time.mktime(dt.datetime(2026, 12, 16).timetuple())))

# ── аниме в итогах недели ──
URL = "https://old.yummyani.me/catalog/item/neveroyatnye-priklyucheniya-dzhodzho-1"
JOJO = "Невероятное приключение ДжоДжо"
vd.ANIME_EPISODES.now["neveroyatnye-priklyucheniya-dzhodzho-1"] = ("5 серия из 26", time.monotonic())
vd.ANIME_EPISODES.ep["neveroyatnye-priklyucheniya-dzhodzho-1"] = (JOJO, "5")
ff = {"app": "Firefox", "title": JOJO, "artist": "", "album": "", "playing": True, "time": 60,
      "length": 1422, "src": "firefox"}
check("серия с YummyAnime", vd.watched_episode(ff, {"url": URL}), (JOJO, "5"))
check("YouTube — не серия", vd.watched_episode(ff, {"url": "https://www.youtube.com/watch?v=x"}), None)
check("песня — не серия", vd.watched_episode(dict(ff, app="Spotify"), {"url": URL}), None)
check("серия с AnimeGO — из заголовка вкладки",
      vd.watched_episode(dict(ff, title="Магическая битва"),
                         {"url": "https://animego.me/anime/magicheskaya-bitva-2-2489",
                          "page": "Смотреть Магическая битва 2 сезон 5 серия онлайн бесплатно в HD — AnimeGO"}),
      ("Магическая битва", "2 сезон · 5 серия"))
check("сайт с аниме без серии в заголовке — нет", vd.watched_episode(
    dict(ff, title="Магическая битва"), {"url": "https://animego.me/anime/x", "page": "Магическая битва — AnimeGO"}), None)
check("засчитана: половина серии", vd.episode_needed(1422), 600)
check("засчитана: короткая — половина", vd.episode_needed(180), 90)
check("длина неизвестна — 10 минут", vd.episode_needed(0), 600)

ha = vd.History(os.path.join(os.environ["APPDATA"], "anime.db"))
for i, ep in enumerate(["1", "2", "3", "3"]):                          # «3» пересмотрел — одна серия
    ha.add_episode(JOJO, ep, "YummyAnime", 700, mon - 86400 * (i + 1))
ha.add_episode("Магическая битва", "2 сезон · 5 серия", "AnimeGO", 700, mon - 86400)
ha.add_episode(JOJO, "4", "YummyAnime", 700, now - 60)                 # эта неделя — не в итогах
check("серий за неделю (пересмотр не в счёт)", ha.anime_stats(since, until)[0], 4)
check("больше всего — ДжоДжо", ha.anime_stats(since, until)[1][0], (JOJO, 3))
check("итоги: только аниме", vd.week_digest(ha, now),
      f"Итоги недели: 4 серии аниме, больше всего — {JOJO} (3).")
for i in range(3):
    ha.add(song, 200, mon - 86400 * (i + 1), -1)
for i in range(4):                                                     # серия как «трек» — не музыка
    ha.add(ff, 700, mon - 86400 * (i + 1), -1, "video")
d = vd.week_digest(ha, now)
print("   итоги:", d)
check("итоги: музыка без серий и аниме", d,
      f"Итоги недели: 10 мин музыки, 3 трека. Чаще всего — Кино (3). Трек недели: Кино — Группа крови."
      f" Аниме: 4 серии, больше всего — {JOJO} (3).")
check("история «за всё время» — как раньше, с роликами", ha.totals(since, until)[0], 7)
hb = vd.History(os.path.join(os.environ["APPDATA"], "one.db"))
hb.add_episode(JOJO, "1", "YummyAnime", 700, mon - 86400)
check("итоги: одно аниме", vd.week_digest(hb, now), f"Итоги недели: 1 серия аниме — {JOJO}.")

# старая база без столбца kind и таблицы серий — открывается и считается
import sqlite3  # noqa: E402
old_db = os.path.join(os.environ["APPDATA"], "old.db")
con = sqlite3.connect(old_db)
con.execute("""CREATE TABLE plays(id INTEGER PRIMARY KEY, ts INTEGER, artist TEXT, title TEXT, album TEXT,
               app TEXT, seconds INTEGER, length INTEGER, akey TEXT, tkey TEXT, lastfm INTEGER DEFAULT -1)""")
for i in range(3):
    con.execute("INSERT INTO plays(ts, artist, title, seconds, akey, tkey) VALUES (?,?,?,?,?,?)",
                (int(mon - 86400 * (i + 1)), "Кино", "Звезда", 200, "кино", "звезда"))
con.commit()
con.close()
hc = vd.History(old_db)
check("старая база: музыка считается", hc.totals(since, until, music=True)[0], 3)

# рабочий поток: серия засчитывается после половины (часы подкручиваем)
clock = [1000.0]
real_mono, vd.time.monotonic = vd.time.monotonic, lambda: clock[0]
fake = types.SimpleNamespace(ep_play=None, history=hb, hidden=False)
vd.ANIME_EPISODES.about["neveroyatnye-priklyucheniya-dzhodzho-1"] = ({"shiki": 14719, "total": 26}, 0.0)
vd.VIDEO_LINKS.cache[(JOJO, "")] = {"url": URL, "src": "вкладка Firefox", "page": "x"}
before = hb.anime_stats(0)[0]
for i in range(130):                                                   # 130 × 5 с = 650 с
    clock[0] += 5
    vd.Worker.account_episode(fake, dict(ff, playing=i % 20 != 7))     # иногда пауза
    if i == 60:
        check("на середине ещё не засчитана", hb.anime_stats(0)[0], before)
        vd.Worker.account_episode(fake, None)                          # пауза спрятана — не сброс
check("серия засчитана", hb.anime_stats(0)[0], before + 1)
for i in range(200):
    clock[0] += 5
    vd.Worker.account_episode(fake, ff)
check("та же серия — один раз", len(hb._q("SELECT * FROM episodes")), 2)


# ── «Смотрю» для сайта: watching.json, его читает CyberSite ──
def watching():
    import json
    try:
        with open(vd.WATCHING_PATH, encoding="utf-8") as f:
            return [(x["title"], x["season"], x["ep"], x["shiki"]) for x in json.load(f)["list"]]
    except FileNotFoundError:
        return []


check("засчитанная серия — в файле для сайта", watching(), [(JOJO, 0, 5, 14719)])
vd.ANIME_EPISODES.ep["neveroyatnye-priklyucheniya-dzhodzho-1"] = (JOJO, "6")
fake.hidden = True
for i in range(200):
    clock[0] += 5
    vd.ANIME_EPISODES.now["neveroyatnye-priklyucheniya-dzhodzho-1"] = ("6 серия из 26", clock[0])
    vd.Worker.account_episode(fake, ff)
check("невидимка: в истории есть", len(hb._q("SELECT * FROM episodes")), 3)
check("невидимка: на сайт не попало", watching(), [(JOJO, 0, 5, 14719)])
fake.hidden = False
check("серия и сезон", [vd.episode_parts(x) for x in ("5", "2 сезон · 5 серия", "12 серия", "2 сезон", "", "13.5")],
      [(0, 5), (2, 5), (0, 12), (2, 0), (0, 0), (0, 13)])
vd.note_watching("Магическая битва", "2 сезон · 5 серия")
vd.note_watching("Магическая битва", "1 сезон · 3 серия")
check("сезоны — отдельно, новое сверху", watching(),
      [("Магическая битва", 1, 3, 0), ("Магическая битва", 2, 5, 0), (JOJO, 0, 5, 14719)])
vd.note_watching(JOJO, "3", 14719)
check("пересмотрел старую — номер не падает", watching()[0], (JOJO, 0, 5, 14719))
vd.note_watching(JOJO, "1", 14719)
check("первая серия — начал заново", watching()[0], (JOJO, 0, 1, 14719))
check("без номера серии — не пишем", vd.note_watching("Фильм", "2 сезон"), False)
with open(vd.WATCHING_PATH, "w", encoding="utf-8") as f:
    f.write("{оборвано")
vd.note_watching(JOJO, "7", 14719)
check("испорченный файл — заново", watching(), [(JOJO, 0, 7, 14719)])
vd.time.monotonic = real_mono

# ── копирование ──
vd.YT_MUSIC.cache[("кино", "группа крови")] = {"id": "abc", "url": "https://music.youtube.com/watch?v=abc"}
check("копия с ссылкой", vd.share_text(song), "Кино — Группа крови\nhttps://music.youtube.com/watch?v=abc")
check("копия без ссылки", vd.share_text({"artist": "", "title": "Без имени", "app": "VLC"}), "Без имени")
check("видео — название (канал)",
      vd.share_text({"title": "Ролик", "artist": "Канал", "app": "Firefox"}), "Ролик (Канал)")


# ── долгая пауза и счётчик в рабочем потоке (с ненастоящим Discord) ──
class FakeIPC:
    sent = []

    def __init__(self, *a, **k):
        self.buttons_state = ""

    def connect(self):
        pass

    def set_activity(self, act):
        FakeIPC.sent.append(act)

    def close(self):
        pass


vd.DiscordIPC = FakeIPC
cfg = dict(vd.DEFAULT_CFG, client_id="123456789012345678", covers=False, file_covers=False, ytmusic=False,
           show_delay=0, pause_hide_min=10, fmt_state="{artist} · {plays}")
w = vd.Worker(cfg, __import__("queue").Queue(), h, None)
cur = {"title": "Группа крови", "artist": "Кино", "album": "", "src": "spotify", "app": "Spotify",
       "playing": True, "time": 5, "length": 287, "via": "smtc"}
w.collect = lambda: ([dict(cur)], False)
w.tick()
check("играет — статус есть", FakeIPC.sent[-1] is not None, True)
check("в статусе — который раз", FakeIPC.sent[-1]["state"], "Кино · в 6-й раз")
last = None
while not w.q.empty():
    last = w.q.get()
check("окну передаётся обложка (тут её нет — пусто)", last["track"].get("cover_url"), "")
cur["playing"] = False
w.tick()
check("пауза — пока статус есть", FakeIPC.sent[-1] is not None, True)
w.pause_since -= 11 * 60                                               # «прошло» 11 минут
w.tick()
check("пауза дольше 10 мин — статус убран", FakeIPC.sent[-1], None)
msg = None
while not w.q.empty():
    msg = w.q.get()
check("в окне написано почему", "дольше 10 мин" in msg["text"], True)
cur["playing"] = True
w.tick()
check("заиграло — статус вернулся", FakeIPC.sent[-1] is not None and FakeIPC.sent[-1]["type"], 2)
cfg["pause_hide_min"] = 0
cur["playing"] = False
w.tick()
w.pause_since -= 99 * 60
w.tick()
check("0 — пауза не убирается", FakeIPC.sent[-1] is not None, True)
w.hidden, w.hidden_until = True, time.time() + 1800
w.tick()
while not w.q.empty():
    msg = w.q.get()
check("невидимка на время — видно до скольки", " до " in msg["text"], True)

# ── музыки нет, идёт видео: в окне — ролик с превью, а не пустое «—» ──
vid = {"title": "Ролик", "artist": "Канал", "album": "", "src": "firefox", "app": "Firefox",
       "playing": True, "time": 30, "length": 600, "via": "smtc"}
vd.VIDEO_LINKS.cache[("Ролик", "Канал")] = {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                            "thumb": "https://i.ytimg.com/vi/dQw4w9WgXcQ/mqdefault.jpg",
                                            "src": "тест", "start_at": 0}
cfg2 = dict(cfg, multi="video", client_id_video="223456789012345678")
w2 = vd.Worker(cfg2, __import__("queue").Queue(), h, None)
w2.collect = lambda: ([dict(vid)], False)
w2.tick()
msg = None
while not w2.q.empty():
    msg = w2.q.get()
check("видео: в окне есть трек", (msg["track"] or {}).get("title"), "Ролик")
check("видео: превью для окна", (msg["track"] or {}).get("cover_url"),
      "https://i.ytimg.com/vi/dQw4w9WgXcQ/mqdefault.jpg")

# ── заглушка браузера вместо названия ролика ──
for t in ("A site is playing media", "a site is playing audio", "Site is playing media.",
          "Сайт воспроизводит мультимедиа", "Сайт воспроизводит медиаконтент"):
    check("заглушка: " + t, vd.is_browser_placeholder(t), True)
for t in ("Rick Astley - Never Gonna Give You Up", "Why a site is playing media in Edge", ""):
    check("не заглушка: " + t, vd.is_browser_placeholder(t), False)

# ── вкладка с роликом, который не запускали: «на паузе» не показываем ──
w3 = vd.Worker(dict(cfg, show_paused=True), __import__("queue").Queue(), h, None)
tab = {"title": "Свагганатор", "artist": "jamside", "album": "", "src": "chrome", "app": "Chrome",
       "playing": False, "time": 0, "length": 600, "via": "smtc"}
check("не играла — скрыта", w3.drop_unplayed([dict(tab)]), [])
spot = dict(cur, playing=False)
check("плеер на паузе — остаётся", len(w3.drop_unplayed([spot])), 1)
check("заиграла — видна", len(w3.drop_unplayed([dict(tab, playing=True)])), 1)
check("потом пауза — видна", len(w3.drop_unplayed([dict(tab)])), 1)

# ── MP3 Плеер: текст песни в первой строке — название уходит во вторую ──
song = {"title": "We Gotta Power", "artist": "", "album": "", "src": "mp3player", "app": "MP3 Плеер",
        "playing": True, "time": 5, "length": 200, "via": "mp3player"}
a = vd.build_activity(song, dict(cfg, lyrics="details", buttons=[], fmt_state="{artist}"), "未来へゴールさせろ")
check("строка песни — сверху", a["details"].startswith("♪"), True)
check("без исполнителя — название, а не «MP3 Плеер»", a["state"], "We Gotta Power")
check("подсказка — тоже название", a["assets"]["large_text"], "We Gotta Power")
a = vd.build_activity(dict(song, artist="Kageyama Hironobu"), dict(cfg, lyrics="details", buttons=[], fmt_state="{artist}"), "x")
check("с исполнителем", a["state"], "We Gotta Power — Kageyama Hironobu")
a = vd.build_activity(dict(song, artist="Kageyama Hironobu", playing=False), dict(cfg, lyrics="details", buttons=[], fmt_state="{artist}"), "x")
check("пауза", a["state"], "⏸ На паузе · We Gotta Power — Kageyama Hironobu")
import json as _j
os.makedirs(os.path.dirname(vd.MP3P_PATH), exist_ok=True)
open(vd.MP3P_PATH, "w", encoding="utf-8").write(_j.dumps({"v": 1, "state": "playing", "updated": time.time(),
    "title": "Kageyama Hironobu — We Gotta Power", "artist": "", "length": 200}))
r = vd.read_mp3player()
check("имя файла «Исполнитель — Песня» разобрано", (r["artist"], r["title"]), ("Kageyama Hironobu", "We Gotta Power"))

print("ИТОГ:", "ошибок нет" if not fails else f"ошибки: {fails}")
sys.exit(1 if fails else 0)
