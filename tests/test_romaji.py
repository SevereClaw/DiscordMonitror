# -*- coding: utf-8 -*-
"""Японский текст песни латиницей: каны → ромадзи, частицы, пробелы; на Windows — настоящий
анализатор Windows.Globalization.JapanesePhoneticAnalyzer."""
import os
import sys
import tempfile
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
    print(("OK  " if ok else "FAIL"), name, "->", repr(got)[:120])
    if not ok:
        fails.append(name)


# ── каны → латиница ──
for kana, want in [("きょう", "kyou"), ("カンガエテル", "kangaeteru"), ("しゃしん", "shashin"), ("ちょっと", "chotto"),
                   ("まっちゃ", "matcha"), ("ふぁんたじー", "fantajii"), ("ティーン", "tiin"), ("ヴァイオリン", "vaiorin"),
                   ("コーヒー", "koohii"), ("うっせぇ", "ussee"), ("ｶﾀｶﾅ", "katakana"), ("じゅう", "juu"),
                   ("にゃ", "nya"), ("ゃ", "ya"), ("ウォーク", "wooku"), ("みらい", "mirai")]:
    check(f"{kana} → {want}", vd.kana_romaji(kana), want)

# ── слова от анализатора (так отвечает Windows: слово, чтение, начало фразы) ──
W = [("私", "わたし", True), ("は", "は", False), ("今日", "きょう", True), ("も", "も", False),
     ("君", "きみ", True), ("の", "の", False), ("事", "こと", True), ("を", "を", False),
     ("考え", "かんがえ", True), ("てる", "てる", False)]
check("частицы и пробелы", vd.romaji_words(W), "watashi wa kyou mo kimi no koto wo kangaeteru")
check("は в начале фразы — ha", vd.romaji_words([("はな", "はな", True), ("が", "が", False)]), "hana ga")
check("へ-частица — e", vd.romaji_words([("東京", "とうきょう", True), ("へ", "へ", False)]), "toukyou e")
check("знаки и латиница", vd.romaji_words([("「", "", False), ("愛", "あい", True), ("」", "", False),
                                           ("、", "", False), ("baby", "", True), ("！", "", False)]), "ai, baby!")
check("пробел из текста", vd.romaji_words([("夜", "よる", True), ("　", "", False), ("朝", "あさ", True)]), "yoru asa")
check("чтения нет — слово как есть", vd.romaji_words([("鬱", "", True)]), "鬱")

# настоящие ответы Windows (сборка на GitHub, Windows Server без японского языка)
REAL = {
    "新時代はこの未来だ": ([("新", "しん", True), ("時代", "じだい", False), ("は", "は", False), ("この", "この", True),
                     ("未来", "みらい", True), ("だ", "だ", False)], "shinjidai wa kono mirai da"),
    "僕らはまだ知らない夜を越えて行く": ([("僕", "ぼく", True), ("ら", "ら", False), ("は", "は", False), ("まだ", "まだ", True),
                            ("知", "し", True), ("ら", "ら", False), ("ない", "ない", False), ("夜", "よる", True),
                            ("を", "を", False), ("越え", "こえ", True), ("て", "て", False), ("行", "い", True),
                            ("く", "く", False)], "bokura wa mada shiranai yoru wo koete iku"),
    "愛してるって言ってよ": ([("愛", "あい", True), ("して", "して", False), ("る", "る", False), ("って", "って", False),
                    ("言", "い", True), ("って", "って", False), ("よ", "よ", False)], "aishiteru tte itte yo"),
    "うっせぇうっせぇうっせぇわ": ([("うっせぇうっ", "うっせぇうっ", True), ("せぇうっせぇわ", "せぇうっせぇわ", True)],
                       "usseeusseeusseewa"),
    "東京の空へ": ([("東京", "とうきょう", True), ("の", "の", False), ("空", "そら", True), ("へ", "へ", False)],
              "toukyou no sora e"),
}
for line, (words, want) in REAL.items():
    check(f"Windows: {line}", vd.romaji_words(words), want)

# ── строчка в статусе ──
real_words = vd._ja_words
vd._ja_words = lambda text: W
vd.romaji.cache_clear()
check("японская строчка", vd.romaji("私は今日も君の事を考えてる"), "watashi wa kyou mo kimi no koto wo kangaeteru")
check("не японская — как есть", vd.romaji("Group of blood on the sleeve"), "Group of blood on the sleeve")
tr = {"app": "AIMP", "title": "x", "artist": "y", "album": "", "playing": True, "time": 5, "length": 200,
      "src": "system"}
cfg = {"lyrics": "state", "covers": False, "ytmusic": False, "file_covers": False}
check("в статусе — латиницей", vd.build_activity(tr, cfg, "私は今日も君の事を考えてる")["state"],
      "♪ watashi wa kyou mo kimi no koto wo kangaeteru")
check("выключено — как в песне", vd.build_activity(tr, dict(cfg, romaji=False), "私は今日も君の事を考えてる")["state"],
      "♪ 私は今日も君の事を考えてる")


def broken(text):
    raise OSError("нет анализатора")


vd._ja_words = broken
vd.romaji.cache_clear()
check("Windows не смогла — как в песне", vd.romaji("新時代"), "新時代")
check("…и причина видна", "нет анализатора" in vd.ROMAJI_STATUS["error"], True)
vd._ja_words = real_words
vd.romaji.cache_clear()

# ── настоящий анализатор Windows ──
if sys.platform == "win32":
    for line in ["私は今日も君の事を考えてる", *REAL, "残酷な天使のテーゼ", "廻廻奇譚", "米津玄師"]:
        try:
            words = vd._ja_words(line)
            print("  ", line, "→", vd.romaji_words(words), "|", [(w[0], w[1], w[2]) for w in words])
        except Exception as e:
            print("  ", line, "→ ошибка:", type(e).__name__, e)
    check("Windows: обычная фраза", vd.romaji("私は今日も君の事を考えてる"),
          "watashi wa kyou mo kimi no koto wo kangaeteru")
    for line, (words, want) in REAL.items():
        check(f"Windows сейчас: {line}", vd.romaji(line), want)
else:
    print("   не Windows — настоящий анализатор не проверяется")

print("ИТОГ:", "ошибок нет" if not fails else f"ошибки: {fails}")
sys.exit(1 if fails else 0)
