# -*- coding: utf-8 -*-
"""Обложка из iTunes: чужой исполнитель не попадает в статус.

Ответы iTunes ниже — настоящие (сокращены). На «Lyn Inaizumi Last Surprise» iTunes выдаёт
один-единственный трек — чужую песню с альбома про Соника, где Lyn лишь «feat.»; а сама
песня записана на «Lyn» и находится только поиском по названию."""
import os
import sys
import tempfile
import types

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


def song(artist, track, album, sec=0, album_artist=None, art=None):
    return {"artistName": artist, "trackName": track, "collectionName": album,
            "collectionArtistName": album_artist, "trackTimeMillis": sec * 1000,
            "artworkUrl100": art or f"https://is1-ssl.mzstatic.com/{album[:12]}/100x100bb.jpg"}


def album_of(x):
    return x["collectionName"] if x else None


SONIC = [song("Sonic Adventure Music Experience", "Escape from the City - (Funk Rmx) [feat. Lyn Inaizumi]",
              "Rock 'n' Sonic the Hedgehog: Sessions!", 231, "Sonic The Hedgehog")]
LAST_SURPRISE = [                    # порядок — как у iTunes
    song("Lyn", "Last Surprise", "Persona 5 (Original Soundtrack)", 235, "ATLUS Sound Team"),
    song("PERSONA 5 Special Big Band, Lyn, Jared Schonig & Button Masher", "Last Surprise",
         "PERSONA 5 Special Big Band Concert 2025", 488, "PERSONA 5 Special Big Band"),
    song("Sapphire", "Last Surprise", "The Velvet Lounge", 238),
    song("CyYu", 'Last Surprise (From "Persona 5 Scramble: The Phantom Strikers")',
         'Last Surprise (From "Persona 5 Scramble: The Phantom Strikers") - Single', 251),
    song("Lyn", "Last Surprise (Jazztronik Remix)", "Persona 5: Dancing in Starlight (Soundtrack)", 210,
         "Lyn / ATLUS Sound Team"),
    song("Lyn", "Last Surprise (Live Version)", "Persona Super (Live P-Sound Bomb !!!! 2017)", 248,
         "Lyn / Yumi Kawamura /Lotus Juice / Shihoko Hirata / ATLUS Sound Team"),
]
KINO = [
    song("Kino", "Группа крови", "Группа крови", 287),
    song("Kino", "Группа крови", "Последний герой", 287),
]
LOTUS = [
    song("高橋あず美・Lotus Juice", "Full Moon Full Life (Live at KT Zepp Yokohama 2024.6.8 Yoru Koen)",
         "PERSONA LIVE TOUR 2024 -more ahead-", 300, "Various Artists"),
    song("Azumi Takahashi / Lotus Juice / ATLUS Sound Team / ATLUS GAME MUSIC", "Full Moon Full Life",
         "Persona 3 Reload (Original Soundtrack)", 272, "ATLUS Sound Team / ATLUS GAME MUSIC"),
]

# ── скриншот: Lyn Inaizumi — Last Surprise, альбом в тегах не указан ──
check("чужая песня с альбома про Соника — не берём",
      vd.itunes_pick(SONIC, "Lyn Inaizumi", "Last Surprise"), None)
check("поиск по названию: песня Lyn из саундтрека Persona 5",
      album_of(vd.itunes_pick(LAST_SURPRISE, "Lyn Inaizumi", "Last Surprise", strict=True)),
      "Persona 5 (Original Soundtrack)")
check("длина 3:55 — не концертная и не ремикс",
      album_of(vd.itunes_pick(LAST_SURPRISE[::-1], "Lyn Inaizumi", "Last Surprise", length=235, strict=True)),
      "Persona 5 (Original Soundtrack)")
check("каверы других исполнителей не берём",
      vd.itunes_pick(LAST_SURPRISE[2:4], "Lyn Inaizumi", "Last Surprise", strict=True), None)
check("«PERSONA 5 Special Big Band, Lyn, …» — тоже Lyn",
      album_of(vd.itunes_pick(LAST_SURPRISE[1:2], "Lyn Inaizumi", "Last Surprise", strict=True)),
      "PERSONA 5 Special Big Band Concert 2025")
check("исполнитель неизвестен — нужна та же песня",
      album_of(vd.itunes_pick(SONIC + LAST_SURPRISE[2:3], "", "Last Surprise")), "The Velvet Lounge")
check("без названия ничего не совпадает",
      vd.itunes_pick([song("Lyn", "(Intro)", "X")], "Lyn", "Last Surprise"), None)

# ── то, что работало раньше, работает и сейчас ──
check("«Кино» и «Kino» — разные алфавиты, решает название",
      album_of(vd.itunes_pick(KINO, "Кино", "Группа крови")), "Группа крови")
check("тот же альбом главнее",
      album_of(vd.itunes_pick(KINO, "Кино", "Группа крови", "Последний герой")), "Последний герой")
check("поиск по одному названию — другой алфавит не прощаем",
      vd.itunes_pick(KINO, "Кино", "Группа крови", strict=True), None)
check("исполнители списком: «… / Lotus Juice / …», тот же альбом",
      album_of(vd.itunes_pick(LOTUS, "Lotus Juice", "Full Moon Full Life", "Persona 3 Reload")),
      "Persona 3 Reload (Original Soundtrack)")
check("«Atlus» — это «ATLUS Sound Team»",
      album_of(vd.itunes_pick(LOTUS[1:], "Atlus", "Full Moon Full Life")),
      "Persona 3 Reload (Original Soundtrack)")

# ── find_cover целиком: второй поиск — по названию ──
asked = []


def fake_search(term, limit=25):
    asked.append(term)
    return {"Lyn Inaizumi Last Surprise": SONIC, "Last Surprise": LAST_SURPRISE}.get(term, [])


real_search, vd.itunes_search = vd.itunes_search, fake_search
url = vd.find_cover("Lyn Inaizumi", "Last Surprise", "", 235)
check("обложка — саундтрек Persona 5, 512×512", url, "https://is1-ssl.mzstatic.com/Persona 5 (O/512x512bb.jpg")
check("искали: сначала всё, потом название", asked, ["Lyn Inaizumi Last Surprise", "Last Surprise"])
vd.itunes_search = real_search

# ── живой iTunes — для сведения: каталог меняется, сборку из-за него не валим ──
try:
    live = vd.itunes_pick(vd.itunes_search("Lyn Inaizumi Last Surprise"), "Lyn Inaizumi", "Last Surprise",
                          length=235) or vd.itunes_pick(vd.itunes_search("Last Surprise"), "Lyn Inaizumi",
                                                        "Last Surprise", length=235, strict=True)
    print("   живой iTunes:", (live["artistName"], live["collectionName"]) if live else "обложки нет",
          "" if live and "persona 5" in live["collectionName"].casefold() else "— ВНИМАНИЕ: не Persona 5")
except OSError as e:
    print("   iTunes недоступен — живую проверку пропускаю:", e)

print("ИТОГ:", "ошибок нет" if not fails else f"ошибки: {fails}")
sys.exit(1 if fails else 0)
