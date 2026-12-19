# -*- coding: utf-8 -*-
"""Текст песни в статусе: быстрые строки идут по нескольку сразу, чтобы не отставать
(Discord меняет статус не чаще раза в LYRIC_GAP секунд). Песня «играет» в MP3 Плеере
на подставных часах; проверяем, что строка, которая звучит, всегда видна в статусе."""
import bisect
import json
import os
import sys
import tempfile
import time as real_time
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
    print(("OK  " if ok else "FAIL"), name, "->", repr(got)[:140])
    if not ok:
        fails.append(name)


GAP = vd.LYRIC_GAP

# ── lyric_page: какие строки идут вместе ──
L = [(10.0, "a"), (11.0, "b"), (12.0, "c"), (20.0, "d"), (30.0, "e")]
check("быстрые строки — вместе", vd.lyric_page(L, 10.0), ("a / b / c", 12.0))
check("медленная — одна", vd.lyric_page(L, 12.5), ("c", 12.0))
check("до первой строки, она далеко — ничего", vd.lyric_page(L, 1.0), (None, float("-inf")))
check("до первой строки, она скоро — уже она", vd.lyric_page(L, 7.0), ("a / b", 11.0))
check("последняя строка", vd.lyric_page(L, 31.0), ("e", 30.0))
check("пусто — ничего", vd.lyric_page([], 5.0), (None, float("-inf")))

B = [(10.0, "a"), (11.0, ""), (12.0, "b"), (14.0, ""), (40.0, "c")]
check("короткий проигрыш не мешает", vd.lyric_page(B, 10.0), ("a / b", 12.0))
check("долгий проигрыш обрывает страницу", vd.lyric_page(B, 12.5)[0], "b")
check("…и следующая — на нём", vd.next_line_at(B, vd.lyric_page(B, 12.5)[1]), 14.0)
check("в долгом проигрыше — «♪ ♪ ♪»", vd.lyric_page(B, 20.0), ("", 14.0))
check("в конце проигрыша — уже следующая", vd.lyric_page(B, 37.0)[0], "c")

W = [(0.0, "x" * 70), (1.0, "y" * 40), (2.0, "z" * 40)]
check("в 120 знаков не влезает — до следующего раза", vd.lyric_page(W, 0.0), ("x" * 70 + " / " + "y" * 40, 1.0))
check("длинная текущая — всё равно целиком", vd.lyric_page([(0.0, "q" * 150)], 0.0)[0], "q" * 150)
check("ширина по ромадзи", vd.lyric_page(L, 10.0, width=4, measure=lambda w: 2), ("a", 10.0))

check(".lrc: [offset:] и пословные метки — как в плеере",
      vd.parse_lrc("[offset:500]\n[00:10.00]<00:10.00>hel<00:10.50>lo\n[00:00.20]x"),
      [(0.0, "x"), (9.5, "hello")])

# ── песня в MP3 Плеере на подставных часах ──
SONG = [(4.0, "Midnight is calling"), (5.3, "you've got to"), (6.4, "run through the dark"),
        (7.6, "hold on tight"), (8.9, "never look back"), (10.1, ""), (10.8, "the clock is ticking"),
        (12.0, "fire in my chest"), (13.4, "burning the fear"), (14.6, "away"), (16.0, ""),
        (26.0, "This is a slow line"), (33.0, "another slow line"), (40.0, "and one more"),
        (46.0, "one"), (46.6, "two"), (47.2, "three"), (47.8, "four"), (48.4, "five"), (49.0, "six"),
        (49.6, "seven"), (50.2, "eight"), (51.5, "short tail"), (53.0, "end")]
LENGTH = 60.0
TIMES = [t for t, _ in SONG]


class Clock:
    def __init__(self):
        self.now = 2_000_000.0

    def time(self):
        return self.now

    def monotonic(self):
        return self.now

    def __getattr__(self, name):
        return getattr(real_time, name)


class FakeIPC:
    sent = []

    def __init__(self, *a, **k):
        self.buttons_state = ""

    def connect(self):
        pass

    def set_activity(self, act):
        FakeIPC.sent.append((CLOCK.now, act))

    def close(self):
        pass


CLOCK = Clock()
vd.time = CLOCK
vd.DiscordIPC = FakeIPC
hist = vd.History(os.path.join(os.environ["APPDATA"], "h.db"))


def write_np(path, pos, last):
    """Как MP3 Плеер: при смене строки и раз в 2 с — что играет, текущая и следующая строка."""
    i = bisect.bisect_right(TIMES, pos) - 1
    lyric = SONG[i][1] if i >= 0 else ""
    nxt = SONG[i + 1] if i + 1 < len(SONG) else (None, None)
    if last.get("lyric") == lyric and CLOCK.now - last.get("t", 0) < 2.0:
        return
    last.update(lyric=lyric, t=CLOCK.now)
    with open(vd.MP3P_PATH, "w", encoding="utf-8") as f:
        json.dump({"v": 1, "state": "playing", "updated": CLOCK.now, "title": "Midnight", "artist": "Тест",
                   "album": "", "path": path, "position": round(pos, 2), "length": LENGTH,
                   "lyric": lyric, "lyric_next": nxt[1], "lyric_next_at": nxt[0], "has_lyrics": True}, f)


def play(path, upto=LENGTH, seek=None, at=None):
    """Играет песню с начала, раз в 0,05 с — тик программы. → [(секунда песни, что в статусе)]."""
    FakeIPC.sent = []
    cfg = dict(vd.DEFAULT_CFG, client_id="123456789012345678", covers=False, file_covers=False,
               ytmusic=False, show_delay=0, lyrics="details", buttons=[], romaji=False)
    w = vd.Worker(cfg, __import__("queue").Queue(), hist, None)
    w.collect = lambda: ([vd.read_mp3player()], False)
    os.makedirs(os.path.dirname(vd.MP3P_PATH), exist_ok=True)
    t0, last, pos, shown, sends = CLOCK.now, {}, 0.0, [], []
    while pos < upto:
        if seek and pos >= seek[0]:
            t0, last, seek = CLOCK.now - seek[1], {}, None     # перемотка (один раз)
        pos = CLOCK.now - t0
        if at and pos >= at[0]:
            at, _ = None, at[1]()                              # что-то меняется посреди песни
        write_np(path, pos, last)
        w.tick()
        shown.append((pos, FakeIPC.sent[-1][1]["details"] if FakeIPC.sent else ""))
        CLOCK.now += 0.05
    return shown, [(t - t0, a["details"]) for t, a in FakeIPC.sent], w


def sung(pos):
    i = bisect.bisect_right(TIMES, pos) - 1
    return SONG[i][1] if i >= 0 else None


def report(shown, sends):
    gaps = [b[0] - a[0] for a, b in zip(sends[1:], sends[2:])]      # первая отправка — сам трек
    # строку шлём за LYRIC_LEAD до начала — значит, прошлая уходит из статуса на столько же раньше
    lead = vd.LYRIC_LEAD + 0.1
    missed = sorted({sung(p) for p, d in shown if sung(p) and sung(p) not in d and sung(p + lead) == sung(p)})
    never = [w for _, w in SONG if w and not any(w in d for _, d in sends)]
    return min(gaps) if gaps else 99, missed, never


folder = tempfile.mkdtemp(prefix="md-song-")
track = os.path.join(folder, "Midnight.mp3")
open(track, "wb").close()
LRC = "\n".join(f"[{int(t // 60):02d}:{t % 60:05.2f}]{w}" for t, w in SONG)

# 1) .lrc не нашли — то, что назвал плеер: строка за строкой, как раньше
shown, sends, w = play(track)
gap, missed, never = report(shown, sends)
check("без .lrc: не чаще раза в 4,2 с", gap >= GAP - 1e-6, True)
check("без .lrc: статус идёт", len(sends) > 6, True)

# 2) .lrc в подпапке Lyrics — видно всю раскладку: звучащая строка всегда в статусе
os.makedirs(os.path.join(folder, "Lyrics"))
with open(os.path.join(folder, "Lyrics", "midnight.LRC"), "w", encoding="cp1251") as f:
    f.write(LRC)
shown, sends, w = play(track)
gap, missed, never = report(shown, sends)
check(".lrc найден в подпапке Lyrics и совпал с плеером", w.mp3p_lyrics.file_ok, True)
check("не чаще раза в 4,2 с", gap >= GAP - 1e-6, True)
check("звучащая строка всегда в статусе", missed, [])
check("ни одна строка не пропала", never, [])
check("быстрые — вместе", "♪ one / two / three / four / five / six / seven / eight" in [d for _, d in sends], True)
check("в долгом проигрыше — «♪ ♪ ♪»", any(d == "♪ ♪ ♪" for p, d in shown if 17 < p < 21), True)
check("медленная строка — одна", "♪ This is a slow line" in [d for _, d in sends], True)
check("статус меняется не чаще нужного", len(sends) <= 12, True)
print("     отправки:", [(round(t, 1), d) for t, d in sends])

# 3) в .lrc сдвиг, которого у плеера нет, — не совпадает, берём то, что говорит плеер
with open(os.path.join(folder, "Lyrics", "midnight.LRC"), "w", encoding="utf-8") as f:
    f.write("[offset:700]\n" + LRC)
shown, sends, w = play(track, upto=12)
check("другой сдвиг — .lrc не используется", w.mp3p_lyrics.file_ok, False)
check("…но статус идёт", any("Midnight is calling" in d for _, d in sends), True)


def fix_lrc():
    with open(os.path.join(folder, "Lyrics", "midnight.LRC"), "w", encoding="utf-8") as f:
        f.write(LRC)


shown, sends, w = play(track, upto=30, at=(6.0, fix_lrc))
check("текст поправили посреди песни — через 10 с подхватили", w.mp3p_lyrics.file_ok, True)

# 4) настройки плеера: своя привязка к .lrc, свой сдвиг и скорость текста для трека
os.remove(os.path.join(folder, "Lyrics", "midnight.LRC"))
other = os.path.join(tempfile.mkdtemp(prefix="md-lrc-"), "что-то другое.lrc")
K, SHIFT = 1.25, 0.8                       # в плеере: текст на 25 % быстрее и на 0,8 с раньше
with open(other, "w", encoding="utf-8") as f:
    t1 = SONG[0][0] + SHIFT
    f.write("\n".join(f"[{int(t // 60):02d}:{t % 60:05.2f}]{w}"
                      for t, w in [(t1 + (t + SHIFT - t1) * K, w) for t, w in SONG]))
with open(vd.Mp3pLyrics.SETTINGS, "w", encoding="utf-8") as f:
    json.dump({"lrc_links": {track.upper() if os.name == "nt" else track: other},
               "lrc_offset": {track: int(SHIFT * 1000)}, "lrc_speed": {track: K}}, f)
got = vd.Mp3pLyrics().load(track)
check("привязка, сдвиг и скорость — как у плеера",
      [(round(t, 2), w) for t, w in got] == [(round(t, 2), w) for t, w in SONG], True)
shown, sends, w = play(track, upto=20)
check("…и сверка с плеером проходит", w.mp3p_lyrics.file_ok, True)

# 5) «папки с текстами» плеера — по имени, без номера трека и регистра
ldir = tempfile.mkdtemp(prefix="md-lyrdir-")
os.makedirs(os.path.join(ldir, "Ost"))
with open(os.path.join(ldir, "Ost", "07. MIDNIGHT.lrc"), "w", encoding="utf-8") as f:
    f.write(LRC)
with open(vd.Mp3pLyrics.SETTINGS, "w", encoding="utf-8") as f:
    json.dump({"lyrics_dirs": [ldir]}, f)
check("нашёлся в папке с текстами", len(vd.Mp3pLyrics().load(track) or []), len(SONG))

# 6) перемотка назад — строки того места, а не прежние
shown, sends, w = play(track, upto=36, seek=(30.0, 6.0))
after = [d for p, d in shown if 7.0 < p < 7.5]
check("после перемотки назад — строка того места", bool(after) and "hold on tight" in after[-1], True)

print("ИТОГ:", "ошибок нет" if not fails else f"ошибки: {fails}")
sys.exit(1 if fails else 0)
