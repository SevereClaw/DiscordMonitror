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

print("ИТОГ:", "ошибок нет" if not fails else f"ошибки: {fails}")
sys.exit(1 if fails else 0)
