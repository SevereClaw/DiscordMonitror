# -*- coding: utf-8 -*-
"""
Music → Discord: показывает в статусе Discord, что сейчас играет —
в VLC и в любом приложении, которое видит Windows (Spotify, браузер, AIMP…).
Системные медиасессии требуют пакетов winrt (см. requirements.txt);
без них работает только VLC.
"""
import asyncio
import base64
import datetime as dt
import ctypes
import ctypes.wintypes
import csv
import functools
import hashlib
import json
import os
import queue
import sqlite3
import re
import struct
import sys
import threading
import time
import tkinter as tk
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from tkinter import messagebox
from tkinter import font as tkfont

import updater

try:
    from winrt.windows.media.control import \
        GlobalSystemMediaTransportControlsSessionManager as MediaManager
    HAS_SMTC = True
except Exception:
    HAS_SMTC = False

try:
    import pystray
    from PIL import Image
    HAS_TRAY = True
except Exception:
    HAS_TRAY = False

APP_NAME = "Music → Discord"
UPDATE_REPO = "SevereClaw/DiscordMonitror"
UPDATE_ASSET = "Music-Discord.exe"
CFG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "VLCDiscord")
CFG_PATH = os.path.join(CFG_DIR, "config.json")
CRASH_LOG = os.path.join(CFG_DIR, "crash.log")
START_MARK = os.path.join(CFG_DIR, "starting.flag")     # есть при старте — прошлый запуск упал сразу
SAFE_FILE = os.path.join(CFG_DIR, "safe_titlebar.txt")  # номер сборки, в которой включён безопасный режим
SAFE_TITLEBAR = False                                     # True — стандартный заголовок Windows


def log_crash(where, exc=None):
    """Ошибку — в crash.log (окна консоли у программы нет, иначе падение не оставляет следа)."""
    import traceback
    try:
        os.makedirs(CFG_DIR, exist_ok=True)
        text = "".join(traceback.format_exception(*exc)) if exc else traceback.format_exc()
        with open(CRASH_LOG, "a", encoding="utf-8") as f:
            f.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} · {where} · "
                    f"сборка {updater.current_build() or '?'} · {sys.platform}\n{text}")
        if os.path.getsize(CRASH_LOG) > 512 * 1024:          # не копим бесконечно
            with open(CRASH_LOG, "r+", encoding="utf-8", errors="replace") as f:
                tail = f.read()[-256 * 1024:]
                f.seek(0), f.truncate(), f.write(tail)
    except Exception:
        pass


def install_crash_log():
    sys.excepthook = lambda *e: log_crash("main", e)
    threading.excepthook = lambda a: log_crash(f"поток {a.thread.name if a.thread else '?'}",
                                               (a.exc_type, a.exc_value, a.exc_traceback))
    try:                                   # падение внутри Windows/Tk (не Python) — тоже в файл
        import faulthandler
        os.makedirs(CFG_DIR, exist_ok=True)
        install_crash_log.fh = open(CRASH_LOG, "a", encoding="utf-8")
        faulthandler.enable(install_crash_log.fh)
    except Exception:
        pass
VLCRC = os.path.join(os.environ.get("APPDATA", ""), "vlc", "vlcrc")
AUDIO_EXT = r"\.(mp3|flac|wav|m4a|ogg|opus|aac|wma|mp4|mkv|webm)$"

DEFAULT_CFG = {
    "client_id": "",
    "vlc_port": 8088,
    "vlc_password": "",
    "covers": True,
    "file_covers": True,        # обложка, встроенная в сам файл (MP3 Плеер, VLC) → временный хостинг
    "show_paused": True,
    "pause_hide_min": 10,       # пауза дольше стольких минут — статус убираем (0 — никогда)
    "week_digest": True,        # в начале недели — уведомление «Итоги недели»
    "show_delay": 10,           # показывать новый трек, только если он играет столько секунд
    "lyrics": "off",            # текст песни: off | details | state
    "romaji": True,             # японские строчки — латиницей
    "anime_songs": True,        # опенинг/эндинг из аниме — в статусе (AnimeThemes)
    "autostart": False,
    "auto_update": True,        # сама ставит новые сборки с GitHub
    "update_checked": 0,
    "buttons": ["youtube", "yandex"],
    "hotkey": "Ctrl+Alt+H",
    "blacklist": [],
    "hidden_sites": None,          # None — список по умолчанию (HIDDEN_SITES_DEFAULT)
    "hide_unknown_sites": True,    # видео из браузера, пока не понятно, с какого оно сайта, — не показывать
    "source_mode": "auto",      # auto | vlc | system
    "multi": "auto",            # музыка и видео сразу: auto | music | video | both
    "client_id_video": "",      # второе приложение Discord — для карточки «Смотрит» (режим both)
    "video_image": "",          # картинка видео, если нет превью: ключ Art Assets второго приложения или https
    "vpn_card": True,           # карточка «VPN» из NekoBoxP3R (страна, время, ссылка на репозиторий)
    "client_id_vpn": "",        # третье приложение Discord — для карточки VPN
    "vpn_show_server": True,    # показывать название сервера во второй строке
    "vpn_stats": True,          # пинг и трафик за подключение (из NekoBoxP3R)
    "vpn_not_game": True,       # VPN — не игра: «Соревнуется в NekoBoxP3R», а не «Играет в»
    "ignore_apps": [],
    "fallback_image": "logo",   # ключ картинки из Art Assets в Discord или https-ссылка
    "badge": "none",            # значок в углу обложки: none | logo | app
    "browser_icon": "youtube",  # какой значок ставить для музыки из браузера
    "fmt_details": "{title}",   # строка 1
    "fmt_state": "{artist}",    # строка 2
    "fmt_large": "{album}",     # подпись при наведении на обложку
    "list_shows": "state",      # что видно в списке участников: state | details | name
    "lastfm_on": False,
    "lastfm_key": "",
    "lastfm_secret": "",
    "lastfm_session": "",
    "lastfm_user": "",
    "tray_hint_shown": False,
}

# Кнопки под статусом: id → (название в списке, подпись кнопки, шаблон ссылки)
BUTTONS = {
    "none":    ("— нет —", "", ""),
    "youtube": ("YouTube", "▶ Найти на YouTube", "https://www.youtube.com/results?search_query={q}"),
    "yandex":  ("Яндекс Музыка", "Слушать в Яндекс Музыке", "https://music.yandex.ru/search?text={q}"),
    "spotify": ("Spotify", "Открыть в Spotify", "https://open.spotify.com/search/{q}"),
    "vk":      ("VK Музыка", "Найти в VK Музыке", "https://vk.com/audio?q={q}"),
    "genius":  ("Genius (текст)", "Текст песни", "https://genius.com/search?q={q}"),
}


# ───────────────────────── конфиг ─────────────────────────
def load_cfg():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(CFG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    if not cfg["vlc_password"]:
        cfg["vlc_password"] = uuid.uuid4().hex[:12]
    if cfg["badge"] is True:            # старые настройки: галочка → «мой логотип»
        cfg["badge"] = "logo"
    elif cfg["badge"] is False:
        cfg["badge"] = "none"
    return cfg


def save_cfg(cfg):
    os.makedirs(CFG_DIR, exist_ok=True)
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


# ───────────────────────── настройка VLC ─────────────────────────
def vlc_is_running():
    try:
        out = os.popen('tasklist /FI "IMAGENAME eq vlc.exe" /NH').read().lower()
        return "vlc.exe" in out
    except Exception:
        return False


def configure_vlc(port, password):
    """Включает веб-интерфейс VLC (только локально) прямо в vlcrc."""
    os.makedirs(os.path.dirname(VLCRC), exist_ok=True)
    lines = []
    if os.path.exists(VLCRC):
        with open(VLCRC, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()

    wanted = {"http-password": password, "http-port": str(port), "http-host": "127.0.0.1"}
    seen = set()
    extraintf_done = False
    out = []
    for line in lines:
        m = re.match(r"^#?\s*([\w-]+)=(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2).strip()
            if key == "extraintf":
                mods = [x for x in val.split(":") if x] if not line.startswith("#") else []
                if "http" not in mods:
                    mods.append("http")
                out.append("extraintf=" + ":".join(mods))
                extraintf_done = True
                continue
            if key in wanted:
                if key not in seen:
                    out.append(f"{key}={wanted[key]}")
                    seen.add(key)
                continue
        out.append(line)

    if not extraintf_done:
        out.append("extraintf=http")
    for k, v in wanted.items():
        if k not in seen:
            out.append(f"{k}={v}")

    with open(VLCRC, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


# ───────────────────────── чтение VLC ─────────────────────────
def vlc_http(port, password, what):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/requests/{what}")
    token = base64.b64encode(f":{password}".encode()).decode()
    req.add_header("Authorization", "Basic " + token)
    with urllib.request.urlopen(req, timeout=2) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def vlc_current_path(port, password):
    """Полный путь к текущему файлу (для чёрного списка по папкам)."""
    def walk(node):
        if node.get("current") and node.get("uri"):
            return node["uri"]
        for c in node.get("children") or []:
            r = walk(c)
            if r:
                return r
        return None

    uri = walk(vlc_http(port, password, "playlist.json"))
    if not uri:
        return ""
    if uri.startswith("file:///"):
        return urllib.parse.unquote(uri[8:]).replace("/", "\\")
    return urllib.parse.unquote(uri)


def parse_http(st):
    state = st.get("state", "stopped")
    if state == "stopped":
        return None
    meta = (st.get("information") or {}).get("category", {}).get("meta", {}) or {}
    filename = meta.get("filename") or ""
    title = meta.get("title") or meta.get("now_playing") or filename or "Неизвестный трек"
    title = re.sub(AUDIO_EXT, "", title, flags=re.I)
    artist = meta.get("artist") or meta.get("album_artist") or ""
    album = meta.get("album") or ""
    if not artist and " - " in title:          # «Исполнитель - Трек.mp3» без тегов
        artist, title = [x.strip() for x in title.split(" - ", 1)]
    art = meta.get("artwork_url") or ""          # VLC сам достаёт обложку из файла
    cover_file = urllib.parse.unquote(art[8:]).replace("/", "\\") if art.startswith("file:///") else ""
    return {
        "title": title, "artist": artist, "album": album, "filename": filename, "path": "",
        "cover_file": cover_file,
        "playing": state == "playing",
        "time": int(st.get("time") or 0),
        "length": int(st.get("length") or 0),
        "src": "vlc", "app": "VLC", "via": "http",
    }


user32 = ctypes.windll.user32 if os.name == "nt" else None
kernel32 = ctypes.windll.kernel32 if os.name == "nt" else None
VLC_TITLE_RE = r" - (VLC media player|Медиапроигрыватель VLC|VLC)$"


def vlc_window_title():
    """Запасной вариант: название из заголовка окна VLC."""
    if not user32:
        return None
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    def cb(hwnd, _):
        n = user32.GetWindowTextLengthW(hwnd)
        if n:
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if re.search(VLC_TITLE_RE, buf.value):
                found.append(buf.value)
        return True

    user32.EnumWindows(cb, 0)
    if not found:
        return None
    raw = re.sub(VLC_TITLE_RE, "", found[0]).strip()
    t = re.sub(AUDIO_EXT, "", raw, flags=re.I)
    if not t:
        return None
    artist, title = "", t
    if " - " in t:
        artist, title = [x.strip() for x in t.split(" - ", 1)]
    return {"title": title, "artist": artist, "album": "", "filename": raw, "path": "",
            "playing": True, "time": 0, "length": 0, "src": "vlc", "app": "VLC", "via": "title"}


# ───────────────────────── системные медиасессии Windows ─────────────────────────
APP_NAMES = [
    ("spotify", "Spotify"), ("yandexmusic", "Яндекс Музыка"), ("yandex.music", "Яндекс Музыка"),
    ("desktop.music", "Яндекс Музыка"), ("music.yandex", "Яндекс Музыка"), ("aimp", "AIMP"),
    ("foobar", "foobar2000"), ("vlc", "VLC"), ("chrome", "Chrome"), ("msedge", "Edge"),
    ("firefox", "Firefox"), ("opera", "Opera"), ("yandex", "Яндекс Браузер"),
    ("telegram", "Telegram"), ("zunemusic", "Медиаплеер"), ("music.ui", "Медиаплеер"),
    ("itunes", "iTunes"), ("deezer", "Deezer"), ("vk", "VK"), ("soundcloud", "SoundCloud"),
]


def app_label(app_id):
    low = (app_id or "").lower()
    for key, name in APP_NAMES:
        if key in low:
            return name
    name = re.split(r"[!\\/]", app_id or "?")[-1]
    return re.sub(r"\.exe$", "", name, flags=re.I) or "?"


THUMBS_DIR = os.path.join(CFG_DIR, "thumbs")
_thumb_cache = {}          # (app_id, title, artist) -> (путь к файлу превью или "", когда проверяли)
THUMB_STATUS = {"error": "", "method": ""}     # для строки состояния в окне


def _ibuffer_bytes(buf):
    """Байты из WinRT IBuffer — несколькими способами (зависит от версии пакетов winrt)."""
    n = int(buf.length)
    errors = []
    try:                                           # 1) buffer protocol
        data = bytes(memoryview(buf))[:n]
        if len(data) == n:
            THUMB_STATUS["method"] = "memoryview"
            return data
    except Exception as e:
        errors.append(f"memoryview: {e}")
    try:                                           # 2) CryptographicBuffer.CopyToByteArray
        from winrt.windows.security.cryptography import CryptographicBuffer
        arr = CryptographicBuffer.copy_to_byte_array(buf)
        data = bytes(arr)
        if len(data) == n:
            THUMB_STATUS["method"] = "CryptographicBuffer"
            return data
    except Exception as e:
        errors.append(f"CryptographicBuffer: {e}")
    try:                                           # 3) DataReader побайтово (медленно, но надёжно)
        from winrt.windows.storage.streams import DataReader
        r = DataReader.from_buffer(buf)
        data = bytes(r.read_byte() for _ in range(n))
        THUMB_STATUS["method"] = "DataReader"
        return data
    except Exception as e:
        errors.append(f"DataReader: {e}")
    raise RuntimeError("; ".join(errors)[:200])


async def _thumb_file(props, key):
    """Превью из медиасессии Windows (у YouTube — кадр ролика) → файл."""
    hit = _thumb_cache.get(key)
    if hit and (hit[0] or time.monotonic() - hit[1] < 12):   # неудачу — повторить через 12 с
        return hit[0]
    path = ""
    try:
        from winrt.windows.storage.streams import Buffer, InputStreamOptions
        ref = props.thumbnail
        if ref is None:
            THUMB_STATUS["error"] = "Windows не даёт превью для этого видео"
        else:
            stream = await ref.open_read_async()
            size = int(stream.size)
            if not 200 < size < 6_000_000:
                THUMB_STATUS["error"] = f"странный размер превью: {size}"
            else:
                res = await stream.read_async(Buffer(size), size, InputStreamOptions.READ_AHEAD)
                data = _ibuffer_bytes(res)            # читать из того буфера, что ВЕРНУЛИ
                if len(data) > 200:
                    os.makedirs(THUMBS_DIR, exist_ok=True)
                    h = hashlib.md5(data).hexdigest()
                    ext = ".png" if data[:4] == b"\x89PNG" else ".jpg"
                    path = os.path.join(THUMBS_DIR, h[:16] + ext)
                    if not os.path.isfile(path):
                        with open(path, "wb") as f:
                            f.write(data)
                    THUMB_STATUS["error"] = ""
    except Exception as e:
        THUMB_STATUS["error"] = f"{type(e).__name__}: {e}"[:160]
        path = ""
    if len(_thumb_cache) > 200:
        _thumb_cache.clear()
    _thumb_cache[key] = (path, time.monotonic())
    return path


async def _smtc_read():
    mgr = await MediaManager.request_async()
    cur = mgr.get_current_session()
    cur_id = cur.source_app_user_model_id if cur else None
    out = []
    for s in mgr.get_sessions():
        try:
            status = int(s.get_playback_info().playback_status)   # 4 — играет, 5 — пауза
            if status not in (4, 5):
                continue
            props = await s.try_get_media_properties_async()
            title = (props.title or "").strip()
            if not title:
                continue
            app_id = s.source_app_user_model_id or ""
            artist = (props.artist or props.album_artist or "").strip()
            artist = re.sub(r"\s*-\s*Topic$", "", artist)          # YouTube «Кино - Topic»
            extra = {}
            if app_label(app_id) in BROWSERS:
                fix = pirate_fix(title, artist)
                if fix and not fix[0]:
                    continue                               # «A site is playing media» и вкладку не узнали
                if fix:                                    # фильм/серия: нормальное название
                    title, artist = fix[0], fix[1]
                    extra = {"pirate": True, "site": fix[2] or "", "page": fix[3]}
            if extra:
                pass
            elif not artist and " - " in title:
                artist, title = [x.strip() for x in title.split(" - ", 1)]
            elif artist and title.lower().startswith(artist.lower() + " - "):
                title = title[len(artist) + 3:].strip()           # «Кино - Звезда…» от канала «Кино»

            pos = length = 0
            try:
                tl = s.get_timeline_properties()
                length = int((tl.end_time - tl.start_time).total_seconds())
                pos = tl.position.total_seconds()
                if status == 4 and tl.last_updated_time:
                    lag = (dt.datetime.now(dt.timezone.utc) - tl.last_updated_time).total_seconds()
                    if 0 <= lag < max(length, 1) + 60:
                        pos += lag
                if length <= 0 or pos > length + 5:
                    length = pos = 0
            except Exception:
                pass

            cover_file = ""
            if app_label(app_id) in BROWSERS:              # превью ролика (YouTube и т.п.)
                cover_file = await _thumb_file(props, (app_id, title, artist))
            out.append({
                "title": title, "artist": artist, "album": (props.album_title or "").strip(),
                "filename": "", "path": "",
                "playing": status == 4, "time": int(pos), "length": length,
                "src": app_id, "app": app_label(app_id), "via": "smtc",
                "current": app_id == cur_id, "cover_file": cover_file, **extra,
            })
        except Exception:
            continue
    return out


def smtc_sessions():
    if not HAS_SMTC:
        return []
    try:
        return asyncio.run(_smtc_read())
    except Exception:
        return []


# ───────────────────────── MP3 Плеер (прямой канал) ─────────────────────────
# MP3 Плеер сам пишет, что играет, в этот файл (раз в пару секунд).
# Так у нас есть точная позиция, путь к файлу (для чёрного списка по папкам)
# и строка из его локального .lrc — без угадывания по медиасессиям Windows.
MP3P_PATH = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "MP3Player", "nowplaying.json")
MP3P_APP = "MP3 Плеер"


def read_mp3player():
    try:
        with open(MP3P_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    if d.get("v") != 1 or d.get("state") not in ("playing", "paused"):
        return None
    age = time.time() - float(d.get("updated") or 0)
    if age > 8:                                   # плеер закрыт или завис
        return None
    title = (d.get("title") or "").strip()
    if not title:
        return None
    artist = (d.get("artist") or "").strip()
    if not artist:                                # без тегов плеер берёт имя файла: «Исполнитель — Песня»
        m = re.match(r"^(.+?)\s+[—–-]\s+(.+)$", title)
        if m:
            artist, title = m.group(1).strip(), m.group(2).strip()
    playing = d.get("state") == "playing"
    pos = float(d.get("position") or 0) + (age if playing else 0)
    length = int(d.get("length") or 0)
    path = d.get("path") or ""
    return {
        "title": title, "artist": artist, "album": (d.get("album") or "").strip(),
        "filename": os.path.basename(path), "path": path,
        "playing": playing, "time": int(min(pos, length) if length else pos), "length": length,
        "src": "mp3player", "app": MP3P_APP, "via": "mp3player",
        "has_lyrics": bool(d.get("has_lyrics")), "lyric": d.get("lyric"),
        "ptime": pos, "lyric_next": d.get("lyric_next"), "lyric_next_at": d.get("lyric_next_at"),
        "lyric_pos": float(d.get("position") or 0),          # позиция, на которой плеер назвал строку
        "fav": "♥" if d.get("fav") else "", "ab": ("🔁 A–B " + d["ab"]) if d.get("ab") else "",
        "skin": d.get("skin") or "",
        "cover_file": d.get("cover_file") or "", "cover_hash": d.get("cover_hash") or "",
    }


def _same_song(a, b):
    return (a["title"].casefold() == b["title"].casefold()
            and (not a["artist"] or not b["artist"] or a["artist"].casefold() == b["artist"].casefold()))


# ───────────────────────── чёрный список ─────────────────────────
HIDDEN_SITES_DEFAULT = [
    "rule34archive.com", "rule34.xxx", "rule34video.com", "rule34.paheal.net", "rule34",
    "pornhub", "xvideos", "xnxx", "xhamster", "redtube", "youporn", "spankbang", "eporner",
    "hentai", "nhentai", "onlyfans", "porn", "порно",
]


_HIDDEN_NOW = list(HIDDEN_SITES_DEFAULT)      # текущий список — нужен и поиску вкладок


def hidden_sites(cfg):
    v = cfg.get("hidden_sites")
    return HIDDEN_SITES_DEFAULT if v is None else v


def _hidden_patterns(patterns):
    return [p.strip().lower() for p in patterns if p.strip() and not p.strip().startswith("#")]


def host_is_hidden(host, patterns):
    host = (host or "").lower()
    return bool(host) and any(p in host for p in _hidden_patterns(patterns))


def is_hidden_site(track, cfg):
    """Видео с сайта из списка «Скрытые сайты» — не показывать нигде (ни в Discord, ни в истории).
    Проверяем адрес вкладки, а также название и канал (у таких сайтов в заголовке часто их имя).
    Пока не понятно, с какого сайта видео, и включено «неизвестные не показывать» — тоже скрываем."""
    if not is_video(track):
        return False
    pats = _hidden_patterns(hidden_sites(cfg))
    _HIDDEN_NOW[:] = pats
    info = VIDEO_LINKS.get(track) or {}
    host = (urllib.parse.urlsplit(info.get("url") or "").hostname or "").lower()
    hay = " ".join([track.get("title", ""), track.get("artist", ""), track.get("album", ""),
                    track.get("page", "")]).lower()
    for p in pats:
        if (host and (p in host)) or p.replace(".com", "").replace(".xxx", "") in hay:
            return True
    if not info and cfg.get("hide_unknown_sites", True):
        if not VIDEO_LINKS.missing(track):
            return True                   # ещё ищем, с какого сайта, — пару секунд подождём
        # сайт так и не определился (Rutube, аниме-сайты, Chrome без вкладок):
        # показываем, если только в Firefox сейчас не открыт скрытый сайт
        if track.get("app") == "Firefox":
            try:
                if any(host_is_hidden(urllib.parse.urlsplit(u).hostname, pats) for _, u in firefox_tabs()):
                    return True
            except Exception:
                return True
    return False


def is_blacklisted(track, patterns):
    """Строка с \\ / или : — папка/путь; иначе — кусок названия, исполнителя или имени файла."""
    hay = " ".join([track.get("artist", ""), track.get("title", ""),
                    track.get("filename", ""), track.get("app", "")]).lower()
    path = (track.get("path") or "").lower().replace("/", "\\")
    for p in patterns:
        p = p.strip().lower()
        if not p or p.startswith("#"):
            continue
        if "\\" in p or "/" in p or ":" in p:
            if path and p.replace("/", "\\").rstrip("\\") in path:
                return True
        elif p in hay or (path and p in path):
            return True
    return False


# ───────────────────────── обложки ─────────────────────────
_cover_cache = {}


def _norm(s):
    s = re.sub(r"[\(\[].*?[\)\]]", " ", (s or "").casefold())
    return re.sub(r"[^\w]+", " ", s).strip()


def _within(a, b):
    """Одно содержит другое целыми словами («lyn» в «lyn inaizumi»); пустое не совпадает ни с чем."""
    return bool(a and b) and (f" {a} " in f" {b} " or f" {b} " in f" {a} ")


def _alphabet(s):
    return "cyr" if re.search(r"[а-яё]", s) else "lat" if re.search(r"[a-z]", s) else "other"


# только явные разделители: «и», «and», «x» бывают частью названия группы («Король и Шут»)
_ARTIST_SPLIT = re.compile(r"\s*(?:[/&,;・×]|\b(?:feat|ft|featuring)\b\.?)\s*", re.I)


def _artist_names(s):
    """«Lyn / ATLUS Sound Team» → {"lyn / atlus sound team" целиком, "lyn", "atlus sound team"}."""
    return {n for n in [_norm(s)] + [_norm(p) for p in _ARTIST_SPLIT.split(s or "")] if n}


def itunes_pick(res, artist, title, album="", length=0, strict=False):
    """Подходящий результат поиска iTunes: тот же исполнитель — и тот же альбом, иначе та же песня.
    Чужого исполнителя не берём: поиск выдаёт и посторонние треки, а раньше без проверки
    в статус попадал чужой альбом (у Lyn Inaizumi — сборник про Соника, где она лишь «feat.»).
    strict — имя, записанное другим алфавитом, не прощать (поиск только по названию)."""
    na, nt, nal = _norm(artist), _norm(title), _norm(album)
    mine = _artist_names(artist)

    def same_artist(x):
        if not na:
            return True
        theirs = _artist_names(x.get("artistName")) | _artist_names(x.get("collectionArtistName"))
        if any(_within(a, b) for a in mine for b in theirs):
            return True
        if f" {na} " in " " + re.sub(r"[^\w]+", " ", (x.get("trackName") or "").casefold()) + " ":
            return True                           # «Песня (feat. Исполнитель)»
        # «Кино» и «Kino»: имя записано другим алфавитом — сравнить нельзя, решает название
        return not strict and bool(theirs) and all(_alphabet(n) != _alphabet(na) for n in theirs)

    cands = [x for x in res if x.get("artworkUrl100") and same_artist(x)]
    same_song = [x for x in cands if _within(nt, _norm(x.get("trackName")))]
    if nal:                                       # тот же альбом (без исполнителя — и та же песня)
        hit = next((x for x in (cands if na else same_song)
                    if _within(nal, _norm(x.get("collectionName")))), None)
        if hit:
            return hit
    if length:                                    # сначала та же версия: не концерт и не ремикс
        same_song.sort(key=lambda x: abs((x.get("trackTimeMillis") or 0) / 1000 - length) > 5)
    return same_song[0] if same_song else None


def itunes_search(term, limit=25):
    q = urllib.parse.quote(term.strip())
    with urllib.request.urlopen(
            f"https://itunes.apple.com/search?term={q}&entity=song&limit={limit}", timeout=5) as r:
        return json.loads(r.read().decode()).get("results") or []


def find_cover(artist, title, album="", length=0):
    """Обложка из iTunes. Если известен альбом — берём трек именно из этого альбома."""
    key = (artist.lower(), title.lower(), album.lower())
    if key in _cover_cache:
        return _cover_cache[key]
    url = None
    try:
        best = itunes_pick(itunes_search(f"{artist} {title}"), artist, title, album, length)
        if not best and artist.strip() and title.strip():
            # iTunes ищет все слова сразу: «Lyn Inaizumi Last Surprise» не находит песню,
            # записанную на «Lyn». Тогда ищем по одному названию и сверяем исполнителя.
            best = itunes_pick(itunes_search(title), artist, title, album, length, strict=True)
        if best:
            url = best["artworkUrl100"].replace("100x100bb", "512x512bb").replace("100x100", "512x512")
    except Exception:
        pass
    _cover_cache[key] = url
    return url


# ───────────────────────── обложки из самого файла ─────────────────────────
# Discord показывает в статусе только картинки по ссылке из интернета.
# Поэтому обложку из MP3/FLAC один раз загружаем на litterbox.catbox.moe (удаляется
# сама через 3 дня) и запоминаем ссылку по хешу картинки.
COVERS_DB = os.path.join(CFG_DIR, "file_covers_v2.json")      # v2: только проверенные ссылки
DISCORD_UA = "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)"


def _looks_like_image(head):
    return (head[:3] == b"\xff\xd8\xff" or head[:8] == b"\x89PNG\r\n\x1a\n"
            or (head[:4] == b"RIFF" and head[8:12] == b"WEBP") or head[:6] in (b"GIF87a", b"GIF89a"))


def check_image_url(url):
    """Скачать начало картинки так, как это делает Discord. True — картинка доступна."""
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": DISCORD_UA, "Range": "bytes=0-63"})
            with urllib.request.urlopen(req, timeout=10) as r:
                if r.status in (200, 206) and _looks_like_image(r.read(64)):
                    return True
        except Exception:
            pass
        time.sleep(1.5)                          # хостингу нужна пара секунд после загрузки
    return False
UPLOAD_HOSTS = [
    ("https://litterbox.catbox.moe/resources/internals/api.php", {"reqtype": "fileupload", "time": "72h"},
     70 * 3600),
    ("https://catbox.moe/user/api.php", {"reqtype": "fileupload"}, 365 * 24 * 3600),
]


def _multipart(fields, file_field, filename, data, mime):
    boundary = "----mp3cover" + uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    out.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; "
                f"filename=\"{filename}\"\r\nContent-Type: {mime}\r\n\r\n").encode())
    out.append(data)
    out.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


class FileCovers:
    def __init__(self):
        self.lock = threading.Lock()
        self.busy = set()
        self.last_error = ""
        self.hashes = {}         # (путь, время, размер) -> md5, чтобы не читать файл каждый раз
        try:
            with open(COVERS_DB, "r", encoding="utf-8") as f:
                self.db = json.load(f)
        except Exception:
            self.db = {}

    def _save(self):
        try:
            os.makedirs(CFG_DIR, exist_ok=True)
            now = time.time()
            self.db = {k: v for k, v in self.db.items() if v.get("until", 0) > now}
            with open(COVERS_DB, "w", encoding="utf-8") as f:
                json.dump(self.db, f)
        except Exception:
            pass

    def url_for(self, path, key=None):
        """Ссылка на обложку или None (тогда загрузка уже пошла в фоне)."""
        if not path or not os.path.isfile(path) or os.path.getsize(path) < 200:
            return None
        if not key:
            try:
                st = os.stat(path)
                ident = (path, st.st_mtime, st.st_size)
                key = self.hashes.get(ident)
                if not key:
                    with open(path, "rb") as f:
                        key = hashlib.md5(f.read()).hexdigest()
                    self.hashes[ident] = key
            except Exception:
                return None
        with self.lock:
            hit = self.db.get(key)
            if hit and hit.get("until", 0) > time.time():
                return hit["url"]
            if key in self.busy:
                return None
            self.busy.add(key)
        threading.Thread(target=self._upload, args=(path, key), daemon=True).start()
        return None

    def _upload(self, path, key):
        try:
            with open(path, "rb") as f:
                data = f.read()
            # тип — по содержимому (у VLC файл обложки бывает без расширения)
            if data[:8] == b"\x89PNG\r\n\x1a\n":
                ext, mime = ".png", "image/png"
            elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                ext, mime = ".webp", "image/webp"
            else:
                ext, mime = ".jpg", "image/jpeg"
            for url, fields, ttl in UPLOAD_HOSTS:
                try:
                    body, ctype = _multipart(fields, "fileToUpload", "cover" + ext, data, mime)
                    req = urllib.request.Request(url, data=body, method="POST")
                    req.add_header("Content-Type", ctype)
                    req.add_header("User-Agent", "MusicDiscord/1.0")
                    with urllib.request.urlopen(req, timeout=20) as r:
                        link = r.read().decode("utf-8", "replace").strip()
                    if link.startswith("https://") and not check_image_url(link):
                        self.last_error = f"{url.split('/')[2]} не отдаёт картинку Discord"
                        continue
                    if link.startswith("https://"):
                        with self.lock:
                            self.db[key] = {"url": link, "until": time.time() + ttl}
                            self._save()
                        self.last_error = ""
                        return
                    self.last_error = link[:120]
                except Exception as e:
                    self.last_error = f"{url.split('/')[2]}: {e}"
        finally:
            with self.lock:
                self.busy.discard(key)


FILE_COVERS = FileCovers()


# ───────────────────────── Discord IPC ─────────────────────────
COVER_SRC = {"last": ""}   # откуда взята обложка в последнем статусе (для строки состояния)
MP_CACHE = {}        # (client_id, ссылка) -> «mp:external/…», который вернул Discord
BAD_IMAGES = {}      # ссылка -> когда Discord её не принял (10 минут пробуем другую)


def image_ok(url):
    t = BAD_IMAGES.get(url)
    return not t or time.time() - t > 600


# ───────────────────────── своя обложка для трека / альбома ─────────────────────────
def _ckey(*parts):
    return "|".join(re.sub(r"\s+", " ", (p or "").casefold().replace("ё", "е")).strip() for p in parts)


def cover_keys(track):
    """Ключи «трек» и «альбом» для словаря custom_covers."""
    t = "t:" + _ckey(track.get("artist"), track.get("title"))
    a = "a:" + _ckey(track.get("artist"), track.get("album")) if (track.get("album") or "").strip() else None
    return t, a


def custom_cover(cfg, track):
    """(картинка, 'трек'/'альбом') — заданная вручную, или (None, None)."""
    cc = cfg.get("custom_covers") or {}
    t, a = cover_keys(track)
    if cc.get(t):
        return cc[t], "трек"
    if a and cc.get(a):
        return cc[a], "альбом"
    return None, None


PORTAL_URL = "https://discord.com/developers/applications"
GUIDE_URL = f"https://github.com/{UPDATE_REPO}#как-подключить-к-discord"


def parse_app_id(text):
    """Что бы ни вставили в поле Application ID → (id, "") или ("", что не так).
    Понимает ID с пробелами и ссылку на страницу приложения; узнаёт Public Key,
    токен бота и Client Secret, которые чаще всего копируют по ошибке."""
    s = (text or "").strip().strip("\"'`«»")
    if not s:
        return "", "Поле пустое. Скопируй Application ID кнопкой Copy на странице приложения."
    m = re.search(r"/applications/(\d{17,20})(?!\d)", s)
    if m:
        return m.group(1), ""
    digits = re.sub(r"[\s\u200b\u00a0]", "", s)
    if digits.isdigit():
        if 17 <= len(digits) <= 20:
            return digits, ""
        return "", (f"Здесь {len(digits)} цифр, а в Application ID их 17–20. "
                    "Скопируй его кнопкой Copy — так ничего не потеряется.")
    if re.fullmatch(r"[0-9a-fA-F]{64}", s):
        return "", ("Это Public Key (длинная строка из букв и цифр). Нужна строчка выше — "
                    "APPLICATION ID, в ней только цифры.")
    if len(s) > 50 and s.count(".") == 2:
        return "", ("Это токен бота — он здесь не нужен (и никому его не показывай). "
                    "Нужен APPLICATION ID со страницы General Information: только цифры.")
    if re.fullmatch(r"[A-Za-z0-9_\-]{32}", s):
        return "", ("Это похоже на Client Secret. Нужен APPLICATION ID со страницы "
                    "General Information: только цифры.")
    return "", "Application ID — это только цифры (17–20 штук). Скопируй его кнопкой Copy."


def discord_running():
    """Запущена ли программа Discord (обычная, PTB или Canary). None — узнать не удалось."""
    if os.name != "nt":
        return None
    try:
        W = ctypes.wintypes

        class PE(ctypes.Structure):
            _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", W.DWORD),
                        ("cntThreads", W.DWORD), ("th32ParentProcessID", W.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", W.DWORD),
                        ("szExeFile", ctypes.c_wchar * 260)]
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.restype = W.HANDLE
        k32.CreateToolhelp32Snapshot.argtypes = [W.DWORD, W.DWORD]
        k32.Process32FirstW.argtypes = [W.HANDLE, ctypes.POINTER(PE)]
        k32.Process32NextW.argtypes = [W.HANDLE, ctypes.POINTER(PE)]
        k32.CloseHandle.argtypes = [W.HANDLE]
        snap = k32.CreateToolhelp32Snapshot(2, 0)            # TH32CS_SNAPPROCESS
        if not snap or snap == W.HANDLE(-1).value:
            return None
        try:
            pe = PE()
            pe.dwSize = ctypes.sizeof(PE)
            ok = k32.Process32FirstW(snap, ctypes.byref(pe))
            while ok:
                if pe.szExeFile.lower() in ("discord.exe", "discordptb.exe", "discordcanary.exe",
                                            "discorddevelopment.exe"):
                    return True
                ok = k32.Process32NextW(snap, ctypes.byref(pe))
            return False
        finally:
            k32.CloseHandle(snap)
    except Exception:
        return None


class DiscordError(ConnectionError):
    """Не подключились к Discord. kind — причина, по ней мастер подключения даёт совет:
    no_discord | starting | admin | bad_id | rejected."""
    def __init__(self, kind, text):
        super().__init__(text)
        self.kind = kind


class DiscordIPC:
    def __init__(self, client_id, pid=None):
        self.client_id = client_id
        self.pid = pid or os.getpid()      # у второй карточки — другой (живой) процесс
        self.pipe = None
        self.user = ""                     # под каким аккаунтом открыт Discord (после connect)

    def connect(self):
        denied = False
        for i in range(10):
            try:
                self.pipe = open(rf"\\.\pipe\discord-ipc-{i}", "r+b", buffering=0)
                break
            except PermissionError:
                denied = True
            except OSError:
                continue
        else:
            if denied:
                raise DiscordError("admin", "Discord запущен от имени администратора, а Music → Discord — "
                                            "нет. Закрой Discord (значок в трее → выход) и открой обычным "
                                            "способом")
            if discord_running():
                raise DiscordError("starting", "Discord ещё загружается. Если он давно открыт — закрой его "
                                               "совсем (значок в трее → выход) и открой заново")
            raise DiscordError("no_discord", "Discord не запущен. Нужна программа Discord на этом "
                                             "компьютере — версия в браузере не подходит")
        self._send(0, {"v": 1, "client_id": self.client_id})
        op, data = self._recv()
        if data.get("evt") == "ERROR" or op == 2:
            self.close()
            inner = data.get("data") if isinstance(data.get("data"), dict) else {}
            msg = inner.get("message") or data.get("message") or ""
            code = inner.get("code") or data.get("code")
            if code == 4000 or "client id" in msg.lower():
                raise DiscordError("bad_id", "Discord не знает такой Application ID. Скопируй его заново "
                                             "кнопкой Copy на странице приложения (не Public Key и не "
                                             "свой ID пользователя)")
            raise DiscordError("rejected", "Discord отклонил подключение" + (f": {msg}" if msg else ""))
        user = (data.get("data") or {}).get("user") or {}
        self.user = user.get("global_name") or user.get("username") or ""

    def _send(self, op, obj):
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.pipe.write(struct.pack("<II", op, len(payload)) + payload)

    def _wait_data(self, timeout):
        """Ждать ответа Discord не дольше timeout секунд. Без этого, если Discord
        «задумался» (лимит обновлений), программа висела на чтении — и текст вставал."""
        if os.name != "nt":
            return
        import msvcrt
        h = msvcrt.get_osfhandle(self.pipe.fileno())
        avail = ctypes.wintypes.DWORD()
        end = time.monotonic() + timeout
        while True:
            if not ctypes.windll.kernel32.PeekNamedPipe(h, None, 0, None, ctypes.byref(avail), None):
                raise ConnectionError("Связь с Discord потеряна")
            if avail.value:
                return
            if time.monotonic() > end:
                raise TimeoutError("Discord не отвечает — переподключаюсь")
            time.sleep(0.02)

    def _read(self, n):
        buf = b""
        while len(buf) < n:
            self._wait_data(6)
            chunk = self.pipe.read(n - len(buf))
            if not chunk:
                raise ConnectionError("Связь с Discord потеряна")
            buf += chunk
        return buf

    def _recv(self):
        op, length = struct.unpack("<II", self._read(8))
        return op, json.loads(self._read(length).decode("utf-8"))

    def set_activity(self, activity):
        # Ссылку на картинку Discord каждый раз переводит в свой адрес «mp:external/…».
        # При частых обновлениях (текст песни) он не успевает / упирается в лимит —
        # и вместо обложки «?». Поэтому запоминаем готовый адрес и шлём уже его.
        sent = {}
        if activity and activity.get("assets"):
            activity = dict(activity, assets=dict(activity["assets"]))
            for k in ("large_image", "small_image"):
                v = activity["assets"].get(k)
                if isinstance(v, str) and v.startswith("http"):
                    sent[k] = v
        self._send(1, {"cmd": "SET_ACTIVITY", "nonce": str(uuid.uuid4()),
                       "args": {"pid": self.pid, "activity": activity}})
        while True:                                  # пропустить посторонние события
            op, data = self._recv()
            if data.get("cmd") == "SET_ACTIVITY" or data.get("evt") == "ERROR" or op != 1:
                break
        if data.get("evt") == "ERROR":
            raise RuntimeError(data.get("data", {}).get("message", "ошибка"))
        sent_btns = len((activity or {}).get("buttons") or [])
        echoed = (data.get("data") or {}).get("buttons")
        # Discord возвращает подписи принятых кнопок; свои кнопки он тебе не показывает
        self.buttons_state = ("" if not sent_btns else
                              "ok" if echoed else "unknown" if echoed is None else "rejected")
        got = ((data.get("data") or {}).get("assets") or {})
        for k, url in sent.items():
            if (self.client_id, url) in MP_CACHE:
                continue
            v = got.get(k)
            if isinstance(v, str) and v.startswith("mp:"):
                MP_CACHE[(self.client_id, url)] = v
                BAD_IMAGES.pop(url, None)
            elif got and v != url:                   # Discord ответил, но картинку выкинул
                BAD_IMAGES[url] = time.time()

    def close(self):
        try:
            if self.pipe:
                self.pipe.close()
        except Exception:
            pass
        self.pipe = None


def fit(s, lo=2, hi=128):
    s = (s or "").strip()
    if len(s) < lo:
        s = (s + "  ")[:lo] if s else "—" * lo
    return s[:hi]


# ───────────────────────── текст песни (LRCLIB) ─────────────────────────
def parse_lrc(text, shift=0.0):
    """«[01:23.45] строка» → [(83.45, "строка"), …]. Как в MP3 Плеере: [offset:] (и shift
    секунд сверху) сдвигает строки раньше, пословные метки <00:12.34> из текста убираются."""
    out = []
    m = re.search(r"\[offset:\s*([+-]?\d+)\s*\]", text or "", re.I)
    shift += int(m.group(1)) / 1000.0 if m else 0.0
    for line in (text or "").splitlines():
        tags = re.findall(r"\[(\d+):(\d+(?:[.:]\d+)?)\]", line)
        words = re.sub(r"<\d+:\d+(?:[.:]\d+)?>", "", re.sub(r"\[[^\]]*\]", "", line)).strip()
        for mm, sec in tags:
            out.append((max(0.0, int(mm) * 60 + float(sec.replace(":", ".")) - shift), words))
    out.sort(key=lambda x: x[0])
    return out


LYRIC_LEAD = 0.5        # строку шлём чуть раньше: Discord доносит её до друзей ~полсекунды
LYRIC_GAP = 4.2         # чаще Discord статус не меняет: при пачке обновлений он «застывает»
LYRIC_WIDTH = 120       # больше строка статуса не вместит (128 знаков с «♪ »). Урезать до видимой
                        # ширины карточки нельзя: не влезшая строка ждала бы ещё 4 с и отставала
LYRIC_SEP = " / "


def next_line_at(lines, pos):
    """Секунда, когда начнётся следующая строка (или None)."""
    for t, _ in lines:
        if t > pos:
            return t
    return None


def current_line(lines, pos):
    """Строка, которая звучит на секунде pos. None — до первой строки."""
    cur = None
    for t, words in lines:
        if t <= pos:
            cur = words
        else:
            break
    return cur


def lyric_page(lines, pos, gap=LYRIC_GAP, width=LYRIC_WIDTH, measure=len):
    """Что показать в статусе на секунде pos, если сменить его снова можно только через gap секунд.
    Строки, которые прозвучат до этого, идут вместе: «You've got to / burn my dread» — так быстрый
    текст не отстаёт от песни и строки не проскакивают. → (текст, last): текст None — до первой
    строки, "" — проигрыш; last — секунда последней строки, которую он покрывает (следующую
    за ней надо показать вовремя)."""
    i = -1
    for k, (t, _) in enumerate(lines):
        if t > pos:
            break
        i = k
    last = lines[i][0] if i >= 0 else float("-inf")
    page = [lines[i][1]] if i >= 0 and lines[i][1] else []
    size = sum(measure(w) for w in page)
    for k in range(i + 1, len(lines)):
        t, words = lines[k]
        if t >= pos + gap:
            break                                    # эту успеем показать отдельно
        if not words:                                # пустая строка — проигрыш
            after = next((t2 for t2, w2 in lines[k + 1:] if w2), None)
            if after is None or after - t >= gap:
                break                                # долгий: на нём страница кончается, дальше «♪ ♪ ♪»
            last = t                                 # короткий — не тратим на него смену статуса
            continue
        add = measure(words) + (len(LYRIC_SEP) if page else 0)
        if page and size + add > width:
            break                                    # не влезет в статус — пойдёт следующей
        page.append(words)
        size += add
        last = t
    text = LYRIC_SEP.join(page) if page else ("" if i >= 0 else None)
    return text, last


class Mp3pLyrics:
    """Текст песни из MP3 Плеера во времени. Плеер называет только текущую и следующую строку,
    а чтобы показать сразу несколько быстрых строк, нужно видеть дальше. Поэтому берём его .lrc
    целиком — ищем, как ищет сам плеер, с его сдвигом и скоростью текста для трека — и сверяем
    с тем, что говорит плеер. Не нашли или не совпал — запоминаем строки, которые плеер уже назвал."""
    SETTINGS = os.path.join(os.path.dirname(MP3P_PATH), "settings.json")

    def __init__(self):
        self.path = None
        self.learned = {}           # секунда → строка, как называл плеер
        self.file = None            # [(сек, строка)] из .lrc плеера
        self.file_ok = None         # None — ещё не сверяли; True / False
        self.retry_at = 0.0         # когда поискать .lrc снова, если не нашёлся или не совпал
        self.dirs = (None, 0.0, {})  # папки с текстами → (когда смотрели, имя → путь)

    @staticmethod
    def _key(p):
        return os.path.normcase(os.path.normpath(p)) if p else ""

    @staticmethod
    def _name(stem):
        """Имя для сравнения, как в плеере: регистр, ё/е, знаки и номер трека не важны."""
        stem = re.sub(r"^\s*\d{1,3}\s*[.\-_)]?\s*", "", stem or "") or stem
        return re.sub(r"[\W_]+", "", stem.lower().replace("ё", "е"))

    def find_lrc(self, path, cfg):
        """Как ищет сам плеер: своя привязка «трек → .lrc», то же имя рядом с треком или
        в подпапке Lyrics, потом «папки с текстами»."""
        key = self._key(path)
        for t, p in (cfg.get("lrc_links") or {}).items():
            if self._key(t) == key and p and os.path.isfile(p):
                return p
        folder = os.path.dirname(path)
        stem = os.path.splitext(os.path.basename(path))[0]
        for d in (folder, os.path.join(folder, "Lyrics"), os.path.join(folder, "lyrics")):
            try:
                for name in os.listdir(d):
                    n, ext = os.path.splitext(name)
                    if ext.lower() == ".lrc" and n.lower() == stem.lower():
                        return os.path.join(d, name)
            except OSError:
                continue
        dirs = tuple(d for d in (cfg.get("lyrics_dirs") or []) if isinstance(d, str) and os.path.isdir(d))
        if not dirs:
            return None
        if dirs != self.dirs[0] or time.monotonic() - self.dirs[1] > 300:
            names = {}
            for d in dirs:
                for root, _sub, files in os.walk(d):
                    for f in files:
                        n, ext = os.path.splitext(f)
                        if ext.lower() == ".lrc":
                            names.setdefault(self._name(n), os.path.join(root, f))
            self.dirs = (dirs, time.monotonic(), names)
        return self.dirs[2].get(self._name(stem))

    def load(self, path):
        """Раскладка .lrc для трека, как её видит плеер (его [offset:], свой сдвиг и скорость)."""
        try:
            with open(self.SETTINGS, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            cfg = cfg if isinstance(cfg, dict) else {}
        except Exception:
            cfg = {}
        p = self.find_lrc(path, cfg)
        if not p:
            return None
        with open(p, "rb") as f:
            raw = f.read(1 << 20)
        for enc in ("utf-8-sig", "cp1251", "latin-1"):       # русские .lrc часто в Windows-1251
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        key = self._key(path)

        def own(name, default):
            for t, v in (cfg.get(name) or {}).items():
                if self._key(t) == key:
                    try:
                        return float(v)
                    except (TypeError, ValueError):
                        break
            return default
        lines = parse_lrc(text, own("lrc_offset", 0) / 1000.0)
        k = own("lrc_speed", 1.0) or 1.0
        if lines and abs(k - 1.0) > 0.001:                   # «скорость текста» в плеере
            t0 = lines[0][0]
            lines = [(t0 + (t - t0) / k, w) for t, w in lines]
        return lines or None

    @staticmethod
    def _norm(s):
        return re.sub(r"\W+", "", re.sub(r"\[[^\]]*\]", "", s or "")).casefold()

    def lines(self, track):
        path = track.get("path") or ""
        if path != self.path:
            self.path, self.learned, self.file, self.file_ok = path, {}, None, None
            self.retry_at = 0.0
        if self.file_ok is not True and time.monotonic() >= self.retry_at:
            self.retry_at = time.monotonic() + 10            # скачал текст, подвинул его — подхватим
            try:
                self.file = self.load(path) if path else None
            except Exception:
                self.file = None
            self.file_ok = None
        pos = float(track.get("lyric_pos", track.get("ptime", 0)))    # где плеер назвал строку
        nxt, at = track.get("lyric_next"), track.get("lyric_next_at")
        if nxt is not None and at is not None:
            at = round(float(at), 2)
            for k in [k for k in self.learned if pos + 0.05 < k < at - 0.005]:
                del self.learned[k]                          # между ними других строк нет (сдвинули текст)
            self.learned[at] = nxt
            if self.file and self.file_ok is not False:
                n = self._norm(nxt)
                self.file_ok = any(abs(t - at) < 0.06 and self._norm(w) == n for t, w in self.file)
        cur = track.get("lyric")
        if cur is not None:
            if current_line(sorted(self.learned.items()), pos + 0.05) != cur:
                self.learned[round(pos, 2)] = cur            # с какой секунды она, не знаем — с этой
        if self.file_ok:
            return self.file
        return sorted(self.learned.items())


class Lyrics:
    """Ищет синхронный текст на lrclib.net в фоне и держит его в памяти."""
    def __init__(self):
        self.cache = {}
        self.lock = threading.Lock()

    def get(self, track):
        if not track.get("title"):
            return None
        key = (track.get("artist", "").casefold(), track["title"].casefold())
        with self.lock:
            if key in self.cache:
                v = self.cache[key]
                return v if isinstance(v, list) else None
            self.cache[key] = "loading"
        threading.Thread(target=self._fetch, args=(key, track.get("artist", ""), track["title"],
                                                   track.get("length") or 0), daemon=True).start()
        return None

    def _fetch(self, key, artist, title, length):
        lines = None
        try:
            params = {"track_name": title, "artist_name": artist} if artist else {"q": title}
            req = urllib.request.Request("https://lrclib.net/api/search?" + urllib.parse.urlencode(params))
            req.add_header("User-Agent", "MusicDiscord/1.0 (github.com)")
            with urllib.request.urlopen(req, timeout=8) as r:
                res = json.loads(r.read().decode("utf-8"))
            synced = [x for x in res if x.get("syncedLyrics") and not x.get("instrumental")]
            if length:
                synced = [x for x in synced if abs((x.get("duration") or 0) - length) <= 8]
                synced.sort(key=lambda x: abs((x.get("duration") or 0) - length))
            if synced:
                lines = parse_lrc(synced[0]["syncedLyrics"]) or None
        except Exception:
            lines = None
        with self.lock:
            self.cache[key] = lines


# ───────────────────────── шаблоны статуса ─────────────────────────
TEMPLATE_KEYS = ("title", "artist", "album", "app", "lyrics", "fav", "ab", "skin", "plays", "anime")


def plays_text(n):
    """Который раз слушаешь трек — для {plays}: 1 → «впервые», 27 → «в 27-й раз»."""
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        return ""
    if n < 1:
        return ""
    return "впервые" if n == 1 else f"в {n}-й раз"
SEP = r"[—–\-·|/,:]"


class _Blank(dict):
    def __missing__(self, key):
        return ""


def render_tpl(tpl, track):
    """{title} {artist} {album} {app}; пустые части и лишние разделители убираются."""
    vals = _Blank({k: (track.get(k) or "").strip() for k in TEMPLATE_KEYS})
    try:
        out = (tpl or "").format_map(vals)
    except (ValueError, IndexError, KeyError):
        return ""
    out = re.sub(r"\(\s*\)|\[\s*\]|«\s*»|\"\s*\"", "", out)                 # пустые скобки
    out = re.sub(rf"\s*({SEP})(\s*{SEP})+\s*", r" \1 ", out)                    # «— ·» → «—»
    out = re.sub(r"\s{2,}", " ", out)
    return re.sub(rf"^(\s|{SEP})+|(\s|{SEP})+$", "", out)


LIST_SHOWS = {"name": 0, "state": 1, "details": 2}

# Значок приложения в углу обложки: имя картинки в Art Assets
APP_ICON_KEYS = {
    "Spotify": "spotify", "Яндекс Музыка": "yandexmusic", "AIMP": "aimp", "foobar2000": "foobar",
    "VLC": "vlc", "Telegram": "telegram", "iTunes": "itunes", "Deezer": "deezer", "VK": "vk",
    "SoundCloud": "soundcloud", "Медиаплеер": "mediaplayer", MP3P_APP: "mp3player",
}
BROWSERS = {"Chrome", "Edge", "Firefox", "Opera", "Яндекс Браузер"}

# Служебная подпись браузера, когда сайт не сообщил название (Edge: «A site is playing media»).
# Это не ролик: без фильтра по ней искался «одноимённый» ролик на YouTube.
BROWSER_PLACEHOLDER = re.compile(
    r"^\s*(a\s+)?(web\s*)?site\s+is\s+playing\s+(media|audio|video|sound)\W*$"
    r"|^\s*(веб[- ]?)?сайт\s+воспроизводит\s+(мультимедиа|медиа\w*|аудио|видео|звук)\w*\W*$",
    re.I)


def is_browser_placeholder(title):
    return bool(BROWSER_PLACEHOLDER.match(title or ""))


# Значки по ссылке — работают сразу, ничего не надо загружать в Discord.
APP_DOMAINS = {
    "Spotify": "open.spotify.com", "Яндекс Музыка": "music.yandex.ru", "AIMP": "aimp.ru",
    "foobar2000": "foobar2000.org", "VLC": "videolan.org", "Telegram": "telegram.org",
    "iTunes": "music.apple.com", "Deezer": "deezer.com", "VK": "vk.com",
    "SoundCloud": "soundcloud.com", "Медиаплеер": "microsoft.com",
}
MP3P_ICON = "https://raw.githubusercontent.com/SevereClaw/MP3-Player/main/assets/icon.png"
SITE_ALIASES = {"youtube": "youtube.com", "ютуб": "youtube.com", "twitch": "twitch.tv",
                "vk": "vk.com", "rutube": "rutube.ru", "yandex": "music.yandex.ru",
                "soundcloud": "soundcloud.com", "spotify": "open.spotify.com"}


def favicon_url(domain):
    """Значок сайта (128×128) с серверов Google — прямая ссылка на PNG."""
    return ("https://t1.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL"
            f"&url=https://{domain}&size=128")


def app_icon_key(track, cfg, link=None):
    """Картинка для значка в углу: ссылка (по приложению или сайту ролика) или имя из Art Assets."""
    app = track.get("app") or "VLC"
    if app == MP3P_APP:
        return MP3P_ICON
    if app in BROWSERS:
        host = (urllib.parse.urlsplit(link or "").hostname or "").lower()
        if host:
            return favicon_url(host.removeprefix("www.").removeprefix("m."))
        v = (cfg.get("browser_icon") or "youtube").strip().lower()
        if v.startswith("http"):
            return v
        return favicon_url(SITE_ALIASES.get(v, v if "." in v else "youtube.com"))
    if app in APP_DOMAINS:
        return favicon_url(APP_DOMAINS[app])
    return None


# ───────────────────────── японский текст латиницей (ромадзи) ─────────────────────────
# Чтение слов даёт сама Windows (Windows.Globalization.JapanesePhoneticAnalyzer — без интернета
# и без словарей в программе), латиница — по Хэпбёрну, как пишут ромадзи песен: «kimi wo».
_JA = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f々〆ヵヶ]")
_KANA = {
    **dict(zip("あいうえお", "a i u e o".split())),
    **dict(zip("かきくけこ", "ka ki ku ke ko".split())), **dict(zip("がぎぐげご", "ga gi gu ge go".split())),
    **dict(zip("さしすせそ", "sa shi su se so".split())), **dict(zip("ざじずぜぞ", "za ji zu ze zo".split())),
    **dict(zip("たちつてと", "ta chi tsu te to".split())), **dict(zip("だぢづでど", "da ji zu de do".split())),
    **dict(zip("なにぬねの", "na ni nu ne no".split())),
    **dict(zip("はひふへほ", "ha hi fu he ho".split())), **dict(zip("ばびぶべぼ", "ba bi bu be bo".split())),
    **dict(zip("ぱぴぷぺぽ", "pa pi pu pe po".split())),
    **dict(zip("まみむめも", "ma mi mu me mo".split())), **dict(zip("やゆよ", "ya yu yo".split())),
    **dict(zip("らりるれろ", "ra ri ru re ro".split())), **dict(zip("わゐゑを", "wa i e wo".split())),
    "ん": "n", "ゔ": "vu", "ゕ": "ka", "ゖ": "ke",
}
_SMALL_Y = {"ゃ": "a", "ゅ": "u", "ょ": "o"}
_SMALL_V = {"ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o", "ゎ": "a"}
_PUNCT = {"、": ",", "。": ".", "・": " ", "「": "", "」": "", "『": "", "』": "", "〜": "~", "～": "~",
          "…": "...", "‥": "..", "　": " "}
_PARTICLES = {"は", "が", "を", "に", "へ", "で", "と", "も", "の", "や", "か", "ね", "よ", "な", "わ", "さ", "ぞ",
              "ぜ", "から", "まで", "より", "って", "けど", "だけ", "しか", "ばかり", "など", "には", "では", "とは",
              "にも", "でも", "へと", "かな", "よね", "のに", "ので", "けれど"}
_SAY_AS = {"は": "wa", "へ": "e", "を": "wo"}     # частицы читаются не так, как пишутся
_COPULA = {"だ", "です", "でした", "だった", "じゃ", "でしょう", "だろう"}


def has_japanese(text):
    return bool(_JA.search(text or ""))


def kana_romaji(text):
    """«きょう» → «kyou», «カンガエテル» → «kangaeteru», «うっせぇ» → «ussee»."""
    out, double = [], False
    for ch in unicodedata.normalize("NFKC", text or ""):
        if "ァ" <= ch <= "ヶ":                        # катакана → хирагана
            ch = chr(ord(ch) - 0x60)
        prev = out[-1] if out else ""
        if ch == "っ":
            double = True
            continue
        if ch == "ー":                                # долгий звук: повторить гласную
            v = next((c for c in reversed(prev) if c in "aiueo"), "")
            if out:
                out[-1] += v
            continue
        if ch in _SMALL_Y and prev.endswith("i") and len(prev) > 1:
            base = prev[:-1]                         # ki+ゃ → kya, shi+ゃ → sha, chi → cha, ji → ja
            out[-1] = base + ("" if base.endswith(("sh", "ch", "j")) else "y") + _SMALL_Y[ch]
            continue
        if ch in _SMALL_V and out:
            v = _SMALL_V[ch]
            if prev in ("fu", "vu"):
                out[-1] = prev[0] + v                # ふぁ → fa
            elif prev in ("te", "de") and v in "iu":
                out[-1] = prev[0] + v                # てぃ → ti
            elif prev in ("to", "do") and v == "u":
                out[-1] = prev[0] + "u"              # とぅ → tu
            elif prev in ("shi", "chi", "ji") and v == "e":
                out[-1] = prev[:-1] + "e"            # しぇ → she
            elif prev == "u" and v in "ieo":
                out[-1] = "w" + v                    # うぃ → wi
            else:
                out[-1] += v                         # うっせぇ → ussee
            continue
        r = _KANA.get(ch) or ("y" + _SMALL_Y[ch] if ch in _SMALL_Y else _SMALL_V.get(ch) or _PUNCT.get(ch, ch))
        if double:
            if r[:1].isalpha() and r[0] not in "aiueon":
                r = ("t" if r.startswith("ch") else r[0]) + r
            double = False
        out.append(r)
    return "".join(out)


def romaji_words(words):
    """[(как написано, чтение, начало фразы)] от анализатора → «watashi wa kyou mo kimi no koto wo»."""
    parts, prev, carry = [], "", False
    for disp, yomi, start in words:
        d = unicodedata.normalize("NFKC", disp or "")
        if not d.strip():
            parts.append(" ")
            prev, carry = "", False
            continue
        if not has_japanese(d):                      # латиница, цифры, знаки — как есть
            glue = not d[0].isalnum() and d[0] not in "(\"'"
            parts.append(("" if glue else " ") + "".join(_PUNCT.get(c, c) for c in d))
            prev, carry = "", False
            continue
        kana = yomi if yomi and not has_kanji(yomi) else d
        if not start and d in _SAY_AS:
            r, space = _SAY_AS[d], True
        else:
            r = kana_romaji(kana)
            after_noun = bool(prev) and (has_kanji(prev[-1]) or "ァ" <= prev[-1] <= "ヶ")
            if d == "って" and prev and has_kanji(prev[-1]):
                space = False                        # 言って — «itte», а не цитата «tte»
            elif d in _COPULA and after_noun:
                space = True                         # 未来だ — «mirai da»
            else:
                space = start or d in _PARTICLES
        if carry and r[:1].isalpha() and r[0] not in "aiueon":
            r = ("t" if r.startswith("ch") else r[0]) + r     # っ на стыке слов — удвоить согласную
            space = False
        if r[:1].isalnum():
            r = (" " if space and parts else "") + r
        parts.append(r)                              # 、。 — к предыдущему слову
        prev, carry = d, kana.endswith(("っ", "ッ"))
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def has_kanji(text):
    return bool(re.search(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff々]", text or ""))


class _JaAnalyzer:
    """Анализатор Windows — однопоточный объект COM (STA): из потоков программы (MTA) Windows его
    не даёт («Activating a single-threaded class from MTA»). Поэтому у него свой поток в STA."""
    def __init__(self):
        self.q = queue.Queue()
        self.thread = None
        self.lock = threading.Lock()

    def words(self, text, timeout=5):
        with self.lock:
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True, name="ja-analyzer")
                self.thread.start()
        box, done = {}, threading.Event()
        self.q.put((text, box, done))
        if not done.wait(timeout):
            raise TimeoutError("анализатор Windows не ответил")
        if "error" in box:
            raise box["error"]
        return box["words"]

    @staticmethod
    def _sta():
        try:
            from winrt.runtime import init_apartment, ApartmentType
            init_apartment(ApartmentType.SINGLE_THREADED)
        except ImportError:                              # старый winrt — напрямую через Windows
            ctypes.windll.combase.RoInitialize(0)        # RO_INIT_SINGLETHREADED

    def _run(self):
        start_error = None
        try:
            self._sta()
            from winrt.windows.globalization import JapanesePhoneticAnalyzer
        except Exception as e:
            start_error = e
        while True:
            text, box, done = self.q.get()
            try:
                if start_error:
                    raise start_error
                box["words"] = [(w.display_text, w.yomi_text, w.is_phrase_start)
                                for w in JapanesePhoneticAnalyzer.get_words(text)]
            except Exception as e:
                box["error"] = e
            done.set()


_JA_ANALYZER = _JaAnalyzer()


def _ja_words(text):
    """Слова и их чтение — анализатором Windows (не больше 100 знаков за раз)."""
    words = []
    for chunk in re.findall(r".{1,100}(?:\s|$)|.{1,100}", text, re.S):
        words += _JA_ANALYZER.words(chunk)
    return words


ROMAJI_STATUS = {"error": ""}


@functools.lru_cache(maxsize=512)
def romaji(text):
    """Строчка японской песни латиницей; не японская или Windows не смогла — как есть."""
    if not has_japanese(text):
        return text
    try:
        out = romaji_words(_ja_words(text))
        ROMAJI_STATUS["error"] = ""
    except Exception as e:
        ROMAJI_STATUS["error"] = f"{type(e).__name__}: {e}"[:80]
        return text
    return out or text


def build_activity(track, cfg, lyric=None):
    if lyric and cfg.get("romaji", True):
        lyric = romaji(lyric)                           # японская песня — латиницей, чтобы друзья прочли
    song = ANIME_SONGS.get(track) if cfg.get("anime_songs", True) and not is_video(track) else None
    track = dict(track, lyrics=lyric or "", anime=(song or {}).get("text", ""))
    details = render_tpl(cfg.get("fmt_details", "{title}"), track) or track["title"]
    # ролик без канала (аниме, кино): во второй строке — серия или сайт, а не «Firefox».
    # Сам трек не трогаем: по паре «название + канал» ищутся ссылка и постер.
    shown = dict(track, artist=video_channel(track, VIDEO_LINKS.get(track))) if (
        is_video(track) and not track.get("artist")) else track
    state = render_tpl(cfg.get("fmt_state", "{artist}"), shown) or shown["artist"] or track.get("app") or "VLC"
    if song and cfg.get("fmt_state", "{artist}") == "{artist}":
        state += " · " + song["text"]                   # «Eve · OP 1 · Магическая битва»
    if lyric is not None and cfg.get("lyrics", "off") != "off":
        line = "♪ " + lyric if lyric else "♪ ♪ ♪"
        if cfg["lyrics"] == "details":
            details = line
            # первая строка занята текстом песни — название песни переезжает во вторую,
            # иначе его не видно нигде (а без исполнителя там было бы просто «MP3 Плеер»)
            if "{title}" not in cfg.get("fmt_state", "{artist}") and track["title"]:
                rest = "" if state in (track.get("app"), "VLC") else state
                state = track["title"] + (" — " + rest if rest else "")
        else:
            state = line
    large_text = render_tpl(cfg.get("fmt_large", "{album}"), track) or track["title"] or track.get("app") or "VLC"
    if song and cfg.get("fmt_large", "{album}") == "{album}":
        large_text = song["text"]
    act = {
        "type": 2,                    # «Слушает»
        "status_display_type": LIST_SHOWS.get(cfg.get("list_shows", "state"), 1),
        "details": fit(details),
        "state": fit(state),
        "assets": {"large_text": fit(large_text)},
        "instance": False,
    }
    # Сначала iTunes: эти ссылки Discord показывает надёжно. Картинки с временного
    # хостинга у части людей Discord не открывает («?»), поэтому обложка из файла —
    # когда в iTunes такого трека нет (или выбрано «сначала из файла»).
    file_first = cfg.get("cover_order", "itunes") == "file"
    want_web = ((cfg.get("covers") or track.get("cover_file")) and (track["artist"] or track["title"])
                and not track.get("pirate"))           # фильм — не песня: в iTunes-музыке не ищем

    def web():
        c = (find_cover(track["artist"], track["title"], track.get("album") or "", track.get("length") or 0)
             if want_web else None)
        return c if c and image_ok(c) else None

    def from_file():
        if not (cfg.get("file_covers", True) and track.get("cover_file")):
            return None
        c = FILE_COVERS.url_for(track["cover_file"], track.get("cover_hash"))
        return c if c and image_ok(c) else None

    vinfo = VIDEO_LINKS.get(track) if is_video(track) else None
    add_video_link(act, vinfo)
    ytm = YT_MUSIC.get(track) if (cfg.get("ytmusic", True) and not is_video(track)) else None
    if ytm:                                        # название — ссылка на трек в YouTube Music
        add_video_link(act, ytm)
    mine, scope = custom_cover(cfg, track)
    if not mine and vinfo and vinfo.get("thumb"):  # ролик в браузере — превью с YouTube
        mine, scope = vinfo["thumb"], "превью YouTube"
    if not mine:
        poster = TITLE_POSTERS.get(track)          # фильм/серия/аниме — постер тайтла главнее картинки сайта
        if poster:
            mine, scope = poster, "постер"
    if mine:                                       # своя картинка — всегда главнее
        act["assets"]["large_image"] = mine
        COVER_SRC["last"] = scope if scope in ("превью YouTube", "постер") else f"своя ({scope})"
    def from_ytm():
        return ytm["thumb"] if ytm and ytm.get("thumb") and image_ok(ytm["thumb"]) else None

    for get in (() if mine else (from_file, web, from_ytm) if file_first else (web, from_ytm, from_file)):
        cover = get()
        if cover:
            act["assets"]["large_image"] = cover
            COVER_SRC["last"] = ("из файла" if get is from_file else
                                 "YouTube Music" if get is from_ytm else "iTunes")
            break
    else:
        if not mine:
            COVER_SRC["last"] = ""
    fallback = (cfg.get("fallback_image") or "").strip()
    if fallback and "large_image" not in act["assets"]:
        act["assets"]["large_image"] = fallback

    badge = cfg.get("badge", "none")
    small = None
    if badge == "logo":
        small = fallback
    elif badge == "app":
        link = (vinfo or {}).get("url") if is_video(track) else None
        small = app_icon_key(track, cfg, link) or fallback
    if small and act["assets"].get("large_image") and small != act["assets"]["large_image"]:
        act["assets"]["small_image"] = small
        act["assets"]["small_text"] = fit((site_name((vinfo or {}).get("url")) if is_video(track) and vinfo
                                          else track.get("app")) or "VLC")

    if not track["playing"]:
        act["state"] = fit("⏸ На паузе · " + state)
    elif track["length"] > 0:
        start = int(time.time()) - track["time"]
        act["timestamps"] = {"start": start * 1000, "end": (start + track["length"]) * 1000}
    elif track.get("elapsed_only"):
        act["timestamps"] = {"start": (int(time.time()) - track["time"]) * 1000}

    query = urllib.parse.quote(f"{track['artist']} {track['title']}".strip())
    btns = []
    for bid in cfg.get("buttons", []):
        if bid in BUTTONS and bid != "none" and len(btns) < 2:
            _, label, url = BUTTONS[bid]
            btns.append({"label": label[:32], "url": url.format(q=query)[:512]})
    if btns and song:                          # песня из аниме — последняя кнопка ведёт на аниме
        btns[-1:] = [{"label": f"📺 Аниме на {song['site']}", "url": song["url"][:512]}]
    if btns and is_video(track) and ANIME_EPISODES.link((vinfo or {}).get("url")):
        btns = watch_buttons(vinfo)            # аниме — не песня: не «Найти в Яндекс Музыке»
    if btns:
        act["buttons"] = btns
    if is_video(track):
        as_watching(act, vinfo, track)
    if not act["assets"]:
        del act["assets"]
    return act


MULTI_MODES = {
    "auto": "То, что играет (как раньше)",
    "music": "Музыку — видео, только если музыки нет",
    "video": "Видео (YouTube, браузер) — музыку, только если видео нет",
    "both": "Обе карточки: «Слушает» и «Смотрит»",
}


def is_video(track):
    """Браузер (YouTube и т.п.) — считаем видео; плееры и VLC — музыкой."""
    return track.get("app") in BROWSERS


# ───────────────────────── ссылка на видео и превью YouTube ─────────────────────────
# Браузер сообщает Windows только название и канал. Ссылку берём из открытых вкладок
# Firefox (файл сессии), а если не вышло — ищем на YouTube по названию. Превью —
# прямо с серверов YouTube (i.ytimg.com): ничего никуда загружать не нужно.
_YT_ID = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/live/|/embed/)([\w-]{11})")


def _norm_t(s):
    s = re.sub(r"^\(\d+\)\s*", "", (s or "")).casefold()
    s = re.sub(r"\s*[-–—]\s*youtube( music)?\s*$", "", s)
    return re.sub(r"[^\w]+", " ", s).strip()


def mozlz4_decode(data):
    """Файлы сессии Firefox (*.jsonlz4): «mozLz40\\0» + размер + блок LZ4."""
    if data[:8] != b"mozLz40\0":
        raise ValueError("не mozlz4")
    size = struct.unpack("<I", data[8:12])[0]
    src = data[12:]
    try:
        import lz4.block
        return lz4.block.decompress(src, uncompressed_size=size)
    except ImportError:
        pass
    out = bytearray()
    i, n = 0, len(src)
    while i < n:
        tok = src[i]
        i += 1
        lit = tok >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        out += src[i:i + lit]
        i += lit
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8)
        i += 2
        ml = tok & 15
        if ml == 15:
            while True:
                b = src[i]
                i += 1
                ml += b
                if b != 255:
                    break
        ml += 4
        start = len(out) - off
        if off >= ml:
            out += out[start:start + ml]
        else:
            for k in range(ml):
                out.append(out[start + k])
    return bytes(out)


_FF_CACHE = {"path": None, "mtime": 0, "tabs": []}


def firefox_tabs():
    """[(заголовок, адрес)] открытых вкладок Firefox (все профили; самый свежий файл)."""
    base = os.path.join(os.environ.get("APPDATA", ""), "Mozilla", "Firefox", "Profiles")
    best = None
    try:
        for prof in os.listdir(base):
            for name in ("recovery.jsonlz4", "previous.jsonlz4"):
                p = os.path.join(base, prof, "sessionstore-backups", name)
                if os.path.isfile(p):
                    m = os.path.getmtime(p)
                    if not best or m > best[1]:
                        best = (p, m)
                    break
    except OSError:
        return []
    if not best:
        return []
    if _FF_CACHE["path"] == best[0] and _FF_CACHE["mtime"] == best[1]:
        return _FF_CACHE["tabs"]
    with open(best[0], "rb") as f:
        js = json.loads(mozlz4_decode(f.read()).decode("utf-8", "replace"))
    tabs = []
    for w in js.get("windows") or []:
        for t in w.get("tabs") or []:
            ent = t.get("entries") or []
            idx = int(t.get("index") or len(ent)) - 1
            if 0 <= idx < len(ent):
                tabs.append((ent[idx].get("title") or "", ent[idx].get("url") or ""))
    _FF_CACHE.update(path=best[0], mtime=best[1], tabs=tabs)
    return tabs


_WORD = re.compile(r"\w{2,}")
# служебные слова в заголовках вкладок — по ним вкладки не сравниваем
_TAB_STOP = {"смотреть", "онлайн", "online", "бесплатно", "серия", "серии", "сезон", "эпизод",
             "episode", "season", "все", "аниме", "anime", "озвучка", "русской", "hd", "720", "1080",
             "youtube", "rutube", "видео", "video", "watch", "full", "the", "and"}


def _tab_words(s):
    """Слова заголовка по первым 5 буквам: «Невероятное приключение» = «Невероятные приключения»."""
    return {w[:5] for w in _WORD.findall(_norm_t(s).replace("ё", "е")) if w not in _TAB_STOP}


def video_site(host):
    host = (host or "").lower()
    return any(dom in host for dom, _ in SITE_NAMES)


def is_youtube(url):
    host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    return host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com")


def match_tab(title, artist, tabs, hidden=(), skip_youtube=False):
    """Адрес вкладки, где, скорее всего, играет ролик. Сначала — заголовок целиком,
    потом — по совпадению слов, и наконец единственная вкладка с видеосайтом.
    skip_youtube — ролик без канала: YouTube канал сообщает всегда, значит, играет другой сайт,
    а вкладка YouTube с тем же названием (серия, которую смотрел там раньше) — не та."""
    tabs = [(t, u) for t, u in tabs if u.startswith("http") and not (skip_youtube and is_youtube(u))]
    wants = [w for w in (_norm_t(title), _norm_t(f"{artist} {title}"), _norm_t(f"{artist} - {title}")) if w]
    for t, u in tabs:
        nt = _norm_t(t)
        if nt and any(w in nt or nt == w for w in wants):
            return u
    words = _tab_words(f"{artist} {title}")
    if words:
        best, url = 0.0, None
        for t, u in tabs:
            sc = len(words & _tab_words(t)) / len(words)
            if sc > best:
                best, url = sc, u
        if best >= 0.6:
            return url
    hosts = [(urllib.parse.urlsplit(u).hostname or "") for _, u in tabs]
    if any(host_is_hidden(h, hidden) for h in hosts):
        return None                     # открыт скрытый сайт — не гадаем
    vids = [u for (t, u), h in zip(tabs, hosts) if video_site(h)]
    return vids[0] if len(vids) == 1 else None


def youtube_search(title, channel=""):
    """ID первого подходящего видео в поиске YouTube или None."""
    q = urllib.parse.quote(f"{title} {channel}".strip())
    req = urllib.request.Request(f"https://www.youtube.com/results?search_query={q}&hl=ru",
                                 headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36",
                                          "Accept-Language": "ru,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=8) as r:
        html = r.read().decode("utf-8", "replace")
    want = _norm_t(title)
    first = None
    for m in re.finditer(r'"videoRenderer":\{"videoId":"([\w-]{11})".{0,1500}?"title":\{"runs":\[\{"text":"(.*?)"\}',
                         html):
        vid = m.group(1)
        try:
            t = json.loads('"' + m.group(2) + '"')
        except Exception:
            t = m.group(2)
        first = first or vid
        nt = _norm_t(t)
        if want and (want in nt or nt in want):
            return vid
    return None          # не угадываем: «первый попавшийся» мог бы показать чужое видео


def youtube_length(vid):
    """Длительность ролика (с) со страницы YouTube или 0."""
    req = urllib.request.Request(f"https://www.youtube.com/watch?v={vid}&hl=ru",
                                 headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36",
                                          "Accept-Language": "ru,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=8) as r:
        html = r.read(2_000_000).decode("utf-8", "replace")
    m = re.search(r'"lengthSeconds":"(\d+)"', html)
    return int(m.group(1)) if m else 0


def best_thumb(vid):
    """Самое чёткое превью без чёрных полос, какое есть у ролика."""
    for name in ("maxresdefault.jpg", "hq720.jpg"):
        url = f"https://i.ytimg.com/vi/{vid}/{name}"
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": DISCORD_UA})
            with urllib.request.urlopen(req, timeout=5) as r:
                if r.status == 200:
                    return url
        except Exception:
            continue
    return f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"


class VideoLinks:
    """Ссылка и превью для ролика в браузере; ищет в фоне, отдаёт из кэша."""
    def __init__(self):
        self.cache = {}          # (заголовок, канал) -> {"url", "thumb", "src"} или {} (не нашли)
        self.busy = set()
        self.lock = threading.Lock()
        self.status = ""

    def get(self, track):
        key = (track.get("title") or "", track.get("artist") or "")
        if not key[0]:
            return None
        with self.lock:
            hit = self.cache.get(key)
            if hit is not None:
                if hit.get("url"):
                    return hit
                if time.time() - hit.get("_t", 0) < 15:       # не нашли — повторим (Firefox пишет вкладки раз в ~15 с)
                    return None
            if key in self.busy:
                return None
            self.busy.add(key)
        threading.Thread(target=self._find, args=(key, track.get("app") or "", bool(track.get("pirate"))),
                         daemon=True).start()
        return None

    def missing(self, track):
        """Искали — и сайт не нашли (не путать с «ещё ищем»)."""
        key = (track.get("title") or "", track.get("artist") or "")
        with self.lock:
            hit = self.cache.get(key)
        return hit is not None and not hit.get("url")

    def _find(self, key, app, pirate=False):
        title, channel = key
        info, err = {}, ""
        try:
            if app == "Firefox":
                tabs = firefox_tabs()
                url = match_tab(title, channel, tabs, _HIDDEN_NOW, skip_youtube=pirate or not channel)
                if url:
                    info = {"url": url, "src": "вкладка Firefox",
                            "page": next((t for t, u in tabs if u == url), "")}
        except Exception as e:
            err = f"Firefox: {type(e).__name__}"
        vid = None
        if info.get("url"):
            m = _YT_ID.search(info["url"])
            vid = m.group(1) if m else None
        # YouTube всегда сообщает канал. Нет канала — ролик с другого сайта (пиратского, аниме…):
        # «похожий» ролик на YouTube был бы враньём («Смотрит YouTube» с чужим превью).
        if not info and not pirate and channel and not (app == "Firefox" and info_tabs_hidden(_HIDDEN_NOW)):
            try:
                vid = youtube_search(title, channel)
                if vid:
                    info = {"url": f"https://www.youtube.com/watch?v={vid}", "src": "поиск YouTube"}
            except Exception as e:
                err = (err + "; " if err else "") + f"поиск YouTube: {type(e).__name__}"
        if vid:
            info["thumb"] = best_thumb(vid)
            try:
                info["length"] = youtube_length(vid)     # браузер (Firefox) длительность не сообщает
            except Exception:
                info["length"] = 0
        if info.get("url"):
            m = re.search(r"[?&#]t=(\d+)", info["url"])  # «&t=244s» — с какого места открыли
            info["start_at"] = int(m.group(1)) if m else 0
        self.status = err
        with self.lock:
            self.cache[key] = info if info else {"_t": time.time()}
            self.busy.discard(key)
            if len(self.cache) > 300:
                self.cache.clear()


def info_tabs_hidden(hidden):
    try:
        return any(host_is_hidden(urllib.parse.urlsplit(u).hostname, hidden) for _, u in firefox_tabs())
    except Exception:
        return False


VIDEO_LINKS = VideoLinks()


class WatchClock:
    """Сколько смотрим ролик — по своим часам (паузы не считаются). Нужен, когда браузер
    не сообщает позицию (Firefox): иначе Discord показывает свой счётчик и сбрасывает его."""
    def __init__(self):
        self.items = {}

    def pos(self, track, start_at=0):
        key = (track.get("title") or "", track.get("artist") or "", track.get("src") or "")
        now = time.monotonic()
        it = self.items.get(key)
        if it is None:
            it = self.items[key] = {"pos": float(start_at), "t": now}
            if len(self.items) > 50:
                self.items.pop(next(iter(self.items)))
        if track.get("playing"):
            it["pos"] += now - it["t"]
        it["t"] = now
        return it["pos"]


WATCH = WatchClock()


def fill_video_time(track):
    """Ролик в браузере без времени — подставить длительность с YouTube и свою позицию."""
    if not is_video(track) or track.get("length", 0) > 0:
        return track
    info = VIDEO_LINKS.get(track) or {}
    pos = WATCH.pos(track, info.get("start_at", 0))
    length = int(info.get("length") or 0)
    if length > 0:
        return dict(track, length=length, time=int(min(pos, length)), time_est=True)
    return dict(track, time=int(pos), elapsed_only=True)      # хотя бы счётчик без сбросов


# ───────────────────────── YouTube Music: обложка и ссылка на трек ─────────────────────────
YTM_URL = "https://music.youtube.com/youtubei/v1/search?prettyPrint=false"
YTM_SONGS = "EgWKAQIIAWoMEA4QChADEAQQCRAF"          # фильтр «Песни»
YTM_CTX = {"client": {"clientName": "WEB_REMIX", "clientVersion": "1.20241023.01.00",
                      "hl": "ru", "gl": "RU"}}


def _walk(o, key):
    """Все словари o[...][key] в дереве JSON."""
    stack = [o]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            if key in x:
                yield x[key]
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)


def _runs(col):
    try:
        return [r.get("text", "") for r in col["musicResponsiveListItemFlexColumnRenderer"]["text"]["runs"]]
    except Exception:
        return []


def _dur(text):
    m = re.fullmatch(r"(?:(\d+):)?(\d+):(\d{2})", (text or "").strip())
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def ytm_parse(js):
    """Ответ поиска → [{'id','title','artist','album','dur','thumb'}]."""
    out = []
    for r in _walk(js, "musicResponsiveListItemRenderer"):
        cols = r.get("flexColumns") or []
        title = "".join(_runs(cols[0])) if cols else ""
        sub = _runs(cols[1]) if len(cols) > 1 else []
        vid = next((v for v in _walk(r, "videoId") if isinstance(v, str) and len(v) == 11), None)
        if not vid or not title:
            continue
        parts = [x.strip() for x in "".join(sub).split("•")]
        if parts and parts[0].casefold() in ("песня", "song", "видео", "video", "клип"):
            parts = parts[1:]
        thumbs = next(iter(_walk(r, "thumbnails")), None) or []
        thumb = thumbs[-1]["url"] if thumbs and isinstance(thumbs[-1], dict) else ""
        thumb = re.sub(r"=w\d+-h\d+[^/]*$", "=w544-h544-l90-rj", thumb)
        out.append({"id": vid, "title": title, "artist": parts[0] if parts else "",
                    "album": parts[1] if len(parts) > 2 else "",
                    "dur": _dur(parts[-1]) if parts else 0, "thumb": thumb})
    return out


def ytm_search(query, songs=True, timeout=8):
    body = {"context": YTM_CTX, "query": query}
    if songs:
        body["params"] = YTM_SONGS
    req = urllib.request.Request(YTM_URL, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36",
                                          "Origin": "https://music.youtube.com",
                                          "Referer": "https://music.youtube.com/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return ytm_parse(json.loads(r.read().decode("utf-8")))


YTM_EXTRA = ("live", "концерт", "remix", "ремикс", "cover", "кавер", "instrumental", "минус",
             "karaoke", "караоке", "sped up", "slowed", "nightcore", "8d")


def core_title(title):
    """«Песня -opening movie version» / «Песня (Live)» → «Песня»."""
    t = re.split(r"\s+[-–—]\s*|\s*[\(\[]", title or "", maxsplit=1)[0]
    return t.strip() or (title or "")


def ytm_best(items, title, artist, length=0, album="", loose=False):
    """Самый похожий трек: название, исполнитель, альбом, длительность.
    loose — сравнивать только основу названия (без приписок в скобках и после « - »)."""
    want_t = _norm_t(core_title(title) if loose else title)
    want_a, want_al = _norm_t(artist), _norm_t(album)
    asked = (title or "").casefold()
    best, score = None, -1
    for it in items:
        nt, na = _norm_t(it["title"]), _norm_t(it["artist"])
        if not want_t or not (want_t in nt or nt in want_t):
            continue
        sc = 2
        if want_a and (want_a in na or na in want_a):
            sc += 3
        if want_al and want_al in _norm_t(it.get("album")):
            sc += 2
        low = it["title"].casefold() + " " + (it.get("album") or "").casefold()
        if any(w in low and w not in asked for w in YTM_EXTRA):
            sc -= 3                           # концерт / ремикс / кавер, а просили не их
        if length and it["dur"]:
            d = abs(it["dur"] - length)
            if d > 20:
                continue                      # другая версия
            sc += 2 if d <= 3 else 1
        if sc > score:
            best, score = it, sc
    return best


class YTMusic:
    """Трек на YouTube Music: обложка (квадратная) и ссылка. Ищет в фоне, отдаёт из кэша."""
    def __init__(self):
        self.cache, self.busy = {}, set()
        self.lock = threading.Lock()
        self.status = ""

    def get(self, track):
        title, artist = (track.get("title") or "").strip(), (track.get("artist") or "").strip()
        if not title:
            return None
        key = (artist.casefold(), title.casefold())
        with self.lock:
            hit = self.cache.get(key)
            if hit is not None:
                if hit.get("id"):
                    return hit
                if time.time() - hit.get("_t", 0) < 600:   # не нашли — повторим через 10 минут
                    return None
            if key in self.busy:
                return None
            self.busy.add(key)
        threading.Thread(target=self._find, args=(key, title, artist, int(track.get("length") or 0),
                                                  (track.get("album") or "").strip()),
                         daemon=True).start()
        return None

    def pending(self, track):
        return ((track.get("artist") or "").strip().casefold(),
                (track.get("title") or "").strip().casefold()) in self.busy

    def _find(self, key, title, artist, length, album=""):
        found = None
        try:
            q = f"{artist} {title}".strip()
            res = ytm_search(q)
            found = ytm_best(res, title, artist, length, album)
            if not found:                                  # без фильтра «Песни»
                res2 = ytm_search(q, songs=False)
                found = ytm_best(res2, title, artist, length, album)
            if not found and core_title(title) != title:   # по основе названия, без приписок
                res3 = ytm_search(f"{artist} {core_title(title)}".strip())
                found = (ytm_best(res3, title, artist, length, album, loose=True)
                         or ytm_best(res + res3, title, artist, length, album, loose=True))
            self.status = ""
        except Exception as e:
            self.status = f"{type(e).__name__}"
        with self.lock:
            if found:
                found["url"] = f"https://music.youtube.com/watch?v={found['id']}"
                self.cache[key] = found
            else:
                self.cache[key] = {"_t": time.time()}
            self.busy.discard(key)
            if len(self.cache) > 500:
                self.cache.clear()


YT_MUSIC = YTMusic()


def cover_thumb(url, size=92):
    """Обложка для окна программы: скачать, обрезать до квадрата, скруглить углы."""
    import io
    from PIL import Image as PImage, ImageDraw
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0) MusicDiscord"})
    with urllib.request.urlopen(req, timeout=8) as r:
        data = r.read(6_000_000)
    im = PImage.open(io.BytesIO(data)).convert("RGB")
    w, h = im.size
    side = min(w, h)
    big = size * 4
    im = im.crop(((w - side) // 2, (h - side) // 2, (w - side) // 2 + side, (h - side) // 2 + side))
    im = im.resize((big, big), PImage.LANCZOS)
    mask = PImage.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big - 1, big - 1), radius=12 * 4, fill=255)
    out = PImage.new("RGB", (big, big), _hex(C["panel"]))
    out.paste(im, (0, 0), mask)
    return out.resize((size, size), PImage.LANCZOS)


def share_text(track):
    """Что скопировать другу: «Кино — Группа крови» и ссылка, если уже нашлась
    (YouTube Music для музыки, сам ролик для видео). Новых поисков не запускает."""
    title, artist = (track.get("title") or "").strip(), (track.get("artist") or "").strip()
    if is_video(track):
        line = f"{title} ({artist})" if artist and title else title or artist
        with VIDEO_LINKS.lock:
            hit = VIDEO_LINKS.cache.get((track.get("title") or "", track.get("artist") or ""))
    else:
        line = f"{artist} — {title}" if artist and title else title or artist
        with YT_MUSIC.lock:
            hit = YT_MUSIC.cache.get((artist.casefold(), title.casefold()))
    url = (hit or {}).get("url")
    return f"{line}\n{url}" if url and line else line


SITE_NAMES = [("youtube.com", "YouTube"), ("youtu.be", "YouTube"), ("twitch.tv", "Twitch"),
              ("vkvideo.ru", "VK Видео"), ("vk.com", "VK Видео"), ("rutube.ru", "Rutube"),
              ("kick.com", "Kick"), ("netflix.com", "Netflix"), ("anilib", "AniLib"),
              ("animego", "AnimeGO"), ("kinopoisk.ru", "Кинопоиск"), ("ok.ru", "OK Видео"),
              ("dzen.ru", "Дзен"), ("tiktok.com", "TikTok"), ("bilibili", "Bilibili"),
              ("jut.su", "Jut.su"), ("anilibria", "AniLibria"), ("aniliberty", "AniLiberty"),
              ("yummyanime", "YummyAnime"), ("yummy-anime", "YummyAnime"), ("animevost", "AnimeVost"),
              ("animejoy", "AnimeJoy"), ("anidub", "AniDub"), ("sovetromantica", "SovetRomantica"),
              ("animedia", "Animedia"), ("anime-bit", "Anime-Bit"), ("animestars", "AnimeStars"),
              ("aniboom", "AniBoom"), ("kodik", "Kodik"), ("sibnet", "Sibnet"), ("rezka", "HDrezka"),
              ("crunchyroll", "Crunchyroll"), ("shikimori", "Shikimori"), ("ivi.ru", "Иви"),
              ("okko.tv", "Okko"), ("wink.ru", "Wink"), ("start.ru", "START"), ("plvideo", "Платформа"),
              ("lordfilm", "LordFilm"), ("lord-film", "LordFilm"), ("kinogo", "Kinogo"),
              ("zetflix", "Zetflix"), ("filmix", "Filmix"), ("seasonvar", "Seasonvar"),
              ("lostfilm", "LostFilm"), ("baskino", "Baskino"), ("kinokrad", "KinoKrad"),
              ("kinovod", "Kinovod"), ("hdkinoteatr", "HDKinoteatr"), ("kinoprofi", "KinoProfi"),
              ("animebest", "AnimeBest"), ("yummyani", "YummyAnime"), ("anixart", "Anixart"), ("anilife", "AniLife")]


def site_name(url):
    """«Смотрит YouTube» — название сайта по ссылке, иначе просто «видео»."""
    host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    name = next((n for dom, n in SITE_NAMES if dom in host), None)
    if name:
        return name
    host = host.removeprefix("www.").removeprefix("m.")
    return host if 3 <= len(host) <= 32 else "видео"       # незнакомый сайт — его адресом


# ── пиратские и прочие сайты с фильмами, сериалами, аниме ──
# Заголовок у них — «Смотреть Магическая битва 2 сезон 5 серия онлайн бесплатно в HD — AnimeGO»,
# а плеер в рамке часто называет себя «Kodik Player». Делаем по-человечески:
# название — «Магическая битва», вторая строка — «2 сезон · 5 серия» (или имя сайта).
_SITE_KEY = re.compile(r"[^a-zа-яё0-9]+")
_KNOWN_SITES = {_SITE_KEY.sub("", n.lower()): n for _, n in SITE_NAMES}
_KNOWN_SITES.update({_SITE_KEY.sub("", d.split(".")[0]): n for d, n in SITE_NAMES
                     if len(d.split(".")[0]) >= 4})               # по адресу: «yummyani» → YummyAnime
_KNOWN_SITES.update({"rezka": "HDrezka", "лордфильм": "LordFilm", "кинопоиск": "Кинопоиск",
                     "джутсу": "Jut.su", "анимего": "AnimeGO"})
GENERIC_PLAYER = re.compile(
    r"^\s*(kodik|alloha|collaps|videocdn|ashdi|hdvb|cdnmovies|bazon|vibix|turbo|lumex|aniboom|sibnet"
    r"|playerjs|plyr|jw\s*player|video\.?js|html5)?\s*(player|плеер|video|видео|embed|iframe)?\s*$", re.I)
_DOMAIN = re.compile(r"^(www\.)?[\w-]+(\.[\w-]+)*\.[a-zрф]{2,}$", re.I)
_PIRATE_HINT = re.compile(
    r"смотреть|онлайн|\bonline\b|бесплатно|\bwatch\b|\bсери[яи]\b|\bсезон|\bэпизод|episode|season"
    r"|\bS\d{1,2}\s*E\d{1,3}\b|в хорошем качестве|\bhd\s*\d{3,4}|озвучк|\bфильм\b|\bсериал\b"
    r"|мультфильм|мультсериал|дорам", re.I)
_JUNK = [
    r"смотреть(\s+(фильм|сериал|аниме|мультфильм|мультсериал|дораму|все\s+серии|все\s+сезоны))?",
    r"онлайн|\bonline\b|бесплатно|\bfree\b|\bwatch\b|full\s+movie|full\s+hd|\bin\s+hd\b",
    r"в\s+(хорошем|отличном|высоком|hd)\s+качестве(\s+(hd|fhd|full\s*hd)?\s*(\d{3,4}p?)?)?",
    r"в\s+качестве\s+(hd|fhd|full\s*hd)?\s*(\d{3,4}p?)?", r"\bhd\s*rip\b|\bweb[- ]?dl\b",
    r"\b(hd|fhd|uhd|4k)\b(\s*\d{3,4}p?)?", r"\b\d{3,4}p\b",
    r"без\s+регистрации(\s+и\s+смс)?|без\s+рекламы|без\s+смс",
    r"на\s+русском(\s+языке)?|в\s+русской\s+озвучке|русская\s+озвучка|с\s+русской\s+озвучкой",
    r"с\s+субтитрами|все\s+серии(\s+подряд)?|все\s+сезоны(\s+подряд)?|все\s+части",
    r"на\s+(сайте|портале)(\s+\S+)?",
]
_JUNK_RE = re.compile(r"(?<![\w])(" + "|".join(_JUNK) + r")(?![\w])", re.I)
_LEAD_KIND = re.compile(r"^\s*(фильм|сериал|мультфильм|мультсериал|аниме(-сериал)?|дорама|тв[- ]шоу|movie|series)\s+",
                        re.I)
_EP = [   # (шаблон, что это) — порядок важен: S01E05 раньше отдельных номеров
    (re.compile(r"\bS(\d{1,2})\s*E(\d{1,4})\b", re.I), "se"),
    (re.compile(r"\b(\d{1,2})\s*(?:-?й\s*)?сезон\w*|\bсезон\s*(\d{1,2})\b|\bseason\s*(\d{1,2})\b"
                r"|\b(\d{1,2})(?:st|nd|rd|th)?\s+season\b", re.I), "s"),
    (re.compile(r"\b(\d{1,4})\s*(?:-?я\s*)?(?:серия|эпизод)\b|\b(?:серия|эпизод)\s*(\d{1,4})\b"
                r"|\bepisode\s*(\d{1,4})\b|\bep\.?\s*(\d{1,4})\b", re.I), "e"),
]
_RANGE = re.compile(r"\b\d+\s*[-–]\s*\d+\s*(сезон\w*|сери[яий]\w*|эпизод\w*)", re.I)
_SEPS = re.compile(r"\s+[|—–\-·:]\s+|\s*\|\s*")


def is_generic_player(title):
    """«Kodik Player», «Видео», «rezka.ag» — это не название фильма."""
    t = (title or "").strip()
    return bool(t) and (bool(GENERIC_PLAYER.match(t)) or bool(_DOMAIN.match(t)))


def site_from_text(part):
    """«HDrezka», «rezka.ag», «AnimeGO.org» → имя сайта или None."""
    p = (part or "").strip().lower()
    if not p or len(p) > 40:
        return None
    full = _SITE_KEY.sub("", p.removeprefix("www."))
    if full in _KNOWN_SITES:                                      # «jut.su» → «Jut.su»
        return _KNOWN_SITES[full]
    key = _SITE_KEY.sub("", re.sub(r"\.(com|org|net|ru|me|tv|su|io|cc|biz|info|ag|club|online|site|pro|top|"
                                   r"ws|to|lol|co|uno|in|xyz|fun|life|live|best)$", "", p.removeprefix("www.")))
    if key in _KNOWN_SITES:
        return _KNOWN_SITES[key]
    for k, n in _KNOWN_SITES.items():
        if len(k) >= 4 and k in key and len(key) <= len(k) + 6:   # «hdrezka», «lordfilm-2024»
            return n
    if _DOMAIN.match(p):
        return p.removeprefix("www.")
    return None


def looks_pirate(title):
    return bool(_PIRATE_HINT.search(title or "")) or any(
        site_from_text(x) for x in _SEPS.split(title or "")[1:])


def clean_video_title(raw):
    """Заголовок страницы с фильмом/серией → {"title", "episode", "site"}."""
    s = re.sub(r"^\(\d+\)\s*", "", (raw or "").strip())         # «(3) …» — счётчик уведомлений
    site = None
    parts = [x for x in _SEPS.split(s) if x.strip()]
    while len(parts) > 1 and site_from_text(parts[-1]):          # «… — AnimeGO», «… | HDrezka»
        site = site or site_from_text(parts.pop())
    while len(parts) > 1 and site_from_text(parts[0]):           # «HDrezka: …»
        site = site or site_from_text(parts.pop(0))
    s = " — ".join(parts)
    m = re.search(r"\s+(?:на|on)\s+([\w.-]{3,30})\s*$", s, re.I)   # «… на LordFilm»
    if m and site_from_text(m.group(1)):
        site = site or site_from_text(m.group(1))
        s = s[:m.start()]
    s = _RANGE.sub(" ", s)                       # «1-25 серия» — это список, а не серия
    season = episode = None
    for rx, kind in _EP:
        m = rx.search(s)
        if not m:
            continue
        nums = [g for g in m.groups() if g]
        if kind == "se":
            season, episode = int(nums[0]), int(nums[1])
        elif kind == "s" and season is None:
            season = int(nums[0])
        elif kind == "e" and episode is None:
            episode = int(nums[0])
        s = s[:m.start()] + " " + s[m.end():]
    s = _JUNK_RE.sub(" ", s)
    s = re.sub(r"\(\s*\)|\[\s*\]", " ", s)
    s = _LEAD_KIND.sub("", s)
    s = re.sub(r"\s{2,}", " ", s)
    # хвосты: « — », запятые, двоеточия, лишние слова-связки на концах
    for _ in range(3):
        s = re.sub(r"^[\s|—–\-·:,.!]+|[\s|—–\-·:,!]+$", "", s)
        s = re.sub(r"(?i)^(и|в|на|все|and|in)\s+|\s+(и|в|на|все|and|in)$", "", s)
    parts = [x.strip() for x in _SEPS.split(s) if x.strip()]
    s = parts[0] if parts else s
    alt = re.split(r"\s+/\s+", s)            # «Во все тяжкие / Breaking Bad (2008)» — оставим русское
    if len(alt) > 1 and len(alt[0]) >= 2:
        year = re.search(r"\((19|20)\d\d\)\s*$", alt[-1])
        s = alt[0] + (" " + year.group(0).strip() if year and not re.search(r"\(\d{4}\)", alt[0]) else "")
    ep = " · ".join(x for x in (f"{season} сезон" if season else "", f"{episode} серия" if episode else "") if x)
    return {"title": s.strip() or (raw or "").strip(), "episode": ep, "site": site}


_BROWSER_WIN = re.compile(r"\s*[-—–]\s*(Microsoft\W?\s*Edge|Google Chrome|Chromium|Opera(\s+GX)?|Яндекс\s*Браузер"
                          r"|Yandex(\s+Browser)?|Mozilla Firefox|Firefox)\s*$", re.I)
_WIN_PROFILE = re.compile(r"\s+[-—–:]\s+(Personal|Личный|Личное|Профиль\s*\d*|Profile\s*\d*|Work|Рабочий"
                          r"|InPrivate|Гость|Guest|[^-—–]{1,24}\s*\(?InPrivate\)?)\s*:?\s*$", re.I)
_WIN_MORE = re.compile(r"\s+(and|и)\s+(ещё|еще\s+)?\s*\d+\s+(more\s+)?(pages?|tabs?|страниц\w*|вкладк\w*)"
                       r"(\s+(more))?\s*$", re.I)


def tidy_window_title(t):
    """«Магическая битва… и ещё 3 страницы - Личный — Microsoft Edge» → заголовок вкладки или ""."""
    t = (t or "").replace("\u200b", "").strip()
    if not _BROWSER_WIN.search(t):
        return ""
    t = _BROWSER_WIN.sub("", t)
    t = _WIN_PROFILE.sub("", t)
    t = _WIN_MORE.sub("", t)
    return t.strip()


def browser_window_titles():
    """Заголовки активных вкладок всех окон браузеров (Edge, Chrome, Opera, Яндекс, Firefox)."""
    if not user32:
        return []
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                t = tidy_window_title(buf.value)
                if t:
                    found.append(t)
        return True

    try:
        user32.EnumWindows(cb, 0)
    except Exception:
        return []
    return found


def page_for_player(titles=None):
    """Плеер не сказал название — берём вкладку браузера, похожую на страницу с фильмом/серией."""
    titles = browser_window_titles() if titles is None else titles
    good = [t for t in titles if not is_generic_player(t) and looks_pirate(t)]
    return good[0] if len(good) == 1 else ""      # две разные — не угадываем


def pirate_fix(title, artist, titles=None):
    """Для ролика в браузере: (название, вторая строка, сайт, исходный заголовок) или None,
    если это обычный ролик (YouTube и т.п.) и трогать не надо. ("", …) — пропустить сессию."""
    raw = title
    if is_browser_placeholder(title) or is_generic_player(title):
        raw = page_for_player(titles)
        if not raw:
            return ("", "", None, title) if is_browser_placeholder(title) else None
    elif artist and not (is_generic_player(artist) or site_from_text(artist)):
        return None                                   # у ролика есть канал — это YouTube и т.п.
    if raw == title and not looks_pirate(title):
        return None
    c = clean_video_title(raw)
    site = c["site"] or (site_from_text(artist) if artist else None)
    return c["title"], c["episode"] or site or "", site, raw


# ── постер тайтла, когда у ролика нет превью: аниме — Shikimori, фильмы и сериалы — Википедия ──
ANIME_SITES = {"AnimeGO", "Jut.su", "AniLibria", "AniLiberty", "YummyAnime", "AnimeVost", "AnimeJoy", "AniDub",
               "SovetRomantica", "Animedia", "Anime-Bit", "AnimeStars", "AniBoom", "Kodik", "Shikimori",
               "Crunchyroll", "AniLib", "AnimeBest", "Anixart", "AniLife"}
FILM_SITES = {"HDrezka", "LordFilm", "Kinogo", "Zetflix", "Filmix", "Seasonvar", "LostFilm", "Baskino", "KinoKrad",
              "Kinovod", "HDKinoteatr", "KinoProfi", "Кинопоиск", "Иви", "Okko", "Wink", "START", "Netflix"}
SHIKI = "https://shikimori.io"            # бывший shikimori.one (оттуда теперь перенаправляет)
_YEAR = re.compile(r"\((19|20)\d\d\)")


def _stems(s):
    """Слова названия по первым 5 буквам: «Невероятное приключение» ≈ «Невероятные приключения»."""
    s = _YEAR.sub(" ", (s or "").casefold().replace("ё", "е"))
    s = re.sub(r"[,:]?\s*(сезон|season)\s*\d+|\d+\s*(сезон|season)", " ", s)
    return [w[:5] for w in re.findall(r"\w+", s)]


def title_score(want, got):
    a, b = _stems(want), _stems(got)
    if not a or not b:
        return 0.0
    sa, sb = set(a), set(b)
    sc = len(sa & sb) / max(len(sa), len(sb))
    return sc if a[0] == b[0] else sc * 0.8          # первое слово совпадает — надёжнее


def _get_json(url, timeout=6):
    req = urllib.request.Request(url, headers={"User-Agent": "MusicToDiscord/1.0 (https://github.com/SevereClaw/DiscordMonitror) python-urllib",
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _pick(cands, want, year):
    """cands: [(название, год, картинка)] → лучшая картинка или None."""
    best, url = 0.0, None
    for names, y, img in cands:
        sc = max((title_score(want, n) for n in names if n), default=0.0)
        if year and y and str(y) == year:
            sc += 0.1
        if sc > best:
            best, url = sc, img
    return url if best >= 0.75 else None


def shikimori_poster(title, year=""):
    js = _get_json(f"{SHIKI}/api/animes?limit=8&search=" + urllib.parse.quote(title))
    cands = []
    for x in js or []:
        img = ((x.get("image") or {}).get("original") or "")
        if not img or "missing" in img:
            continue
        cands.append(((x.get("russian"), x.get("name")), (x.get("aired_on") or "")[:4],
                      img if img.startswith("http") else SHIKI + img.split("?")[0]))
    return _pick(cands, title, year)


WIKI_API = "https://ru.wikipedia.org/w/api.php?action=query&format=json&redirects=1&"
_FILMISH = re.compile(r"фильм|сериал|мультфильм|мультсериал|аниме|телесериал|минисериал|шоу", re.I)


def wiki_poster(title, year=""):
    """Постер фильма/сериала из русской Википедии (iTunes русские названия фильмов не знает).
    Постеры там несвободные — берём файл из свойства страницы page_image, потом ссылку на него."""
    q = f"{title} {year} фильм OR сериал OR мультфильм".replace("  ", " ")
    js = _get_json(WIKI_API + "generator=search&gsrlimit=8&prop=pageprops&ppprop=page_image|page_image_free"
                   "&gsrsearch=" + urllib.parse.quote(q))
    pages = sorted(((js.get("query") or {}).get("pages") or {}).values(), key=lambda x: x.get("index", 99))
    cands = []
    for x in pages:
        pp = x.get("pageprops") or {}
        img = pp.get("page_image") or pp.get("page_image_free") or ""
        t = x.get("title") or ""
        kind = re.search(r"\s*\(([^)]*)\)\s*$", t)
        if not img or (kind and not _FILMISH.search(kind.group(1))):
            continue                         # «Дюна (роман)», «Ведьмак (персонаж)» — не то
        y = re.search(r"(19|20)\d\d", kind.group(1)) if kind else None
        cands.append(((t[:kind.start()] if kind else t,), y.group(0) if y else "", img))
    fname = _pick(cands, title, year)
    if not fname:
        return None
    js = _get_json(WIKI_API + "prop=imageinfo&iiprop=url&iiurlwidth=600&titles="
                   + urllib.parse.quote("Файл:" + fname))
    for x in ((js.get("query") or {}).get("pages") or {}).values():
        for ii in x.get("imageinfo") or []:
            url = ii.get("thumburl") or ii.get("url")
            if url:
                return url.split("?")[0]
    return None


class TitlePosters:
    """Постер фильма/сериала/аниме по названию; ищет в фоне, отдаёт из кэша."""
    def __init__(self):
        self.cache = {}
        self.busy = set()
        self.lock = threading.Lock()

    @staticmethod
    def site_of(track):
        """Сайт ролика: из заголовка страницы, иначе по найденной ссылке (вкладка Firefox)."""
        if track.get("site"):
            return track["site"]
        with VIDEO_LINKS.lock:
            hit = VIDEO_LINKS.cache.get((track.get("title") or "", track.get("artist") or "")) or {}
        return site_name(hit["url"]) if hit.get("url") else ""

    def wanted(self, track):
        """Фильм/серия/аниме: заголовок был пиратским или ссылка ведёт на сайт с аниме и кино."""
        return bool(track.get("pirate")) or (is_video(track) and self.site_of(track) in ANIME_SITES | FILM_SITES)

    def get(self, track):
        title = (track.get("title") or "").strip()
        if not title or not self.wanted(track):
            return None
        key = (title, self.site_of(track))
        with self.lock:
            if key in self.cache:
                return self.cache[key]
            if key in self.busy:
                return None
            self.busy.add(key)
        threading.Thread(target=self._find, args=(key,), daemon=True).start()
        return None

    def _find(self, key):
        title, site = key
        m = _YEAR.search(title)
        year = m.group(0)[1:5] if m else ""
        q = _YEAR.sub("", title).strip()
        order = (shikimori_poster, wiki_poster) if site in ANIME_SITES else (wiki_poster, shikimori_poster)
        url = None
        for fn in order:
            try:
                url = fn(q, year)
            except Exception:
                url = None
            if url:
                break
        with self.lock:
            self.cache[key] = url
            self.busy.discard(key)
            if len(self.cache) > 300:
                self.cache.clear()


TITLE_POSTERS = TitlePosters()


# ── какая серия идёт на YummyAnime ──
# Плеер сайта сообщает Windows только название аниме, а адрес и заголовок вкладки при смене серии
# не меняются. Зато сайт сам ведёт историю просмотра в базе браузера (IndexedDB «YummyDB»,
# таблица animes: {id, url, watched_ep: {id_видео: {time, date}}}) и обновляет её прямо во время
# просмотра. Читаем её из профиля Firefox: свежая запись — текущая серия; номер серии — из API
# сайта, название серии — из MyAnimeList (Jikan), по-английски: русских названий серий в открытом доступе нет.
YANI_API = "https://api.yani.tv"
JIKAN_API = "https://api.jikan.moe/v4"


def snappy_raw(data):
    """Распаковка snappy (простой формат, без кадров) — так Firefox сжимает значения IndexedDB."""
    n = shift = pos = 0
    while True:
        b = data[pos]
        pos += 1
        n |= (b & 0x7F) << shift
        shift += 7
        if b < 0x80:
            break
    out = bytearray()
    while pos < len(data):
        tag = data[pos]
        pos += 1
        kind, ln = tag & 3, tag >> 2
        if kind == 0:                                   # литерал
            if ln >= 60:
                extra = ln - 59
                ln = int.from_bytes(data[pos:pos + extra], "little")
                pos += extra
            ln += 1
            out += data[pos:pos + ln]
            pos += ln
            continue
        if kind == 1:                                   # копия, смещение 11 бит
            ln, off = (ln & 7) + 4, ((tag >> 5) << 8) | data[pos]
            pos += 1
        else:                                           # копия, смещение 2 или 4 байта
            width = 2 if kind == 2 else 4
            ln, off = ln + 1, int.from_bytes(data[pos:pos + width], "little")
            pos += width
        if not 0 < off <= len(out):
            raise ValueError("snappy: плохое смещение")
        for _ in range(ln):                             # копия может перекрывать саму себя
            out.append(out[-off])
    if len(out) != n:
        raise ValueError("snappy: не та длина")
    return bytes(out)


class _StructuredClone:
    """Значение JavaScript из формата structured clone (SpiderMonkey) — то, что лежит в IndexedDB
    Firefox. Понимает обычные данные: числа, строки, объекты, массивы, Map, Set, даты."""
    FLOAT_MAX, HEADER = 0xFFF00000, 0xFFF10000
    NULL, UNDEFINED, BOOLEAN, INT32, STRING, DATE, REGEXP = (0xFFFF0000 + i for i in range(7))
    ARRAY, OBJECT = 0xFFFF0007, 0xFFFF0008
    BIGINT, BIGINT_OBJECT = 0xFFFF001D, 0xFFFF001E
    BOOLEAN_OBJECT, STRING_OBJECT, NUMBER_OBJECT, BACK_REFERENCE = 0xFFFF000A, 0xFFFF000B, 0xFFFF000C, 0xFFFF000D
    MAP, SET, END_OF_KEYS = 0xFFFF0011, 0xFFFF0012, 0xFFFF0013

    def __init__(self, buf):
        self.buf, self.pos, self.objs = buf, 0, []

    def pair(self, peek=False):
        if self.pos + 8 > len(self.buf):
            raise ValueError("structured clone: данные кончились")
        lo, hi = struct.unpack_from("<II", self.buf, self.pos)
        if not peek:
            self.pos += 8
        return hi, lo

    def double(self):
        v = struct.unpack_from("<d", self.buf, self.pos)[0]
        self.pos += 8
        return v

    def string(self, data):
        n, latin1 = data & 0x7FFFFFFF, data & 0x80000000
        size = n if latin1 else 2 * n
        raw = self.buf[self.pos:self.pos + size]
        self.pos += (size + 7) // 8 * 8                 # выравнивание на 8 байт
        return raw.decode("latin-1") if latin1 else raw.decode("utf-16-le")

    def entries(self):
        """Пары ключ/значение до END_OF_KEYS (объект, массив, Map)."""
        while self.pair(peek=True)[0] != self.END_OF_KEYS:
            yield self.read(), self.read()
        self.pos += 8

    def read(self):
        tag, data = self.pair()
        if tag < self.FLOAT_MAX:                         # число: сами 8 байт — это double
            self.pos -= 8
            return self.double()
        if tag in (self.NULL, self.UNDEFINED):
            return None
        if tag == self.BOOLEAN:
            return bool(data)
        if tag == self.INT32:
            return data - (1 << 32) if data & 0x80000000 else data
        if tag == self.STRING:
            return self.string(data)
        if tag == self.BACK_REFERENCE:
            return self.objs[data]
        if tag == self.DATE:
            v = self.double()
            self.objs.append(v)
            return v
        if tag == self.REGEXP:                           # флаги в data, дальше строка-шаблон
            tag2, data2 = self.pair()
            v = self.string(data2)
            self.objs.append(v)
            return v
        if tag in (self.BIGINT, self.BIGINT_OBJECT):     # длина в 64-битных «цифрах», старший бит — знак
            n = data & 0x7FFFFFFF
            v = int.from_bytes(self.buf[self.pos:self.pos + 8 * n], "little")
            self.pos += 8 * n
            v = -v if data & 0x80000000 else v
            if tag == self.BIGINT_OBJECT:
                self.objs.append(v)
            return v
        if tag == self.BOOLEAN_OBJECT:
            self.objs.append(bool(data))
            return bool(data)
        if tag == self.NUMBER_OBJECT:
            v = self.double()
            self.objs.append(v)
            return v
        if tag == self.STRING_OBJECT:
            v = self.string(data)
            self.objs.append(v)
            return v
        if tag in (self.OBJECT, self.ARRAY, self.MAP):
            obj = {}
            self.objs.append(obj)
            for k, v in self.entries():
                obj[k] = v
            return obj
        if tag == self.SET:
            items = []
            self.objs.append(items)
            while self.pair(peek=True)[0] != self.END_OF_KEYS:
                items.append(self.read())
            self.pos += 8
            return items
        raise ValueError(f"structured clone: тип {tag:#x} не поддерживается")


def structured_clone(buf):
    sc = _StructuredClone(buf)
    if sc.pair(peek=True)[0] == sc.HEADER:
        sc.pos += 8
    return sc.read()


def firefox_idb(origin_glob, db_name, store):
    """Все значения таблицы store из базы IndexedDB db_name сайтов origin_glob во всех профилях Firefox.
    Базу копируем (Firefox держит её открытой и дописывает в журнал -wal) и читаем копию."""
    import glob
    import shutil
    import tempfile
    base = os.path.join(os.environ.get("APPDATA", ""), "Mozilla", "Firefox", "Profiles")
    out = []
    for path in glob.glob(os.path.join(glob.escape(base), "*", "storage", "default", origin_glob, "idb", "*.sqlite")):
        tmp = tempfile.mkdtemp(prefix="md-idb-")
        try:
            for ext in ("", "-wal"):
                if os.path.isfile(path + ext):
                    shutil.copyfile(path + ext, os.path.join(tmp, "db.sqlite" + ext))
            con = sqlite3.connect(os.path.join(tmp, "db.sqlite"))
            try:
                if not con.execute("SELECT 1 FROM database WHERE name = ?", (db_name,)).fetchone():
                    continue
                rows = con.execute("SELECT od.data FROM object_data od JOIN object_store os "
                                   "ON os.id = od.object_store_id WHERE os.name = ?", (store,)).fetchall()
            finally:
                con.close()
            for (data,) in rows:
                if isinstance(data, bytes):              # число — значение в отдельном файле, нам не нужно
                    try:
                        out.append(structured_clone(snappy_raw(data)))
                    except (ValueError, IndexError, struct.error, UnicodeDecodeError):
                        continue
        except (OSError, sqlite3.Error):
            continue
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return out


def yummy_slug(url):
    """«https://old.yummyani.me/catalog/item/neveroyatnye-…-1» → «neveroyatnye-…-1» (или "")."""
    u = urllib.parse.urlsplit(url or "")
    host = (u.hostname or "").lower()
    m = re.match(r"/catalog/item/([\w-]+)", u.path or "")
    return m.group(1) if m and ("yummyani" in host or "yummy-anime" in host) else ""


def yummy_last_watch(records, slug, now=None, fresh=20 * 60):
    """Из истории сайта: (id аниме, id видео) серии, которую смотрят сейчас, или None.
    Сайт обновляет запись каждые несколько секунд просмотра; старая запись — не «сейчас»."""
    now = time.time() if now is None else now
    best = None
    for r in records:
        if not isinstance(r, dict) or r.get("url") != slug:
            continue
        for vid, w in (r.get("watched_ep") or {}).items():
            date = (w or {}).get("date") if isinstance(w, dict) else None
            if isinstance(date, (int, float)) and (best is None or date > best[0]):
                best = (date, r.get("id"), vid)
    if not best or now - best[0] > fresh:
        return None
    try:
        return int(best[1]), int(best[2])
    except (TypeError, ValueError):
        return None


def episode_text(number, title="", total=0):
    """«5 серия из 26 · Dio the Invader». Всего серий — если известно (у «Ван-Пис» его нет)."""
    n = str(number or "").strip()
    ep = n
    if re.fullmatch(r"\d+(\.\d+)?", n):
        ep = f"{n} серия"
        if total > 1 and n.isdigit() and int(n) <= total:
            ep += f" из {total}"
    return " · ".join(x for x in (ep, (title or "").strip()) if x)


class AnimeEpisodes:
    """«5 серия из 26 · Dio the Invader» и ссылка на Shikimori для вкладки YummyAnime.
    Читает в фоне, отдаёт из кэша."""
    REFRESH = 8                     # секунд между чтениями базы Firefox

    def __init__(self):
        self.lock = threading.Lock()
        self.now = {}               # слаг -> (текст или None, когда проверяли)
        self.busy = set()
        self.about = {}             # слаг -> ({id MAL, id Shikimori, всего серий, название}, когда читали)
        self.ep = {}                # слаг -> (название аниме, номер серии) — для итогов недели
        self.videos = {}            # id аниме -> ({id видео: номер}, когда читали)
        self.titles = {}            # (id MAL, номер) -> (название или "", когда спросить снова / None)
        self.status = ""

    def _cached(self, url):
        """(текст серии, сведения о тайтле) из кэша; устарело — перечитать в фоне."""
        slug = yummy_slug(url)
        if not slug:
            return None, None
        with self.lock:
            text, at = self.now.get(slug, (None, 0.0))
            if time.monotonic() - at >= self.REFRESH and slug not in self.busy:
                self.busy.add(slug)
                threading.Thread(target=self._refresh, args=(slug,), daemon=True).start()
        return text, self.about.get(slug, (None,))[0]

    def get(self, url):
        return self._cached(url)[0]

    def episode(self, url):
        """(название аниме, номер серии) или None — для итогов недели."""
        self._cached(url)
        return self.ep.get(yummy_slug(url))

    def link(self, url):
        """Страница аниме на Shikimori или "" (пока не узнали или тайтла там нет)."""
        shiki = (self._cached(url)[1] or {}).get("shiki")
        return f"{SHIKI}/animes/{shiki}" if shiki else ""

    def shiki_id(self, url):
        """id аниме на Shikimori или 0."""
        return (self._cached(url)[1] or {}).get("shiki") or 0

    def note(self, url):
        """Для строки состояния в окне: нашлась ли серия и почему нет."""
        slug = yummy_slug(url)
        if not slug:
            return ""
        with self.lock:
            text, at = self.now.get(slug, (None, 0.0))
        if text:
            return f"серия ✓ ({text[:40]})"
        if not at:
            return "ищу серию…"
        return f"серия: {self.status}" if self.status else "серия: нет в истории YummyAnime в Firefox"

    def _about(self, slug):
        """{mal, shiki, total}: id на MyAnimeList и Shikimori, всего серий (0 — неизвестно).
        Узнаём по адресу страницы (или по id) — кнопка Shikimori есть, даже если серия не нашлась.
        Раз в час перечитываем: у онгоинга число серий иногда появляется позже."""
        hit = self.about.get(slug)
        if hit is None or time.monotonic() - hit[1] > 3600:
            try:
                info = _get_json(f"{YANI_API}/anime/{urllib.parse.quote(slug)}").get("response") or {}
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                info = {}                                # такого адреса API не знает
            ids = info.get("remote_ids") or {}
            mal = int(ids.get("myanimelist_id") or 0)
            hit = ({"mal": mal, "shiki": int(ids.get("shikimori_id") or 0) or mal,
                    "total": int((info.get("episodes") or {}).get("count") or 0),
                    "name": (info.get("title") or "").strip()}, time.monotonic())
            self.about[slug] = hit
        return hit[0]

    def _numbers(self, anime_id, video_id):
        """{id видео: номер серии}. Перечитываем, если в списке нет этого видео
        (у онгоинга вышла новая серия), но не чаще раза в 5 минут."""
        hit = self.videos.get(anime_id)
        if hit is None or (video_id not in hit[0] and time.monotonic() - hit[1] > 300):
            vids = _get_json(f"{YANI_API}/anime/{anime_id}/videos").get("response") or []
            hit = ({int(v["video_id"]): str(v.get("number") or "") for v in vids if v.get("video_id")},
                   time.monotonic())
            self.videos[anime_id] = hit
        return hit[0]

    def _title(self, mal, number):
        """Название серии из MyAnimeList или "". Нет связи — пробуем снова через 5 минут."""
        key = (mal, number)
        hit = self.titles.get(key)
        if hit is not None and (hit[1] is None or time.monotonic() < hit[1]):
            return hit[0]
        try:
            js = _get_json(f"{JIKAN_API}/anime/{mal}/episodes/{int(number)}")
            self.titles[key] = ((((js or {}).get("data") or {}).get("title") or "").strip(), None)
        except urllib.error.HTTPError as e:
            self.titles[key] = ("", None if e.code == 404 else time.monotonic() + 300)
        except Exception:
            self.titles[key] = ("", time.monotonic() + 300)
        return self.titles[key][0]

    def _refresh(self, slug):
        text = ep = None
        try:
            about = self._about(slug)
            hit = yummy_last_watch(firefox_idb("https+++*yumm*", "YummyDB", "animes"), slug)
            if hit:
                anime_id, video_id = hit
                if not about["mal"]:                     # по адресу не узнали — по id из истории
                    about = self._about(str(anime_id))
                number = self._numbers(anime_id, video_id).get(video_id, "")
                mal = about["mal"]
                title = self._title(mal, number) if mal and number.isdigit() else ""
                text = episode_text(number, title, about["total"]) or None
                ep = (about.get("name") or "", number) if number else None
            self.status = ""
        except Exception as e:                           # нет связи с API — оставим прошлую серию
            self.status = f"{type(e).__name__}: {e}"[:60]
        with self.lock:
            keep = not text and self.status              # ошибка — оставим прошлую серию
            prev = self.now.get(slug, (None, 0.0))[0]
            self.now[slug] = (prev if keep else text, time.monotonic())
            if not keep:
                self.ep[slug] = ep
            self.busy.discard(slug)


ANIME_EPISODES = AnimeEpisodes()


# ───────────────────────── песня из аниме: опенинг или эндинг (AnimeThemes) ─────────────────────────
# AnimeThemes — открытая база опенингов и эндингов. Нашлась песня с тем же названием и тем же
# исполнителем — «OP 2 · Магическая битва» (русское название — с Shikimori по id MyAnimeList).
# Спрашиваем их GraphQL: у песен и исполнителей там есть и латиница, и японское написание.
ANIMETHEMES_GQL = "https://graphql.animethemes.moe/"
ANIMETHEMES_SITE = "https://animethemes.moe"
_AT_SONG = """title { romaji native }
      performances { as artist { name { main native } } }
      animethemes { type sequence anime { title { romaji english native } slug year
        resources { nodes { site externalId } } } }"""


def _flat(s):
    """Для сравнения: без регистра, скобок, знаков и долгот («Kyō» = «Kyou» = «kyo»);
    японское — сначала латиницей («廻廻奇譚» → «kaikai kitan»)."""
    if has_japanese(s):
        s = romaji(s)
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    s = re.sub(r"[\(\[（【].*?[\)\]）】]", " ", s)
    s = re.sub(r"[^\w]+", " ", s)
    for a, b in (("ou", "o"), ("oo", "o"), ("uu", "u"), ("aa", "a"), ("ii", "i"), ("ee", "e")):
        s = s.replace(a, b)
    return s.strip()


def _title_keys(title):
    return {k for k in (_flat(title).replace(" ", ""), _flat(core_title(title)).replace(" ", "")) if k}


def _name_keys(name):
    """«Kenshi Yonezu» → {"kenshiyonezu", "yonezukenshi"}: у японских имён бывает и тот, и другой порядок."""
    keys = set()
    for part in [name or ""] + _ARTIST_SPLIT.split(name or ""):
        toks = _flat(part).split()
        if toks:
            keys |= {"".join(toks), "".join(reversed(toks))}
    return keys


def anime_song_pick(songs, artist, title):
    """Песня из ответа AnimeThemes с тем же названием и тем же исполнителем → её тема в аниме
    (самое раннее аниме, опенинг раньше эндинга) или None."""
    want_t, want_a = _title_keys(title), _name_keys(artist)
    if not want_t or not want_a:
        return None
    for s in songs or []:
        if not isinstance(s, dict):
            continue
        t = s.get("title") or {}
        if not any(_title_keys(x) & want_t for x in (t.get("romaji"), t.get("native")) if x):
            continue
        names = set()
        for p in s.get("performances") or []:
            n = ((p or {}).get("artist") or {}).get("name") or {}
            for x in (n.get("main"), n.get("native"), (p or {}).get("as")):
                names |= _name_keys(x)
        if names and not names & want_a:
            continue
        if not names:                                # исполнитель в базе не записан — тогда только
            full = _flat(title).replace(" ", "")     # то же длинное название целиком, без приписок
            if len(full) < 12 or not any(_flat(x).replace(" ", "") == full for x in (t.get("romaji"), t.get("native")) if x):
                continue
        themes = [t for t in s.get("animethemes") or [] if isinstance(t, dict) and t.get("anime")]
        if not themes:
            continue
        t = min(themes, key=lambda t: (t["anime"].get("year") or 9999, t.get("type") != "OP", t.get("sequence") or 0))
        anime = t["anime"]
        mal = next((int(r.get("externalId") or 0) for r in (anime.get("resources") or {}).get("nodes") or []
                    if (r or {}).get("site") == "MAL"), 0)
        name = anime.get("title") or {}
        kind = {"IN": "Insert"}.get((t.get("type") or "").upper(), (t.get("type") or "").upper() or "OP")
        return {"kind": kind + (f" {t['sequence']}" if t.get("sequence") else ""),
                "anime": name.get("english") or name.get("romaji") or "", "slug": anime.get("slug") or "",
                "mal": mal}
    return None


def animethemes_gql(query, variables):
    body = json.dumps({"query": query, "variables": variables}).encode()
    req = urllib.request.Request(ANIMETHEMES_GQL, data=body, headers={
        "User-Agent": "MusicToDiscord/1.0 (https://github.com/SevereClaw/DiscordMonitror) python-urllib",
        "Accept": "application/json", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=8) as r:
        js = json.loads(r.read().decode("utf-8", "replace"))
    if js.get("errors") and not js.get("data"):
        raise ValueError(str(js["errors"][0].get("message", "ошибка GraphQL"))[:80])
    return js.get("data") or {}


def animethemes_songs(query):
    """Песни AnimeThemes: поиск по названию (латиницей)."""
    data = animethemes_gql("query($q: String!) { search(search: $q) { songs { " + _AT_SONG + " } } }",
                           {"q": query})
    return (data.get("search") or {}).get("songs") or []


def animethemes_exact(title):
    """Песни с точно таким названием — японским или латиницей (поиск японское не находит)."""
    field = "titleNative" if has_japanese(title) else "titleRomaji"
    data = animethemes_gql("query($t: String!) { songPagination(" + field + ": $t, first: 10) { data { "
                           + _AT_SONG + " } } }", {"t": title})
    return (data.get("songPagination") or {}).get("data") or []


class AnimeSongs:
    """Опенинг/эндинг для трека: {"text": "OP 2 · Магическая битва", "url": ...}. Ищет в фоне."""
    def __init__(self):
        self.cache, self.busy = {}, set()
        self.lock = threading.Lock()
        self.status = ""

    @staticmethod
    def _key(track):
        return ((track.get("artist") or "").strip().casefold(), (track.get("title") or "").strip().casefold())

    def get(self, track):
        title, artist = (track.get("title") or "").strip(), (track.get("artist") or "").strip()
        if not title or not artist or is_video(track):
            return None
        key = self._key(track)
        with self.lock:
            hit = self.cache.get(key)
            if hit is not None and (hit.get("text") or time.time() < hit.get("_retry", 0)):
                return hit if hit.get("text") else None
            if key in self.busy:
                return None
            self.busy.add(key)
        threading.Thread(target=self._find, args=(key, title, artist), daemon=True).start()
        return None

    def pending(self, track):
        return self._key(track) in self.busy

    def _find(self, key, title, artist):
        found, retry = None, time.time() + 7 * 86400      # не аниме — не спрашиваем неделю
        try:
            query = core_title(title)
            found = anime_song_pick(animethemes_songs(romaji(query) if has_japanese(query) else query),
                                    artist, title)
            if not found:                                  # поиск не нашёл — точное название
                found = anime_song_pick(animethemes_exact(query), artist, title)
            if found:
                name = ""
                if found["mal"]:
                    try:
                        name = (_get_json(f"{SHIKI}/api/animes/{found['mal']}").get("russian") or "").strip()
                    except Exception:
                        pass
                found["text"] = f"{found['kind']} · {name or found['anime']}"
                found["url"] = (f"{SHIKI}/animes/{found['mal']}" if found["mal"]
                                else f"{ANIMETHEMES_SITE}/anime/{found['slug']}")
                found["site"] = "Shikimori" if found["mal"] else "AnimeThemes"
            self.status = ""
        except Exception as e:
            self.status = f"{type(e).__name__}: {e}"[:60]
            retry = time.time() + 600                      # нет связи — через 10 минут
        with self.lock:
            self.cache[key] = found or {"_retry": retry}
            self.busy.discard(key)
            if len(self.cache) > 500:
                self.cache.clear()


ANIME_SONGS = AnimeSongs()


def video_channel(track, info):
    """Вторая строка карточки ролика. У YouTube — канал. У сайта с аниме и кино (канала нет) —
    серия: на YummyAnime из истории сайта, иначе из заголовка вкладки; не вышло — имя сайта."""
    if track.get("artist") or not info or not info.get("url") or is_youtube(info.get("url")):
        return track.get("artist") or ""
    return (ANIME_EPISODES.get(info["url"]) or clean_video_title(info.get("page") or "")["episode"]
            or site_name(info["url"]))


def watched_episode(track, info):
    """(аниме, серия) ролика для итогов недели или None. YummyAnime — из истории сайта,
    другие сайты с аниме — из заголовка вкладки («… 5 серия — AnimeGO»)."""
    url = (info or {}).get("url")
    if not track or not is_video(track) or not url or is_youtube(url):
        return None
    ep = ANIME_EPISODES.episode(url)
    if ep:
        return ep[0] or (track.get("title") or "").strip(), ep[1]
    if site_name(url) in ANIME_SITES:
        c = clean_video_title(info.get("page") or "")
        if c["episode"] and c["title"]:
            return c["title"], c["episode"]
    return None


# ── «Смотрю» для сайта: CyberSite на этом же компьютере читает файл и дополняет список с Shikimori ──
WATCHING_PATH = os.path.join(CFG_DIR, "watching.json")
WATCHING_MAX = 200


def episode_parts(episode):
    """«5» или «2 сезон · 5 серия» → (сезон, серия); неизвестное — 0."""
    s = str(episode or "")
    season = re.search(r"(\d+)\s*сезон", s)
    ep = re.search(r"(\d+)(?:\.\d+)?\s*серия", s) or re.fullmatch(r"\s*(\d+)(?:\.\d+)?\s*", s)
    return int(season.group(1)) if season else 0, int(ep.group(1)) if ep else 0


def note_watching(anime, episode, shiki=0, ts=None, path=None):
    """Записывает засчитанную серию в watching.json: какое аниме смотрю и на какой серии.
    Номер не уменьшается (пересмотрел старую серию), кроме первой — значит, начал заново."""
    path = path or WATCHING_PATH
    season, ep = episode_parts(episode)
    anime = (anime or "").strip()
    if not anime or not ep:
        return False
    try:
        with open(path, "r", encoding="utf-8") as f:
            old = json.load(f).get("list") or []
    except (OSError, ValueError, AttributeError):
        old = []                                     # файла ещё нет или он испорчен — начинаем заново
    ident = (anime.casefold(), season)

    def same(x):
        if shiki and x.get("shiki"):
            return x["shiki"] == shiki
        return (str(x.get("title") or "").casefold(), x.get("season") or 0) == ident

    old = [x for x in old if isinstance(x, dict)]
    prev = next((x for x in old if same(x)), {})
    item = {"title": anime, "season": season, "shiki": shiki or prev.get("shiki") or 0,
            "ep": ep if ep == 1 else max(ep, int(prev.get("ep") or 0)),
            "ts": int(time.time() if ts is None else ts)}
    items = [item] + [x for x in old if not same(x)]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "list": items[:WATCHING_MAX]}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)                            # CyberSite не прочитает файл наполовину
    return True


def episode_needed(length):
    """Серия засчитана, если посмотрена половина (но не больше 10 минут)."""
    return min(length / 2, 600) if length and length > 0 else 600


def watch_buttons(info):
    """«▶ Смотреть» и, у аниме с YummyAnime, «На Shikimori»."""
    url = (info or {}).get("url")
    if not url:
        return []
    btns = [{"label": "▶ Смотреть", "url": url[:512]}]
    shiki = ANIME_EPISODES.link(url)
    if shiki:
        btns.append({"label": "📋 На Shikimori", "url": shiki})
    return btns


def as_watching(act, info, track=None):
    """Карточка ролика из браузера: «Смотрит YouTube» вместо «Слушает <приложение>»."""
    act["type"] = 3
    url = (info or {}).get("url")
    act["name"] = site_name(url) if url or not (track or {}).get("site") else track["site"]
    act["status_display_type"] = 2          # в списке участников — название ролика


def add_video_link(act, info):
    """Название и картинка карточки — ссылка на видео (кликается в профиле Discord)."""
    if not info or not info.get("url"):
        return
    act["details_url"] = info["url"][:256]
    act.setdefault("assets", {})["large_url"] = info["url"][:256]


def build_video_activity(track, cfg, thumb=None):
    title, channel = track["title"], track["artist"]
    info = VIDEO_LINKS.get(track)
    channel = video_channel(track, info)          # без канала — серия или сайт, а не «Firefox»
    act = {
        "type": 3,                    # «Смотрит»
        "status_display_type": 2,     # в списке участников — название ролика
        "details": fit(title),
        "state": fit(channel or track.get("app") or "YouTube"),
        "assets": {"large_text": fit(track.get("app") or "YouTube")},
        "instance": False,
    }
    # превью с YouTube → постер тайтла → картинка, которую дал сам сайт (часто кадр или реклама)
    img = ((info or {}).get("thumb") or TITLE_POSTERS.get(track) or thumb
           or (cfg.get("video_image") or "").strip())
    if img:
        act["assets"]["large_image"] = img
    add_video_link(act, info)
    as_watching(act, info, track)
    if cfg.get("badge", "none") == "app" and act["assets"].get("large_image"):
        act["assets"]["small_image"] = app_icon_key(track, cfg, (info or {}).get("url"))
        act["assets"]["small_text"] = fit(act["name"] if act.get("name") != "видео" else track.get("app") or "")
    if not track["playing"]:
        act["state"] = fit("⏸ На паузе · " + (channel or track.get("app") or ""))
    elif track["length"] > 0:
        start = int(time.time()) - track["time"]
        act["timestamps"] = {"start": start * 1000, "end": (start + track["length"]) * 1000}
    elif track.get("elapsed_only"):
        act["timestamps"] = {"start": (int(time.time()) - track["time"]) * 1000}
    q = urllib.parse.quote(f"{channel} {title}".strip())
    if info and info.get("url"):
        act["buttons"] = watch_buttons(info)
    elif track.get("pirate"):                 # фильм/серия: найти его на Кинопоиске, а не на YouTube
        kq = urllib.parse.quote(re.sub(r"\s*\((19|20)\d\d\)", "", title).strip())
        act["buttons"] = [{"label": "🎬 На Кинопоиске", "url": f"https://www.kinopoisk.ru/index.php?kp_query={kq}"}]
    else:
        act["buttons"] = [{"label": "▶ Найти на YouTube",
                           "url": f"https://www.youtube.com/results?search_query={q}"[:512]}]
    return act


# ───────────────────────── VPN из NekoBoxP3R ─────────────────────────
NEKO_STATUS = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "NekoBoxP3R", "status.json")
NEKO_REPO = "https://github.com/SevereClaw/NekoBoxP3R"
NEKO_LOGO = "https://raw.githubusercontent.com/SevereClaw/NekoBoxP3R/main/res/public/nekobox.png"
COUNTRY_RU = {
    "DE": "Германия", "NL": "Нидерланды", "FI": "Финляндия", "SE": "Швеция", "NO": "Норвегия", "DK": "Дания",
    "FR": "Франция", "IT": "Италия", "ES": "Испания", "PT": "Португалия", "GB": "Великобритания", "IE": "Ирландия",
    "BE": "Бельгия", "LU": "Люксембург", "CH": "Швейцария", "AT": "Австрия", "PL": "Польша", "CZ": "Чехия",
    "HU": "Венгрия", "RO": "Румыния", "BG": "Болгария", "LT": "Литва", "LV": "Латвия", "EE": "Эстония",
    "UA": "Украина", "MD": "Молдова", "RU": "Россия", "KZ": "Казахстан", "TR": "Турция", "AM": "Армения",
    "GE": "Грузия", "AE": "ОАЭ", "IL": "Израиль", "US": "США", "CA": "Канада", "JP": "Япония", "KR": "Корея",
    "SG": "Сингапур", "HK": "Гонконг", "IN": "Индия", "AU": "Австралия", "BR": "Бразилия", "RS": "Сербия",
    "GR": "Греция", "CY": "Кипр", "IS": "Исландия", "SK": "Словакия", "SI": "Словения", "HR": "Хорватия",
}
VPN_MODES = {"vpn": "VPN для всех программ", "proxy": "браузер и программы", "port": "локальный порт"}


def flag_emoji(code):
    code = (code or "").upper()
    if len(code) != 2 or not code.isalpha():
        return "🌐"
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in code)


def read_neko_status():
    """Состояние из NekoBoxP3R (файл обновляется раз в 30 с и при каждом подключении)."""
    try:
        with open(NEKO_STATUS, encoding="utf-8") as f:
            st = json.load(f)
    except Exception:
        return None
    if not st.get("connected"):
        return None
    if time.time() - float(st.get("updated") or 0) > 100:      # NekoBoxP3R закрыт или завис
        return None
    return st


def human_size(n):
    """1536 → «1,5 КБ» — объём трафика по-русски."""
    n = float(n or 0)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if n < 1024 or unit == "ТБ":
            txt = f"{n:.0f}" if unit == "Б" or n >= 100 else f"{n:.1f}".rstrip("0").rstrip(".")
            return txt.replace(".", ",") + " " + unit
        n /= 1024
    return ""


def vpn_stats_line(st):
    """«📶 85 мс · ↓ 1,2 ГБ ↑ 80 МБ» — пинг и трафик за это подключение (новый NekoBoxP3R)."""
    parts = []
    ping = st.get("ping")
    if isinstance(ping, (int, float)) and ping > 0:
        parts.append(f"📶 {int(ping)} мс")
    elif isinstance(ping, (int, float)) and ping < 0:
        parts.append("📶 нет ответа")
    if "down" in st or "up" in st:
        parts.append(f"↓ {human_size(st.get('down'))} ↑ {human_size(st.get('up'))}")
    return " · ".join(parts)


def build_vpn_activity(st, cfg):
    code = (st.get("country") or "").upper()
    cname = COUNTRY_RU.get(code, st.get("country_name") or code or "VPN")
    mode = VPN_MODES.get(st.get("mode"), "")
    repo = (st.get("repo") or NEKO_REPO)[:256]
    server = st.get("server") if cfg.get("vpn_show_server", True) else ""
    stats = vpn_stats_line(st) if cfg.get("vpn_stats", True) else ""
    if stats:
        details = f"🛡 {flag_emoji(code)} {cname}" + (f" · {server}" if server else "")
        state = stats
    else:                                   # старый NekoBoxP3R (без пинга и трафика) — как раньше
        details = f"🛡 VPN · {flag_emoji(code)} {cname}"
        state = " · ".join(x for x in (server, mode) if x) or "NekoBoxP3R"
    flag = f"https://flagcdn.com/w160/{code.lower()}.png" if len(code) == 2 and code.isalpha() else None
    act = {
        # У Discord для программ есть только «Играет / Слушает / Смотрит / Соревнуется».
        # «Играет» спорит с настоящей игрой за место в статусе, поэтому VPN — отдельным видом.
        "type": 5 if cfg.get("vpn_not_game", True) else 0,
        "name": "NekoBoxP3R",
        "details": fit(details),
        "state": fit(state),
        "details_url": repo,
        "state_url": repo,
        "assets": {
            # большая картинка — значок NekoBoxP3R, флаг страны — маленьким кружком в углу
            "large_image": NEKO_LOGO,
            "large_text": fit("NekoBoxP3R " + str(st.get("version") or "") + (f" · {mode}" if mode else "")),
            "large_url": repo,
        },
        "buttons": [{"label": "🛡 NekoBoxP3R на GitHub", "url": repo}],
        "instance": False,
    }
    if flag:
        act["assets"]["small_image"] = flag
        act["assets"]["small_text"] = fit(cname)
    since = int(st.get("since") or 0)
    if since > 0:
        act["timestamps"] = {"start": since * 1000}       # Discord сам считает «прошло 00:42:13»
    return act


# ───────────────────────── история прослушиваний ─────────────────────────
DB_PATH = os.path.join(CFG_DIR, "history.db")


def needed_seconds(length):
    """Правило Last.fm: трек засчитан, если прослушана половина или 4 минуты."""
    if length and length >= 30:
        return min(length / 2, 240)
    return 30


class History:
    def __init__(self, path=DB_PATH):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("""CREATE TABLE IF NOT EXISTS plays(
            id INTEGER PRIMARY KEY, ts INTEGER, artist TEXT, title TEXT, album TEXT, app TEXT,
            seconds INTEGER, length INTEGER, akey TEXT, tkey TEXT, lastfm INTEGER DEFAULT -1)""")
        self.db.execute("CREATE INDEX IF NOT EXISTS plays_ts ON plays(ts)")
        self.db.execute("CREATE INDEX IF NOT EXISTS plays_track ON plays(akey, tkey)")   # для {plays}
        try:                        # kind="video" — фильм или серия, а не песня (не в итоги музыки)
            self.db.execute("ALTER TABLE plays ADD COLUMN kind TEXT DEFAULT ''")
        except sqlite3.OperationalError:
            pass                    # уже есть
        self.db.execute("""CREATE TABLE IF NOT EXISTS episodes(
            id INTEGER PRIMARY KEY, ts INTEGER, anime TEXT, episode TEXT, site TEXT, seconds INTEGER,
            akey TEXT)""")
        self.db.execute("CREATE INDEX IF NOT EXISTS episodes_ts ON episodes(ts)")
        self.db.commit()

    def add(self, track, seconds, ts, lastfm_state, kind=""):
        artist, title = track["artist"].strip(), track["title"].strip()
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO plays(ts, artist, title, album, app, seconds, length, akey, tkey, lastfm, kind)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (int(ts), artist, title, track.get("album", ""), track.get("app", ""), int(seconds),
                 int(track.get("length") or 0), artist.casefold(), title.casefold(), lastfm_state, kind))
            self.db.commit()
            return cur.lastrowid

    def add_episode(self, anime, episode, site, seconds, ts):
        anime = anime.strip()
        with self.lock:
            self.db.execute("INSERT INTO episodes(ts, anime, episode, site, seconds, akey) VALUES (?,?,?,?,?,?)",
                            (int(ts), anime, str(episode).strip(), site or "", int(seconds), anime.casefold()))
            self.db.commit()

    def anime_stats(self, since, until=None):
        """(сколько разных серий, [(аниме, серий)] — больше всего первым). Пересмотр не в счёт."""
        w, a = self._until(until)
        n = self._q("SELECT COUNT(DISTINCT akey || '|' || episode) FROM episodes WHERE ts>=?" + w, (since, *a))
        top = self._q("SELECT MAX(anime), COUNT(DISTINCT episode) FROM episodes WHERE ts>=?" + w +
                      " GROUP BY akey ORDER BY 2 DESC, MAX(ts) DESC", (since, *a))
        return n[0][0], top

    def _q(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    @staticmethod
    def _until(until, music=False):
        w, a = (" AND ts<?", (int(until),)) if until else ("", ())
        return (w + " AND kind<>'video'", a) if music else (w, a)    # music — без фильмов и серий

    def totals(self, since, until=None, music=False):
        w, a = self._until(until, music)
        r = self._q("SELECT COUNT(*), COALESCE(SUM(seconds),0), COUNT(DISTINCT NULLIF(akey,''))"
                    " FROM plays WHERE ts>=?" + w, (since, *a))
        return r[0]

    def top_artists(self, since, n=5, until=None, music=False):
        w, a = self._until(until, music)
        return self._q("SELECT MAX(artist), COUNT(*) FROM plays WHERE ts>=? AND akey<>''" + w +
                       " GROUP BY akey ORDER BY 2 DESC, MAX(ts) DESC LIMIT ?", (since, *a, n))

    def top_tracks(self, since, n=5, until=None, music=False):
        w, a = self._until(until, music)
        return self._q("SELECT MAX(artist), MAX(title), COUNT(*) FROM plays WHERE ts>=?" + w +
                       " GROUP BY akey, tkey ORDER BY 3 DESC, MAX(ts) DESC LIMIT ?", (since, *a, n))

    def count(self, artist, title):
        """Сколько раз этот трек уже засчитан."""
        r = self._q("SELECT COUNT(*) FROM plays WHERE akey=? AND tkey=?",
                    ((artist or "").strip().casefold(), (title or "").strip().casefold()))
        return r[0][0]

    def recent(self, n=5):
        """Последние засчитанные треки: (когда, исполнитель, название)."""
        return self._q("SELECT ts, artist, title FROM plays ORDER BY ts DESC, id DESC LIMIT ?", (n,))

    def pending_lastfm(self, n=50):
        return self._q("SELECT id, ts, artist, title, album, length FROM plays"
                       " WHERE lastfm=0 ORDER BY ts LIMIT ?", (n,))

    def mark_lastfm(self, ids, state):
        with self.lock:
            self.db.executemany("UPDATE plays SET lastfm=? WHERE id=?", [(state, i) for i in ids])
            self.db.commit()

    def export_csv(self, path):
        rows = self._q("SELECT ts, artist, title, album, app, seconds FROM plays ORDER BY ts")
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["Дата", "Исполнитель", "Трек", "Альбом", "Приложение", "Слушал, сек"])
            for ts, *rest in rows:
                w.writerow([time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)), *rest])
        return len(rows)


def day_start(now=None):
    """Полночь сегодняшнего дня (местное время) — для периода «Сегодня»."""
    d = dt.date.fromtimestamp(now if now is not None else time.time())
    return int(time.mktime(d.timetuple()))


def last_week(now=None):
    """Прошлая неделя (пн 00:00 — пн 00:00) и её «имя» — дата понедельника."""
    d = dt.date.fromtimestamp(now if now is not None else time.time())
    monday = d - dt.timedelta(days=d.weekday())
    start = monday - dt.timedelta(days=7)
    return int(time.mktime(start.timetuple())), int(time.mktime(monday.timetuple())), start.isoformat()


def week_digest(history, now=None):
    """«Итоги недели: 14 ч 20 мин музыки, 210 треков. Чаще всего — Кино (35). Аниме: 12 серий,
    больше всего — ДжоДжо (8)». None — за неделю почти ничего."""
    since, until, _ = last_week(now)
    count, secs, _artists = history.totals(since, until, music=True)
    text = ""
    if count >= 3:
        h, m = divmod(int(secs) // 60, 60)
        dur = f"{h} ч {m} мин" if h else f"{m} мин"
        text = f"Итоги недели: {dur} музыки, {count} {plural(count, 'трек', 'трека', 'треков')}."
        top = history.top_artists(since, 1, until, music=True)
        if top and top[0][0]:
            text += f" Чаще всего — {top[0][0]} ({top[0][1]})."
        tracks = history.top_tracks(since, 1, until, music=True)
        if tracks and tracks[0][2] > 1:
            a, t, n = tracks[0]
            text += f" Трек недели: {(a + ' — ') if a else ''}{t}."
    eps, top = history.anime_stats(since, until)
    if eps:
        n = f"{eps} {plural(eps, 'серия', 'серии', 'серий')}"
        anime = (f" — {top[0][0]}." if len(top) == 1 else
                 f", больше всего — {top[0][0]} ({top[0][1]}).")
        text += f" Аниме: {n}{anime}" if text else f"Итоги недели: {n} аниме{anime}"
    return text or None


def when_text(ts, now=None):
    """Время прослушивания для списка «Недавно»: «14:32», «вчера 23:10», «12.12 18:00»."""
    today = day_start(now)
    hm = time.strftime("%H:%M", time.localtime(ts))
    if ts >= today:
        return hm
    if ts >= today - 86400:
        return "вчера " + hm
    return time.strftime("%d.%m ", time.localtime(ts)) + hm


# ───────────────────────── Last.fm ─────────────────────────
class LastFMError(Exception):
    def __init__(self, message, code=0):
        super().__init__(message)
        self.code = code


def lastfm_call(key, secret, method, params=None, sk=None, post=True):
    p = {k: str(v) for k, v in (params or {}).items() if v not in (None, "")}
    p.update(method=method, api_key=key)
    if sk:
        p["sk"] = sk
    sig = "".join(f"{k}{p[k]}" for k in sorted(p)) + secret
    p["api_sig"] = hashlib.md5(sig.encode("utf-8")).hexdigest()
    p["format"] = "json"
    url = "https://ws.audioscrobbler.com/2.0/"
    data = urllib.parse.urlencode(p).encode("utf-8")
    req = urllib.request.Request(url, data=data) if post else urllib.request.Request(url + "?" + data.decode())
    req.add_header("User-Agent", "MusicDiscord/1.0")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            res = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            res = json.loads(e.read().decode("utf-8"))
        except Exception:
            raise LastFMError(f"HTTP {e.code}")
    if "error" in res:
        raise LastFMError(res.get("message", "ошибка Last.fm"), res["error"])
    return res


class LastFM:
    """Скробблинг в фоне. Неотправленное копится в истории и уходит при первой возможности."""
    def __init__(self, cfg, history):
        self.cfg, self.history = cfg, history
        self.jobs = queue.Queue()
        self.last_error = ""
        threading.Thread(target=self._loop, daemon=True).start()

    def enabled(self):
        c = self.cfg
        return bool(c.get("lastfm_on") and c.get("lastfm_key") and c.get("lastfm_secret")
                    and c.get("lastfm_session"))

    def _call(self, method, params):
        c = self.cfg
        return lastfm_call(c["lastfm_key"], c["lastfm_secret"], method, params, c["lastfm_session"])

    def _loop(self):
        while True:
            try:
                job = self.jobs.get(timeout=60)
            except queue.Empty:
                job = ("flush",)
            if not self.enabled() or not self.history:
                continue
            try:
                if job[0] == "now":
                    t = job[1]
                    self._call("track.updateNowPlaying", {
                        "artist": t["artist"], "track": t["title"], "album": t.get("album"),
                        "duration": t.get("length") or None})
                else:
                    self._flush()
                self.last_error = ""
            except LastFMError as e:
                self.last_error = str(e)
                if e.code == 9:                       # сессия больше не действует
                    self.cfg["lastfm_session"] = ""
            except Exception as e:
                self.last_error = str(e)              # нет сети — попробуем позже

    def _flush(self):
        while True:
            rows = self.history.pending_lastfm(50)
            if not rows:
                return
            good = [r for r in rows if r[2] and r[3]]
            bad = [r[0] for r in rows if not (r[2] and r[3])]
            if bad:
                self.history.mark_lastfm(bad, -1)     # без исполнителя Last.fm не примет
            if not good:
                continue
            params = {}
            for i, (_, ts, artist, title, album, length) in enumerate(good):
                params[f"artist[{i}]"], params[f"track[{i}]"] = artist, title
                params[f"timestamp[{i}]"] = ts
                if album:
                    params[f"album[{i}]"] = album
                if length:
                    params[f"duration[{i}]"] = length
            self._call("track.scrobble", params)
            self.history.mark_lastfm([r[0] for r in good], 1)

    def now_playing(self, track):
        if self.enabled() and track.get("artist") and not track.get("pirate"):
            self.jobs.put(("now", dict(track)))

    def flush(self):
        self.jobs.put(("flush",))


# ───────────────────────── глобальная горячая клавиша ─────────────────────────
MODS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}


def parse_hotkey(text):
    mods, vk = 0, None
    for part in [p.strip().lower() for p in text.split("+") if p.strip()]:
        if part in MODS:
            mods |= MODS[part]
        elif re.fullmatch(r"f([1-9]|1[0-2])", part):
            vk = 0x6F + int(part[1:])
        elif len(part) == 1 and (part.isascii() and part.isalnum()):
            vk = ord(part.upper())
        else:
            raise ValueError(f"Непонятная клавиша «{part}» — нужна латинская буква, цифра или F1–F12")
    if vk is None or not mods:
        raise ValueError("Нужно сочетание, например Ctrl+Alt+H")
    return mods, vk


class Hotkey(threading.Thread):
    def __init__(self, combo, on_press):
        super().__init__(daemon=True)
        self.combo, self.on_press = combo, on_press
        self.tid = None
        self.result = queue.Queue()

    def run(self):
        self.tid = kernel32.GetCurrentThreadId()
        try:
            mods, vk = parse_hotkey(self.combo)
        except ValueError as e:
            self.result.put(str(e))
            return
        if not user32.RegisterHotKey(None, 1, mods | 0x4000, vk):
            self.result.put("Это сочетание уже занято другой программой")
            return
        self.result.put(None)
        msg = ctypes.wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:          # WM_HOTKEY
                self.on_press()
        user32.UnregisterHotKey(None, 1)

    def stop(self):
        if self.tid:
            user32.PostThreadMessageW(self.tid, 0x0012, 0, 0)   # WM_QUIT


# ───────────────────────── рабочий поток ─────────────────────────
def pause_limit(cfg):
    """Через сколько секунд паузы убирать статус (0 — никогда)."""
    try:
        return max(0.0, float(cfg.get("pause_hide_min", 10) or 0)) * 60
    except (TypeError, ValueError):
        return 0.0


class Worker(threading.Thread):
    def __init__(self, cfg, out_q, history=None, lastfm=None):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.q = out_q
        self.history = history
        self.lastfm = lastfm
        self.play = None               # текущее прослушивание для истории
        self.ep_play = None            # текущая серия аниме — для итогов недели
        self.stop_ev = threading.Event()
        self.hidden = False            # режим «невидимки»
        self.hidden_until = 0          # невидимка на время: до какого момента (time.time), 0 — пока не выключат
        self.pause_key, self.pause_since = None, 0.0     # что стоит на паузе и с какого момента
        self.plays_cache = (None, "")  # {plays}: считается один раз за прослушивание
        self.cover_url = ""            # обложка, которая сейчас в Discord (для окна программы)
        self.ipc = None
        self.shown = False
        self.last_key = None
        self.last_start = None
        self.path_cache = (None, "")
        self.lyrics = Lyrics()
        self.mp3p_lyrics = Mp3pLyrics()
        self.lyr_page = None         # какие строки текста сейчас в статусе (см. lyric_now)
        self.pending_key, self.pending_since = None, 0.0   # защита от пролистывания
        self.last_set, self.last_lyric = 0.0, None
        self.wake_at = None          # когда проснуться к следующей строке текста
        self.last_src = None
        self.sessions = []
        self.seen_playing = {}       # вкладки браузера, которые реально играли (ключ → когда)
        # вторая карточка — «Смотрит» (режим «обе карточки»)
        self.vipc, self.v_key, self.v_start, self.v_shown = None, None, None, False
        self.v_note, self.v_cover = "", ""
        # третья карточка — VPN из NekoBoxP3R
        self.nipc, self.n_key, self.n_shown, self.n_note, self.n_pid = None, None, False, "", None

    def status(self, state, text, track=None):
        self.q.put({"state": state, "text": text, "track": track, "sessions": self.sessions})

    def read_vlc(self):
        try:
            st = vlc_http(self.cfg["vlc_port"], self.cfg["vlc_password"], "status.json")
        except Exception:
            return vlc_window_title(), False
        track = parse_http(st)
        if track:
            ident = (track["filename"], track["title"], track["artist"])
            if self.path_cache[0] != ident:
                try:
                    path = vlc_current_path(self.cfg["vlc_port"], self.cfg["vlc_password"])
                except Exception:
                    path = ""
                self.path_cache = (ident, path)
            track["path"] = self.path_cache[1]
        return track, True

    def run(self):
        if HAS_SMTC:
            try:
                ctypes.windll.combase.RoInitialize(1)   # WinRT в этом потоке (MTA)
            except Exception:
                pass
        while not self.stop_ev.is_set():
            try:
                self.tick()
            except Exception as e:
                if self.ipc:
                    self.ipc.close()
                self.ipc, self.shown, self.last_key = None, False, None
                self.status("error", f"{e} — повтор через 5 с")
                self.stop_ev.wait(5)
                continue
            self.nap()
        self.clear()

    def lyric_now(self, track, lines, p):
        """Строки текста для статуса на секунде p (см. lyric_page) и через сколько секунд их сменить.
        Показанные строки держатся, пока не началась строка, которую они не покрывают."""
        tkey = (track["src"], track["title"], track["artist"])
        pg = self.lyr_page
        if pg and pg["key"] == tkey and pg["from"] - 1.5 <= p:          # назад не перематывали
            until = next_line_at(lines, pg["last"])
            if until is None or p < until:
                return pg, (until - p if until is not None else None)
        measure = (lambda w: len(romaji(w))) if self.cfg.get("romaji", True) else len
        text, last = lyric_page(lines, p, measure=measure)
        until = next_line_at(lines, last)
        return {"key": tkey, "from": p, "last": last, "text": text}, (until - p if until is not None else None)

    def nap(self):
        """Пауза между проверками (до 1,5 с). Просыпаемся раньше, если MP3 Плеер
        записал новую строку текста или подошло время следующей строки."""
        end = time.monotonic() + 1.5
        if self.wake_at:
            end = min(end, self.wake_at)
        try:
            m0 = os.stat(MP3P_PATH).st_mtime_ns
        except OSError:
            m0 = None
        while not self.stop_ev.is_set():
            left = end - time.monotonic()
            if left <= 0:
                return
            self.stop_ev.wait(min(0.1, left))
            if m0 is not None:
                try:
                    if os.stat(MP3P_PATH).st_mtime_ns != m0:
                        return
                except OSError:
                    return

    def hide_activity(self):
        if self.ipc and self.shown:
            self.ipc.set_activity(None)
        self.shown, self.last_key = False, None

    def collect(self):
        """Все источники, где сейчас что-то играет или стоит на паузе."""
        mode = self.cfg.get("source_mode", "auto")
        cands, http_ok = [], False
        if mode in ("auto", "vlc"):
            vt, http_ok = self.read_vlc()
            if vt:
                cands.append(vt)
        mp3 = read_mp3player() if mode in ("auto", "system") else None
        if mp3:
            cands.append(mp3)
        if mode in ("auto", "system"):
            have_vlc = any(c["src"] == "vlc" for c in cands)
            for t in smtc_sessions():
                if have_vlc and t["app"] == "VLC":      # VLC 4 виден и там, и там
                    continue
                # MP3 Плеер виден и в медиасессиях Windows — берём только прямой канал
                if mp3 and ("mp3player" in t["src"].lower() or _same_song(t, mp3)):
                    continue
                cands.append(t)
        ignore = [a.strip().lower() for a in self.cfg.get("ignore_apps", []) if a.strip()]
        cands = [c for c in cands
                 if not any(i in c["app"].lower() or i in c["src"].lower() for i in ignore)]
        return cands, http_ok

    def drop_unplayed(self, cands):
        """Вкладка браузера, где ролик только открыт (не запускали, автоплей заблокирован),
        видна в медиасессиях Windows «на паузе». Такую не показываем: на паузе берём
        только то, что при нас хоть раз играло."""
        now = time.monotonic()
        out = []
        for c in cands:
            if c.get("via") != "smtc" or c.get("app") not in BROWSERS:
                out.append(c)
                continue
            key = (c["src"], (c.get("title") or "").casefold())
            if c["playing"]:
                self.seen_playing[key] = now
                out.append(c)
            elif key in self.seen_playing:
                self.seen_playing[key] = now
                out.append(c)
        if len(self.seen_playing) > 300:
            old = sorted(self.seen_playing, key=self.seen_playing.get)[:150]
            for k in old:
                del self.seen_playing[k]
        return out

    def pick(self, cands):
        """Что показывать: то, что играет; при равенстве — то, что уже было в статусе."""
        def rank(c):
            r = 100 if c["playing"] else 0
            if c["src"] == self.last_src:
                r += 50
            if c.get("via") in ("http", "mp3player"):     # точные данные — приоритет
                r += 20
            if c.get("via") == "title":            # по заголовку окна паузу не видно
                r -= 60
            if c.get("current"):
                r += 10
            return r
        return max(cands, key=rank) if cands else None

    def account(self, track):
        """Считает, сколько реально послушано, и записывает трек в историю."""
        now = time.monotonic()
        key = (track["src"], track["artist"].casefold(), track["title"].casefold()) if track else None
        p = self.play
        restarted = (p and key == p["key"] and track["length"] > 0
                     and track["time"] + 10 < p["pos"])          # тот же трек пошёл заново
        if not p or key != p["key"] or restarted:
            self.play = None
            if track:
                self.play = {"key": key, "pos": track["time"], "last": now, "listened": 0.0,
                             "logged": False, "started": time.time()}
                if track["playing"] and self.lastfm:
                    self.lastfm.now_playing(track)
            return
        step = now - p["last"]
        p["last"], p["pos"] = now, track["time"]
        if track["playing"] and step < 10:
            p["listened"] += step
        if not p["logged"] and p["listened"] >= needed_seconds(track["length"]):
            p["logged"] = True
            if self.history:
                lf = 0 if (self.lastfm and self.lastfm.enabled() and track["artist"]
                           and not track.get("pirate")) else -1     # фильм/серия — не песня
                self.history.add(track, p["listened"], p["started"], lf,
                                 "video" if TITLE_POSTERS.wanted(track) else "")
                self.q.put({"cmd": "played"})
                if lf == 0:
                    self.lastfm.flush()

    def account_episode(self, track):
        """Серия аниме: посмотрел половину (до 10 минут) — в историю для итогов недели."""
        info = VIDEO_LINKS.get(track) if track else None
        ep = watched_episode(track, info)
        now = time.monotonic()
        e = self.ep_play
        if not ep:                     # пауза (её могут прятать) или вкладка закрыта — не сбрасываем
            return
        if not e or e["ep"] != ep:
            self.ep_play = {"ep": ep, "last": now, "watched": 0.0, "logged": False, "started": time.time()}
            return
        step = now - e["last"]
        e["last"] = now
        if track["playing"] and step < 10:
            e["watched"] += step
        if not e["logged"] and e["watched"] >= episode_needed(track.get("length")):
            e["logged"] = True
            if self.history:
                self.history.add_episode(ep[0], ep[1], site_name(info["url"]), e["watched"], e["started"])
            if not self.hidden:            # невидимка — на сайт тоже не попадает
                try:
                    note_watching(ep[0], ep[1], ANIME_EPISODES.shiki_id(info["url"]))
                except OSError:
                    pass                   # файл занят или диск полон — статус важнее

    def tick(self):
        self.tick_vpn()
        cands, http_ok = self.collect()
        cands = [fill_video_time(c) for c in cands]
        # скрытые сайты — убираем совсем: ни статуса, ни истории, ни Last.fm
        cands = [c for c in cands if not is_hidden_site(c, self.cfg)]
        cands = self.drop_unplayed(cands)
        if not self.cfg.get("show_paused"):
            cands = [c for c in cands if c["playing"]]
        self.sessions = [(c["app"], c["artist"], c["title"], c["playing"]) for c in cands]

        blacklist = self.cfg.get("blacklist", [])
        visible = [c for c in cands if not is_blacklisted(c, blacklist)]

        # музыка и видео одновременно — что показывать
        multi = self.cfg.get("multi", "auto")
        has_vid = bool((self.cfg.get("client_id_video") or "").strip())
        both = multi == "both" and has_vid
        music = [c for c in visible if not is_video(c)]
        video = [c for c in visible if is_video(c)]
        vid_card = None                      # что показать карточкой «Смотрит»
        if both:
            main, vid_card = music, (self.pick(video) if video else None)
        elif multi == "music":
            main = music or video
        elif multi == "video" and video and has_vid:
            main, vid_card = [], self.pick(video)        # только видео — честное «Смотрит YouTube»
        elif multi == "video":
            main = video or music
        else:
            main = visible
        self.tick_video(vid_card, has_vid and multi in ("both", "video"))
        track = self.pick(main)
        self.account(track)            # в историю — даже в режиме невидимки
        try:                           # серия аниме — в любом режиме карточек
            self.account_episode(vid_card or (self.pick(video) if video else None))
        except Exception:
            self.ep_play = None

        if not track:
            self.hide_activity()
            if self.v_shown:
                # в окне — ролик из карточки «Смотрит», а не пустое «—»
                shown = dict(vid_card, cover_url=self.v_cover) if vid_card else None
                self.status("live", ("Показываю видео" if self.cfg.get("multi") == "video"
                                     else "Музыки нет — показываю видео") + self.v_note + self.n_note, shown)
            elif cands and not main and visible:
                self.status("idle", "Сейчас только видео — его карточка ниже" + (self.v_note + self.n_note))
            elif cands:
                self.status("hidden", "В чёрном списке — не показываю" + self.n_note, self.pick(cands))
            else:
                self.status("idle", "Ничего не играет" + self.n_note)
            return

        if self.hidden:
            self.hide_activity()
            till = (" до " + time.strftime("%H:%M", time.localtime(self.hidden_until))
                    if self.hidden_until else "")
            self.status("hidden", "Невидимка: статус скрыт" + till, track)
            return

        # Долгая пауза: поставил на паузу и ушёл — статус убираем, вернётся, как только заиграет.
        now = time.monotonic()
        if self.long_pause(track, now):
            self.hide_activity()
            mins = int(pause_limit(self.cfg) // 60)
            track["cover_url"] = self.cover_url
            self.status("paused", f"На паузе дольше {mins} мин — убрал из статуса. "
                                  f"Включишь музыку — вернётся" + self.v_note + self.n_note, track)
            return

        # Защита от пролистывания: новый трек ждёт show_delay секунд,
        # а в Discord пока остаётся предыдущий.
        tkey = (track["src"], track["title"], track["artist"])
        if tkey != self.pending_key:
            self.pending_key, self.pending_since = tkey, now
        try:
            delay = max(0.0, float(self.cfg.get("show_delay") or 0))
        except (TypeError, ValueError):
            delay = 0.0
        shown_now = self.last_key[:3] if self.last_key else None
        waited = now - self.pending_since
        if delay and tkey != shown_now and waited < delay:
            left = int(delay - waited + 0.99)
            self.status("wait", f"Новый трек — покажу через {left} с, если не пролистаешь", track)
            return

        if not self.ipc:
            self.ipc = DiscordIPC(self.cfg["client_id"])
            self.ipc.connect()

        lyric, next_in, page = None, None, None
        if self.cfg.get("lyrics", "off") != "off" and track["playing"]:
            if track.get("has_lyrics"):                   # .lrc из MP3 Плеера
                lines = self.mp3p_lyrics.lines(track)
            else:
                lines = self.lyrics.get(track) if track["length"] > 0 else None
            if lines:
                page, next_in = self.lyric_now(track, lines, track.get("ptime", track["time"]) + LYRIC_LEAD)
                lyric = page["text"]
            if track.get("has_lyrics") and lyric is None:
                lyric = ""                                # до первой строки — «♪ ♪ ♪», как в плеере

        track["plays"] = self.plays_for(track)
        file_cover = None
        if self.cfg.get("file_covers", True) and track.get("cover_file"):
            file_cover = FILE_COVERS.url_for(track["cover_file"], track.get("cover_hash"))
        key = (track["src"], track["title"], track["artist"], track["playing"], track["plays"], file_cover,
               bool(file_cover) and image_ok(file_cover), self.cfg.get("cover_rev", 0),
               (bool(VIDEO_LINKS.get(track)), TITLE_POSTERS.get(track),
                video_channel(track, VIDEO_LINKS.get(track)),
                ANIME_EPISODES.link((VIDEO_LINKS.get(track) or {}).get("url"))) if is_video(track) else
               bool(YT_MUSIC.get(track)) if self.cfg.get("ytmusic", True) else None,
               (ANIME_SONGS.get(track) or {}).get("text") if self.cfg.get("anime_songs", True) else None)
        start = int(time.time()) - track["time"]
        seeked = (track["length"] > 0 and self.last_start is not None
                  and abs(start - self.last_start) > 3)
        budget = now - self.last_set >= LYRIC_GAP
        lyric_due = lyric != self.last_lyric and budget
        self.wake_at = None
        if lyric != self.last_lyric and not budget:
            self.wake_at = self.last_set + LYRIC_GAP + 0.02   # проснуться, как только можно
        elif next_in is not None:
            self.wake_at = now + max(0.05, next_in)
        if key != self.last_key or seeked or lyric_due:
            act = build_activity(track, self.cfg, lyric)
            self.ipc.set_activity(act)
            img = (act.get("assets") or {}).get("large_image") or ""
            self.cover_url = img if img.startswith("http") else ""
            self.shown, self.last_key, self.last_start = True, key, start
            self.last_src = track["src"]
            self.last_set, self.last_lyric = now, lyric
            self.lyr_page = page
        elif page and lyric == self.last_lyric:
            self.lyr_page = page                          # тот же текст уже в статусе
        track["cover_url"] = self.cover_url
        note = " · без веб-интерфейса VLC" if track.get("via") == "title" else ""
        if self.last_lyric:
            note += f"\n♪ {self.last_lyric}"
        if is_video(track):
            vi = VIDEO_LINKS.get(track)
            note += (f" · превью и ссылка ✓ ({vi.get('src')})" if vi else
                     " · ищу ссылку на видео…" if (track["title"], track["artist"]) in VIDEO_LINKS.busy else
                     " · ссылку не нашёл" + (f" ({VIDEO_LINKS.status[:40]})" if VIDEO_LINKS.status else ""))
        if COVER_SRC["last"].startswith("своя") and not is_video(track):
            note += f" · обложка: {COVER_SRC['last']} ✓"
        elif COVER_SRC["last"] in ("iTunes", "YouTube Music") and not is_video(track):
            note += f" · обложка: {COVER_SRC['last']} ✓"
        if not is_video(track) and self.cfg.get("ytmusic", True):
            if YT_MUSIC.get(track):
                note += " · ссылка YouTube Music ✓"
            elif YT_MUSIC.pending(track):
                note += " · ищу на YouTube Music…"
            elif YT_MUSIC.status:
                note += f" · YouTube Music: нет связи ({YT_MUSIC.status})"
        elif track.get("cover_file") and self.cfg.get("file_covers", True) and not is_video(track):
            note += " · " + ("превью" if is_video(track) else "обложка из файла") + (
                (" ✓" if image_ok(file_cover) else " ✗ Discord не принял") if file_cover else
                (" — загружаю…" if not FILE_COVERS.last_error
                 else f" — не вышло ({FILE_COVERS.last_error[:40]})"))
        if not is_video(track) and self.cfg.get("anime_songs", True) and track.get("artist"):
            song = ANIME_SONGS.get(track)
            if song:
                note += f" · 🎌 {song['text']}"
            elif ANIME_SONGS.status:
                note += f" · AnimeThemes: {ANIME_SONGS.status[:30]}"
        bs = getattr(self.ipc, "buttons_state", "") if self.ipc else ""
        if bs == "ok":
            note += " · кнопки ✓ (видят друзья, не ты)"
        elif bs == "rejected":
            note += " · кнопки Discord не принял"
        note += self.v_note + self.n_note
        self.status("live" if track["playing"] else "paused",
                    ("В эфире" if track["playing"] else "На паузе") + f" · {track['app']}" + note,
                    track)

    def long_pause(self, track, now):
        """Трек стоит на паузе дольше, чем разрешено в настройках (pause_hide_min)."""
        if track["playing"]:
            self.pause_key = None
            return False
        pkey = (track["src"], track["title"], track["artist"])
        if pkey != self.pause_key:
            self.pause_key, self.pause_since = pkey, now
        limit = pause_limit(self.cfg)
        return bool(limit) and now - self.pause_since >= limit

    def plays_for(self, track):
        """{plays} — «впервые» / «в 5-й раз». Считается один раз за прослушивание:
        иначе посреди трека, когда он засчитается в историю, число прыгнет."""
        if not self.history or not track.get("title"):
            return ""
        p = self.play or {}
        ck = (p.get("key"), p.get("started"))
        if self.plays_cache[0] != ck:
            try:
                n = self.history.count(track["artist"], track["title"]) + (0 if p.get("logged") else 1)
            except Exception:
                n = 0
            self.plays_cache = (ck, plays_text(n))
        return self.plays_cache[1]

    def tick_vpn(self):
        """Карточка «VPN» через третье приложение Discord; данные — из NekoBoxP3R."""
        cid = (self.cfg.get("client_id_vpn") or "").strip()
        st = read_neko_status() if self.cfg.get("vpn_card", True) and cid and not self.hidden else None
        try:
            if st is None:
                if self.nipc and self.n_shown:
                    self.nipc.set_activity(None)
                self.n_shown, self.n_key = False, None
                if self.nipc and (not cid or not self.cfg.get("vpn_card", True)):
                    self.nipc.close()
                    self.nipc = None
                self.n_note = ("" if not cid or not self.cfg.get("vpn_card", True) else
                               "\n🛡 VPN: скрыт (невидимка)" if self.hidden else "\n🛡 VPN: не подключён")
                return
            pid = int(st.get("pid") or 0) or None
            if self.nipc and pid != self.n_pid:          # NekoBoxP3R перезапустился — новое подключение
                self.nipc.close()
                self.nipc = None
            if not self.nipc:
                # карточка привязана к процессу NekoBoxP3R: закрыл VPN — Discord сам её убрал
                self.nipc = DiscordIPC(cid, pid=pid or os.getpid() + 2)
                self.nipc.connect()
                self.n_pid, self.n_key = pid, None
            key = (st.get("country"), st.get("server"), st.get("mode"), st.get("since"),
                   self.cfg.get("vpn_show_server", True), self.cfg.get("vpn_stats", True),
                   vpn_stats_line(st))
            if key != self.n_key:
                self.nipc.set_activity(build_vpn_activity(st, self.cfg))
                self.n_key, self.n_shown = key, True
            code = (st.get("country") or "").upper()
            self.n_note = f"\n🛡 VPN: {COUNTRY_RU.get(code, code)} · {st.get('server', '')[:30]}"
        except Exception as e:
            if self.nipc:
                self.nipc.close()
            self.nipc, self.n_key, self.n_shown = None, None, False
            self.n_note = f"\n🛡 VPN-карточка: {e}"[:90]

    def tick_video(self, track, enabled):
        """Карточка «Смотрит …» через второе приложение Discord."""
        try:
            if not enabled or track is None or self.hidden:
                if self.vipc and self.v_shown:
                    self.vipc.set_activity(None)
                self.v_shown, self.v_key = False, None
                if not enabled and self.vipc:
                    self.vipc.close()
                    self.vipc = None
                self.v_note = ""
                return
            if not self.vipc:
                ppid = os.getppid() if hasattr(os, "getppid") else 0
                self.vipc = DiscordIPC(self.cfg["client_id_video"].strip(),
                                       pid=ppid if ppid and ppid != os.getpid() else os.getpid() + 1)
                self.vipc.connect()
            thumb = None
            if track.get("cover_file"):
                thumb = FILE_COVERS.url_for(track["cover_file"])
            start = int(time.time()) - track["time"]
            vinfo = VIDEO_LINKS.get(track)
            key = (track["src"], track["title"], track["artist"], track["playing"], thumb, bool(vinfo),
                   TITLE_POSTERS.get(track), video_channel(track, vinfo),     # серия сменилась — обновить
                   ANIME_EPISODES.link((vinfo or {}).get("url")))
            seeked = track["length"] > 0 and self.v_start is not None and abs(start - self.v_start) > 3
            if key != self.v_key or seeked:
                act = build_video_activity(track, self.cfg, thumb)
                self.vipc.set_activity(act)
                self.v_key, self.v_start, self.v_shown = key, start, True
                img = (act.get("assets") or {}).get("large_image") or ""
                self.v_cover = img if img.startswith("http") else ""
            if vinfo:
                pv = f"превью и ссылка ✓ ({vinfo.get('src')})"
            elif track["title"] in {k[0] for k in VIDEO_LINKS.busy}:
                pv = "ищу ссылку на видео…"
            elif thumb:
                pv = "превью ✓"
            elif track.get("cover_file"):
                pv = "превью: загружаю…" if not FILE_COVERS.last_error else f"превью: {FILE_COVERS.last_error[:40]}"
            else:
                pv = "превью: " + (THUMB_STATUS["error"][:50] or "нет")
            ep = ANIME_EPISODES.note((vinfo or {}).get("url"))
            self.v_note = f"\n👁 Смотрит: {track['title'][:36]} · {pv}" + (f" · {ep}" if ep else "")
        except Exception as e:
            if self.vipc:
                self.vipc.close()
            self.vipc, self.v_key, self.v_shown = None, None, False
            self.v_note = f"\n👁 Видео-карточка: {e}"[:90]

    def clear(self):
        try:
            self.hide_activity()
        except Exception:
            pass
        try:
            self.tick_video(None, False)
        except Exception:
            pass
        try:
            if self.nipc and self.n_shown:
                self.nipc.set_activity(None)
            if self.nipc:
                self.nipc.close()
        except Exception:
            pass
        if self.ipc:
            self.ipc.close()

    def stop(self):
        self.stop_ev.set()


# ───────────────────────── автозапуск ─────────────────────────
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# сюда Windows пишет, выключен ли пункт в «Диспетчер задач → Автозагрузка» (02 — вкл, 03 — выкл)
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
RUN_NAME = "VLCDiscord"


def autostart_cmd():
    # --autostart: подождать, пока Windows догрузит панель задач (иначе значка в трее нет)
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized --autostart'
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    return f'"{pyw}" "{os.path.abspath(__file__)}" --minimized --autostart'


def _approve(enabled):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY) as k:
        winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_BINARY, bytes([2 if enabled else 3]) + bytes(11))


def set_autostart(on):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, autostart_cmd())
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except FileNotFoundError:
                pass
    try:
        _approve(on)          # галочка в программе включает и пункт в «Автозагрузке» Windows
    except OSError:
        pass


def autostart_state():
    """(команда в реестре или None, выключено ли в «Автозагрузке» Windows)."""
    import winreg
    cmd, disabled = None, False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            cmd = winreg.QueryValueEx(k, RUN_NAME)[0]
    except OSError:
        pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY) as k:
            data = winreg.QueryValueEx(k, RUN_NAME)[0]
            disabled = bool(data) and data[0] % 2 == 1      # нечётный первый байт — выключено
    except OSError:
        pass
    return cmd, disabled


def sync_autostart(cfg):
    """При каждом запуске: путь в реестре — к этому exe (его могли перенести или переименовать).
    Возвращает подсказку для строки статуса или пустую строку."""
    if sys.platform != "win32":
        return ""
    try:
        if not cfg.get("autostart_fixed_v2") and cfg.get("autostart"):
            set_autostart(True)                 # починка старых установок: путь, флаг Windows, задержка
            cfg["autostart_fixed_v2"] = True
            save_cfg(cfg)
            return ""
        cfg.setdefault("autostart_fixed_v2", True)
        cmd, disabled = autostart_state()
        if not cfg.get("autostart"):
            return ""
        if disabled:
            cfg["autostart"] = False
            save_cfg(cfg)
            return "Автозапуск был выключен в «Автозагрузке» Windows — включи галочку снова, если нужен"
        if cmd != autostart_cmd():
            set_autostart(True)
    except Exception as e:
        return f"Автозапуск: {e}"[:80]
    return ""


# ───────────────────────── оформление ─────────────────────────
# Ночная синева в духе Persona 3 Reload: глубокий синий фон, карточки, голубой акцент, бабочка.
C = {
    "bg": "#070b18", "panel": "#0e1529", "panel2": "#172039", "line": "#253152",
    "cream": "#eaf0ff", "muted": "#8590b2", "blue": "#3fb6ff", "glow": "#a5d8ff",
    "red": "#2f6bff", "gold": "#7ab8ff",            # red — главный акцент (кнопки, выбранное), gold — заголовки
    "accent": "#2f6bff", "accent_h": "#4a82ff", "input": "#0a1022", "hover": "#202b4a",
    "ok": "#35d39a", "warn": "#f2b33d", "err": "#ff5c75", "violet": "#8b7cff",
}
CAPTION = "#0f1b3d"                   # полоса заголовка окна — начало градиента шапки, без шва


def _colorref(hexcolor):
    r, g, b = int(hexcolor[1:3], 16), int(hexcolor[3:5], 16), int(hexcolor[5:7], 16)
    return r | (g << 8) | (b << 16)                  # Windows хранит цвет как 0x00BBGGRR


def style_titlebar(win):
    """Заголовок окна Windows — в цветах оформления. Windows 11: свой цвет полосы, текста и рамки;
    Windows 10: хотя бы тёмный заголовок. На других системах — ничего."""
    if os.name != "nt":
        return

    def apply(ev=None):
        if ev is not None and ev.widget is not win:  # «показан» приходит и от каждого элемента внутри
            return
        try:
            if ev is None:
                win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
            dwm = ctypes.windll.dwmapi

            def put(attr, value):
                v = ctypes.c_int(value)
                return dwm.DwmSetWindowAttribute(ctypes.wintypes.HWND(hwnd), attr, ctypes.byref(v),
                                                 ctypes.sizeof(v))
            if put(20, 1) != 0:                      # тёмный режим (Windows 10 20H1+ / 11)
                put(19, 1)                           # то же на старых Windows 10
            put(35, _colorref(CAPTION))              # цвет полосы — только Windows 11
            put(36, _colorref(C["cream"]))           # цвет текста
            put(34, _colorref(C["line"]))            # рамка окна
        except Exception:
            pass

    apply()
    win.bind("<Map>", apply, add="+")               # окно пересоздаётся при показе из трея


SERIF = "Segoe UI Semibold"          # заголовки (раньше — Palatino)
SANS = "Segoe UI"


def resource(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def rounded_rect(cv, x0, y0, x1, y1, r, **kw):
    """Скруглённый прямоугольник на холсте (сглаженный многоугольник)."""
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
           x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return cv.create_polygon(pts, smooth=True, **kw)


def draw_butterfly(cv, cx, cy, s=1.0, fill=None, outline=None):
    fill, outline = fill or C["blue"], outline or C["glow"]
    def P(pts):
        return [v for x, y in pts for v in (cx + x * s, cy + y * s)]
    up = [(0, 0), (-6, -14), (-20, -22), (-28, -14), (-24, -3), (-10, 1)]
    lo = [(0, 2), (-14, 4), (-19, 13), (-12, 20), (-4, 13)]
    for wing in (up, lo):
        cv.create_polygon(P(wing), fill=fill, outline=outline, smooth=True, width=1)
        cv.create_polygon(P([(-x, y) for x, y in wing]), fill=fill, outline=outline,
                          smooth=True, width=1)
    cv.create_line(*P([(0, -8), (0, 14)]), fill=C["cream"], width=max(1, int(2 * s)))
    cv.create_line(*P([(0, -8), (-5, -17)]), fill=C["glow"])
    cv.create_line(*P([(0, -8), (5, -17)]), fill=C["glow"])


# ── сглаженные картинки (переключатели, плашки, обложка): рисуем в 4 раза крупнее и уменьшаем ──
_UI_IMG = {}


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def ui_image(kind, on=False, bg=None, w=0, h=0, color=None, dot=None):
    """Картинка для Tk: «switch» (тумблер), «radio», «pill» (плашка, dot — цветная точка слева),
    «rrect» (скруглённый квадрат). None — если Pillow нет (тогда рисуем по-старому, текстом)."""
    bg = bg or C["panel"]
    key = (kind, on, bg, w, h, color, dot)
    if key in _UI_IMG:
        return _UI_IMG[key]
    try:
        from PIL import Image as PImage, ImageDraw, ImageTk
    except Exception:
        return None
    k = 4
    if kind == "switch":
        w, h = 36, 20
    elif kind == "radio":
        w, h = 18, 18
    im = PImage.new("RGB", (w * k, h * k), _hex(bg))
    d = ImageDraw.Draw(im)
    if kind == "switch":
        d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=h * k // 2,
                            fill=_hex(C["accent"] if on else C["line"]))
        r = (h - 6) * k // 2
        cx = (w - h // 2 - 0.5) * k if on else (h // 2 - 0.5) * k
        cy = h * k // 2
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=_hex("#ffffff" if on else "#9aa5c6"))
    elif kind == "radio":
        d.ellipse((k, k, (w - 1) * k, (h - 1) * k), outline=_hex(C["accent"] if on else C["muted"]),
                  width=2 * k, fill=_hex(bg))
        if on:
            m = 5 * k
            d.ellipse((m, m, w * k - m, h * k - m), fill=_hex(C["blue"]))
    elif kind == "pill":
        d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=h * k // 2, fill=_hex(color or C["line"]))
        if dot:
            cy, r = h * k // 2, 3 * k
            d.ellipse((11 * k - r, cy - r, 11 * k + r, cy + r), fill=_hex(dot))
    elif kind == "rrect":
        d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=12 * k, fill=_hex(color or C["panel2"]))
    im = im.resize((w, h), PImage.LANCZOS)
    try:
        img = ImageTk.PhotoImage(im)
    except Exception:
        return None
    _UI_IMG[key] = img
    return img


class PButton(tk.Label):
    """Плоская кнопка; accent — главная (синяя). При наведении светлеет."""
    def __init__(self, master, text, command, accent=False, **kw):
        kw.setdefault("padx", 14)
        kw.setdefault("pady", 7)
        super().__init__(master, text=text, fg=C["cream"], cursor="hand2", highlightthickness=1, **kw)
        self.command = command
        self.set_accent(accent)
        self.bind("<Enter>", lambda e: self.config(bg=self.hover))
        self.bind("<Leave>", lambda e: self.config(bg=self.base))
        self.bind("<Button-1>", lambda e: self.command())

    def set_accent(self, accent):
        self.base = C["accent"] if accent else C["panel2"]
        self.hover = C["accent_h"] if accent else C["hover"]
        self.config(bg=self.base, font=(SANS, 10, "bold") if accent else (SANS, 10),
                    highlightbackground=C["accent"] if accent else C["line"])


class PToggle(tk.Label):
    """Тумблер (или радиокнопка, radio=True) с подписью справа."""
    def __init__(self, master, text, value, on_change, radio=False):
        super().__init__(master, bg=C["panel"], fg=C["cream"], font=(SANS, 10), cursor="hand2",
                         anchor="w", compound="left", justify="left")
        self.text, self.value, self.on_change, self.radio = text, value, on_change, radio
        self.render()
        self.bind("<Button-1>", self.flip)

    def render(self):
        img = ui_image("radio" if self.radio else "switch", bool(self.value), self.cget("bg"))
        fg = C["cream"] if self.value else C["muted"]
        if img is not None:
            self.config(image=img, text="  " + self.text.replace("\n", "\n  "), fg=fg)
        else:
            self.config(text=("◆  " if self.value else "◇  ") + self.text, fg=fg)

    def flip(self, _=None):
        self.value = True if self.radio else not self.value
        self.render()
        self.on_change()


def section(master, text, pady=(12, 4)):
    """Подзаголовок внутри карточки: голубая черта и мелкие заглавные."""
    row = tk.Frame(master, bg=C["panel"])
    row.pack(fill="x", pady=pady)
    tk.Frame(row, bg=C["blue"], width=3, height=12).pack(side="left", padx=(0, 7))
    lbl = tk.Label(row, text=text.upper(), bg=C["panel"], fg=C["gold"], font=(SANS, 8, "bold"))
    lbl.pack(side="left")
    return row


def frame_box(master, title):
    """Карточка: тёмная панель с тонкой рамкой и заголовком."""
    outer = tk.Frame(master, bg=C["line"], padx=1, pady=1)
    inner = tk.Frame(outer, bg=C["panel"], padx=16, pady=12)
    inner.pack(fill="both", expand=True)
    if title:
        section(inner, title, pady=(0, 8))
    return outer, inner


def plural(n, one, few, many):
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


class SetupWizard(tk.Toplevel):
    """Подключение к Discord по шагам: открыть сайт → скопировать Application ID
    (ловим его из буфера обмена сами) → проверить связь и сказать по-русски, что не так."""

    ADVICE = {
        "no_discord": "Открой программу Discord, дождись, пока она загрузится, и нажми «Проверить» ещё раз. "
                      "Discord в браузере не подходит — нужна программа с discord.com/download.",
        "starting": "Подожди полминуты и нажми «Проверить» ещё раз. Не помогло — закрой Discord совсем: "
                    "значок возле часов → правый клик → «Quit Discord», и открой заново.",
        "admin": "Discord запущен «от имени администратора», поэтому обычные программы до него не достают. "
                 "Закрой его совсем (значок возле часов → правый клик → «Quit Discord») и открой обычным "
                 "двойным кликом. У ярлыка Discord не должно стоять «Запускать от имени администратора».",
        "bad_id": "Вернись на сайт (кнопка в шаге 1), открой своё приложение и нажми Copy под надписью "
                  "APPLICATION ID. Не подходят: Public Key, Client Secret, токен бота и твой собственный "
                  "ID пользователя из Discord.",
        "rejected": "Перезапусти Discord и нажми «Проверить» ещё раз.",
    }

    def __init__(self, app, note=""):
        super().__init__(app)
        self.app, self.alive, self.busy, self.done = app, True, False, False
        self.results = queue.Queue()
        self.title("Подключение к Discord")
        self.configure(bg=C["bg"])
        style_titlebar(self)
        self.resizable(False, False)
        self.transient(app)
        try:
            self.iconbitmap(resource("icon.ico"))
        except Exception:
            pass
        self.protocol("WM_DELETE_WINDOW", self.close)
        outer, box = frame_box(self, "Подключение к Discord — один раз, 2 минуты")
        outer.pack(fill="both", expand=True, padx=14, pady=14)
        W = 440

        def text(msg, fg=C["cream"], pady=(0, 0), font=(SANS, 9)):
            lbl = tk.Label(box, text=msg, bg=C["panel"], fg=fg, font=font, wraplength=W,
                           justify="left", anchor="w")
            lbl.pack(fill="x", pady=pady)
            return lbl

        def head(msg):
            tk.Frame(box, bg=C["line"], height=1).pack(fill="x", pady=(10, 8))
            text(msg, C["gold"], font=(SERIF, 10, "bold"))

        text("Discord показывает статус только от имени «приложения». Его надо один раз создать "
             "на сайте Discord — это бесплатно, и ничего программировать не нужно. "
             "Сам Discord при этом должен быть открыт на этом компьютере (программа, не браузер).",
             C["muted"])

        head("ШАГ 1 · СОЗДАЙ ПРИЛОЖЕНИЕ")
        PButton(box, "🌐  Открыть сайт Discord для разработчиков", self.open_portal).pack(fill="x", pady=(4, 6))
        text("•  Войди в свой аккаунт Discord, если сайт попросит.\n"
             "•  Справа вверху нажми синюю кнопку New Application.\n"
             "•  Впиши название — его увидят друзья: «Слушает <название>». Например: Музыка.\n"
             "•  Поставь галочку под названием и нажми Create.\n"
             "Сайт не открывается? Включи VPN — Discord без него может не работать.")

        head("ШАГ 2 · СКОПИРУЙ APPLICATION ID")
        text("После Create откроется страница General Information. Найди на ней надпись "
             "APPLICATION ID (длинное число) и нажми под ней кнопку Copy. "
             "Я сам замечу скопированное и вставлю сюда:")
        row = tk.Frame(box, bg=C["panel"])
        row.pack(fill="x", pady=(6, 0))
        self.id_var = tk.StringVar(value=(app.id_var.get() or "").strip())
        self.id_entry = app.entry(row, self.id_var, 26)
        self.id_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        PButton(row, "Вставить", self.paste).pack(side="left")
        self.id_hint = text("", C["muted"], pady=(4, 0))
        self.id_var.trace_add("write", lambda *_: self.show_id_hint())

        head("ШАГ 3 · ПРОВЕРКА")
        self.check_btn = PButton(box, "✔  Проверить и подключить", self.check, accent=True)
        self.check_btn.pack(fill="x", pady=(4, 6))
        self.result = text("", C["muted"])

        tk.Frame(box, bg=C["line"], height=1).pack(fill="x", pady=(10, 8))
        row = tk.Frame(box, bg=C["panel"])
        row.pack(fill="x")
        link = tk.Label(row, text="Подробная инструкция с разбором ошибок", bg=C["panel"], fg=C["blue"],
                        font=(SANS, 9, "underline"), cursor="hand2")
        link.pack(side="left")
        link.bind("<Button-1>", lambda e: webbrowser.open(GUIDE_URL))
        self.close_btn = PButton(row, "Закрыть", self.close)
        self.close_btn.pack(side="right")

        self.seen_clip = self.read_clip()
        if not self.id_var.get().strip() and len(self.seen_clip) < 200:
            cid = parse_app_id(self.seen_clip)[0]          # ID уже скопирован до открытия окна
            if cid:
                self.id_var.set(cid)
        self.show_id_hint()
        if note:
            self.id_hint.config(text="✗  " + note, fg="#ff8a8a")
        try:
            self.update_idletasks()
            x = app.winfo_rootx() + (app.winfo_width() - self.winfo_reqwidth()) // 2
            y = min(app.winfo_rooty() + 30, self.winfo_screenheight() - self.winfo_reqheight() - 160)
            self.geometry(f"+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass
        self.after(400, self.tick)

    # ── буфер обмена ──
    def read_clip(self):
        try:
            return self.clipboard_get()
        except Exception:
            return ""

    def come_forward(self):
        try:
            self.deiconify()
            self.lift()
            self.attributes("-topmost", True)
            self.after(1500, lambda: self.alive and self.attributes("-topmost", False))
            self.focus_force()
        except Exception:
            pass

    def paste(self):
        clip = self.read_clip().strip()
        if not clip:
            self.id_hint.config(text="✗  В буфере обмена пусто. Нажми Copy под APPLICATION ID на сайте.",
                                fg="#ff8a8a")
            return
        cid, why = parse_app_id(clip)
        self.id_var.set(cid or clip[:80])
        if not cid:
            self.id_hint.config(text="✗  " + why, fg="#ff8a8a")

    def show_id_hint(self):
        raw = self.id_var.get()
        if not raw.strip():
            self.id_hint.config(text="Жду Application ID…", fg=C["muted"])
            return
        cid, why = parse_app_id(raw)
        if cid:
            self.id_hint.config(text="✓  Похоже на Application ID. Теперь шаг 3.", fg="#8fe3a2")
        else:
            self.id_hint.config(text="✗  " + why, fg="#ff8a8a")

    def tick(self):
        if not self.alive:
            return
        try:
            while True:
                self.on_result(*self.results.get_nowait())
        except queue.Empty:
            pass
        if not self.done and not self.busy:
            clip = self.read_clip()
            if clip != self.seen_clip:
                self.seen_clip = clip
                cid, _ = parse_app_id(clip) if len(clip) < 200 else ("", "")
                if cid and cid != parse_app_id(self.id_var.get())[0]:
                    self.id_var.set(cid)
                    self.id_hint.config(text="✓  Поймал Application ID из буфера обмена. Теперь шаг 3.",
                                        fg="#8fe3a2")
                    self.come_forward()
        self.after(400, self.tick)

    # ── действия ──
    def open_portal(self):
        webbrowser.open(PORTAL_URL)

    def check(self):
        if self.done:
            self.close()
            return
        if self.busy:
            return
        cid, why = parse_app_id(self.id_var.get())
        if not cid:
            self.id_hint.config(text="✗  " + (why if self.id_var.get().strip() else
                                              "Сначала шаг 2: нужен Application ID."), fg="#ff8a8a")
            return
        self.id_var.set(cid)
        self.busy = True
        self.result.config(text="Стучусь в Discord…", fg=C["muted"])
        results = self.results

        def work():
            ipc = DiscordIPC(cid)
            try:
                ipc.connect()
                results.put((cid, None, ipc.user))
            except Exception as e:
                results.put((cid, e, ""))
            finally:
                ipc.close()
        threading.Thread(target=work, daemon=True).start()

    def on_result(self, cid, err, user):
        self.busy = False
        if err is not None:
            kind = getattr(err, "kind", "")
            advice = self.ADVICE.get(kind, "Перезапусти Discord и нажми «Проверить» ещё раз.")
            self.result.config(text=f"✗  {err}.\n\nЧто делать: {advice}", fg="#ff8a8a")
            self.come_forward()
            return
        self.done = True
        self.app.connect_with(cid)
        who = f" (аккаунт {user})" if user else ""
        self.result.config(
            text=f"✓  Готово! Discord принял подключение{who}.\n"
                 "Включи музыку — секунд через 10 она появится у тебя в профиле Discord "
                 "(нажми на свою аватарку слева внизу).\n"
                 "Не появилась? В Discord: Настройки → «Конфиденциальность активности» → включи показ "
                 "своей активности другим. И статус не должен быть «Невидимый».",
            fg="#8fe3a2")
        self.check_btn.config(text="Готово — закрыть")
        self.check_btn.set_accent(False)
        self.come_forward()

    def close(self):
        self.alive = False
        if getattr(self.app, "setup_win", None) is self:
            self.app.setup_win = None
        self.destroy()


class LastFMDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app, self.cfg, self.token = app, app.cfg, None
        self.title("Last.fm")
        self.configure(bg=C["bg"])
        style_titlebar(self)
        self.resizable(False, False)
        self.transient(app)
        try:
            self.iconbitmap(resource("icon.ico"))
        except Exception:
            pass
        outer, box = frame_box(self, "Скробблинг в Last.fm")
        outer.pack(fill="both", expand=True, padx=14, pady=14)

        tk.Label(box, text="1. Создай ключ API (один раз, любые название и описание):",
                 bg=C["panel"], fg=C["cream"], font=(SANS, 9)).pack(anchor="w")
        link = tk.Label(box, text="last.fm/api/account/create", bg=C["panel"], fg=C["blue"],
                        font=(SANS, 9, "underline"), cursor="hand2")
        link.pack(anchor="w")
        link.bind("<Button-1>", lambda e: webbrowser.open("https://www.last.fm/api/account/create"))

        self.key_var = tk.StringVar(value=self.cfg.get("lastfm_key", ""))
        self.sec_var = tk.StringVar(value=self.cfg.get("lastfm_secret", ""))
        for label, var in (("API key", self.key_var), ("Shared secret", self.sec_var)):
            row = tk.Frame(box, bg=C["panel"])
            row.pack(fill="x", pady=(6, 0))
            tk.Label(row, text=label, bg=C["panel"], fg=C["cream"], font=(SANS, 10), width=13,
                     anchor="w").pack(side="left")
            app.entry(row, var, 34).pack(side="left", fill="x", expand=True, ipady=3)

        tk.Label(box, text="2. Войди и разреши доступ в браузере, потом нажми «Готово»:",
                 bg=C["panel"], fg=C["cream"], font=(SANS, 9)).pack(anchor="w", pady=(12, 4))
        row = tk.Frame(box, bg=C["panel"])
        row.pack(fill="x")
        PButton(row, "Войти в Last.fm", self.login).pack(side="left", fill="x", expand=True, padx=(0, 6))
        PButton(row, "Готово, я разрешил", self.finish, accent=True).pack(side="left", fill="x", expand=True)

        tk.Frame(box, bg=C["line"], height=1).pack(fill="x", pady=10)
        self.tg_on = PToggle(box, "Отправлять прослушанное в Last.fm", self.cfg.get("lastfm_on", False),
                             self.save_on)
        self.tg_on.pack(fill="x")
        self.info = tk.Label(box, text="", bg=C["panel"], fg=C["muted"], font=(SANS, 9),
                             wraplength=380, justify="left")
        self.info.pack(anchor="w", pady=(8, 0))
        PButton(box, "Отключить аккаунт", self.logout).pack(anchor="e", pady=(8, 0))
        self.show_state()

    def show_state(self, extra=""):
        if self.cfg.get("lastfm_session"):
            text = f"Подключено: {self.cfg.get('lastfm_user')}"
            col = C["glow"]
        else:
            text, col = "Не подключено", C["muted"]
        self.info.config(text=text + (f"\n{extra}" if extra else ""), fg=col)
        self.app.update_lfm_label()

    def keys(self):
        k, s_ = self.key_var.get().strip(), self.sec_var.get().strip()
        if not (k and s_):
            messagebox.showwarning("Last.fm", "Сначала вставь API key и Shared secret.", parent=self)
            return None
        self.cfg["lastfm_key"], self.cfg["lastfm_secret"] = k, s_
        save_cfg(self.cfg)
        return k, s_

    def login(self):
        ks = self.keys()
        if not ks:
            return
        try:
            self.token = lastfm_call(*ks, "auth.getToken", post=False)["token"]
        except Exception as e:
            messagebox.showerror("Last.fm", f"Не получилось: {e}\nПроверь ключи.", parent=self)
            return
        webbrowser.open(f"https://www.last.fm/api/auth/?api_key={ks[0]}&token={self.token}")
        self.show_state("Открыл браузер. Разреши доступ и вернись сюда.")

    def finish(self):
        ks = self.keys()
        if not ks:
            return
        if not self.token:
            messagebox.showinfo("Last.fm", "Сначала нажми «Войти в Last.fm».", parent=self)
            return
        try:
            ses = lastfm_call(*ks, "auth.getSession", {"token": self.token}, post=False)["session"]
        except Exception as e:
            messagebox.showerror("Last.fm", f"Last.fm ещё не видит разрешения: {e}", parent=self)
            return
        self.cfg.update(lastfm_session=ses["key"], lastfm_user=ses["name"], lastfm_on=True)
        save_cfg(self.cfg)
        self.tg_on.value = True
        self.tg_on.render()
        self.show_state("Новые прослушивания будут уходить в Last.fm.")

    def save_on(self):
        self.cfg["lastfm_on"] = self.tg_on.value
        save_cfg(self.cfg)
        self.show_state()

    def logout(self):
        self.cfg.update(lastfm_session="", lastfm_user="", lastfm_on=False)
        save_cfg(self.cfg)
        self.tg_on.value = False
        self.tg_on.render()
        self.show_state()


# ───────────────────────── трей ─────────────────────────
HIDE_FOR = ((30, "на 30 минут"), (60, "на 1 час"), (180, "на 3 часа"))


class Tray:
    """Иконка возле часов: клик — открыть окно, правый клик — меню."""
    def __init__(self, app):
        q = app.q
        try:
            img = Image.open(resource("icon.ico"))
        except Exception:
            img = Image.new("RGB", (64, 64), C["blue"])
        menu = pystray.Menu(
            pystray.MenuItem("Открыть", lambda i, it: q.put({"cmd": "show"}), default=True),
            pystray.MenuItem("Скопировать, что играет", lambda i, it: q.put({"cmd": "copy"})),
            pystray.MenuItem("Пауза статуса", lambda i, it: q.put({"cmd": "toggle_hidden"}),
                             checked=lambda it: app.hidden),
            pystray.MenuItem("Скрыть статус на время", pystray.Menu(*[
                pystray.MenuItem(text, (lambda m: lambda i, it: q.put({"cmd": "hide_for", "min": m}))(mins))
                for mins, text in HIDE_FOR])),
            pystray.MenuItem("Если играют музыка и видео", pystray.Menu(*[
                pystray.MenuItem(text, (lambda k: lambda i, it: q.put({"cmd": "multi", "mode": k}))(key),
                                 checked=(lambda k: lambda it: app.cfg.get("multi", "auto") == k)(key),
                                 radio=True)
                for key, text in MULTI_MODES.items()])),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(lambda it: app.update_menu_text(),
                             lambda i, it: q.put({"cmd": "check_update", "manual": True})),
            pystray.MenuItem("Что нового", lambda i, it: q.put({"cmd": "whats_new"})),
            pystray.MenuItem("Итоги недели", lambda i, it: q.put({"cmd": "digest"})),
            pystray.MenuItem("Обновляться автоматически", lambda i, it: q.put({"cmd": "toggle_auto_update"}),
                             checked=lambda it: app.cfg.get("auto_update", True)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Выход", lambda i, it: q.put({"cmd": "quit"})),
        )
        self.icon = pystray.Icon("MusicDiscord", img, APP_NAME, menu)
        self.icon.run_detached()
        self._title = APP_NAME

    def set_title(self, text):
        text = (text or APP_NAME)[:120]
        if text != self._title:
            self._title = text
            try:
                self.icon.title = text
            except Exception:
                pass

    def refresh(self):
        try:
            self.icon.update_menu()
        except Exception:
            pass

    def notify(self, text):
        if len(text) > 255:            # длиннее Windows не покажет совсем (а не обрежет)
            text = text[:254] + "…"
        try:
            self.icon.notify(text, APP_NAME)
        except Exception:
            pass

    def stop(self):
        try:
            self.icon.stop()
        except Exception:
            pass


# ───────────────────────── своя обложка: окно ─────────────────────────
class CoverDialog(tk.Toplevel):
    def __init__(self, app, track):
        super().__init__(app)
        self.app, self.track = app, dict(track)
        self.title("Своя обложка")
        self.configure(bg=C["bg"])
        style_titlebar(self)
        self.resizable(False, False)
        self.transient(app)
        try:
            self.iconbitmap(resource("icon.ico"))
        except Exception:
            pass
        box = tk.Frame(self, bg=C["panel"], padx=16, pady=14, highlightthickness=1,
                       highlightbackground=C["line"])
        box.pack(fill="both", expand=True, padx=12, pady=12)
        name = f"{track.get('artist') or '—'} — {track.get('title') or '—'}"
        tk.Label(box, text=name, bg=C["panel"], fg=C["cream"], font=(SERIF, 12, "bold"),
                 wraplength=420, justify="left", anchor="w").pack(fill="x")
        mine, scope = custom_cover(app.cfg, track)
        now = f"Сейчас: своя ({scope})" if mine else f"Сейчас: {COVER_SRC['last'] or 'нет картинки'}"
        tk.Label(box, text=now, bg=C["panel"], fg=C["muted"], font=(SANS, 9), anchor="w").pack(fill="x")

        tk.Label(box, text="Ссылка на картинку (https://…) или имя картинки из Art Assets:",
                 bg=C["panel"], fg=C["cream"], font=(SANS, 10), anchor="w").pack(fill="x", pady=(12, 2))
        self.var = tk.StringVar(value=mine or "")
        ent = tk.Entry(box, textvariable=self.var, bg=C["panel2"], fg=C["cream"],
                       insertbackground=C["cream"], relief="flat", font=(SANS, 10), width=52)
        ent.pack(fill="x", ipady=4)
        ent.focus_set()
        tk.Label(box, text="Подсказка: найди обложку в интернете → правый клик → «Копировать адрес "
                           "картинки». Надёжнее всего — картинка из Art Assets твоего приложения "
                           "на discord.com/developers (её Discord показывает всегда).",
                 bg=C["panel"], fg=C["muted"], font=(SANS, 8), wraplength=420, justify="left",
                 anchor="w").pack(fill="x", pady=(4, 0))

        has_album = bool((track.get("album") or "").strip())
        self.scope = tk.StringVar(value=("album" if (scope == "альбом" or (not mine and has_album)) else "track"))
        srow = tk.Frame(box, bg=C["panel"])
        srow.pack(fill="x", pady=(10, 0))
        for val, text in (("album", f"Для всего альбома «{track.get('album')}»" if has_album else "Для альбома (нет в тегах)"),
                          ("track", "Только для этого трека")):
            rb = tk.Radiobutton(srow, text=text, variable=self.scope, value=val, bg=C["panel"], fg=C["cream"],
                                selectcolor=C["panel2"], activebackground=C["panel"], activeforeground=C["cream"],
                                font=(SANS, 10), anchor="w")
            if val == "album" and not has_album:
                rb.config(state="disabled")
            rb.pack(fill="x")

        self.msg = tk.Label(box, text="", bg=C["panel"], fg=C["glow"], font=(SANS, 9), wraplength=420,
                            justify="left", anchor="w")
        self.msg.pack(fill="x", pady=(8, 0))
        row = tk.Frame(box, bg=C["panel"])
        row.pack(fill="x", pady=(10, 0))
        PButton(row, "Сохранить", self.save, accent=True).pack(side="left", fill="x", expand=True, padx=(0, 6))
        PButton(row, "Файл с компьютера…", self.pick_file).pack(side="left", padx=(0, 6))
        if mine:
            PButton(row, "Убрать свою", self.remove).pack(side="left")
        self.bind("<Return>", lambda e: self.save())
        self.bind("<Escape>", lambda e: self.destroy())

    def _done(self, text, close=False):
        if not self.winfo_exists():
            return
        self.msg.config(text=text)
        if close:
            self.after(900, self.destroy)

    def save(self):
        val = self.var.get().strip()
        if not val:
            self._done("Вставь ссылку или выбери файл.")
            return
        if not val.lower().startswith("http"):                 # имя из Art Assets
            self.app.set_custom_cover(self.track, val, self.scope.get())
            self._done("Сохранено ✓ (картинка из Art Assets)", close=True)
            return
        self._done("Проверяю, что Discord сможет открыть картинку…")

        def work():
            ok = check_image_url(val)
            self.after(0, lambda: self._saved(val, ok))
        threading.Thread(target=work, daemon=True).start()

    def _saved(self, url, ok):
        if not ok:
            self._done("По этой ссылке не картинка (или сайт не пускает Discord). Нужна прямая ссылка "
                       "на .jpg/.png — «Копировать адрес картинки».")
            return
        self.app.set_custom_cover(self.track, url, self.scope.get())
        self._done("Сохранено ✓ — в статусе обновится через пару секунд", close=True)

    def pick_file(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(parent=self, title="Картинка для обложки",
                                          filetypes=[("Картинки", "*.jpg *.jpeg *.png *.webp"), ("Все файлы", "*.*")])
        if not path:
            return
        self._done("Загружаю картинку на catbox.moe (навсегда)…")

        def work():
            url, err = upload_permanent(path)
            self.after(0, lambda: (self.var.set(url), self._saved(url, True)) if url
                       else self._done(f"Не получилось загрузить: {err}"))
        threading.Thread(target=work, daemon=True).start()

    def remove(self):
        self.app.set_custom_cover(self.track, None, None)
        self._done("Своя обложка убрана — снова как обычно", close=True)


def upload_permanent(path):
    """Загрузить картинку на catbox.moe (без срока) → (ссылка, ошибка)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        return None, str(e)
    ext = os.path.splitext(path)[1].lower() or ".jpg"
    mime = {".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
    body, ctype = _multipart({"reqtype": "fileupload"}, "fileToUpload", "cover" + ext, data, mime)
    try:
        req = urllib.request.Request("https://catbox.moe/user/api.php", data=body, method="POST")
        req.add_header("Content-Type", ctype)
        req.add_header("User-Agent", "MusicDiscord/1.0")
        with urllib.request.urlopen(req, timeout=30) as r:
            link = r.read().decode("utf-8", "replace").strip()
    except Exception as e:
        return None, str(e)[:120]
    if not link.startswith("https://"):
        return None, link[:120]
    return (link, "") if check_image_url(link) else (None, "хостинг не отдаёт картинку")


# ───────────────────────── интерфейс ─────────────────────────
class App(tk.Tk):
    STATES = {
        "live": ("В ЭФИРЕ", C["ok"]), "paused": ("ПАУЗА", C["warn"]),
        "hidden": ("СКРЫТО", C["violet"]), "idle": ("ТИШИНА", C["muted"]),
        "error": ("ОШИБКА", C["err"]), "off": ("ВЫКЛ", C["muted"]),
        "wait": ("ЖДУ…", C["blue"]),
    }

    def __init__(self):
        super().__init__()
        self.cfg = load_cfg()
        self.autostart_note = sync_autostart(self.cfg)   # путь в реестре всегда к этому exe
        save_cfg(self.cfg)
        self.q = queue.Queue()
        self.worker = None
        self.hidden = False
        self.hide_until = 0               # невидимка на время: до какого момента (time.time)
        self.flash_until = 0              # короткое сообщение в строке состояния не затирается до этого
        self.hotkey = None
        self.current = None
        try:
            self.history = History()
        except Exception:
            self.history = None
        self.lastfm = LastFM(self.cfg, self.history)
        self.hist_period = "week"

        self.build = updater.current_build()
        self.update_state = ""            # "", "checking", "downloading 42%", "ready N", "latest"
        self.title(APP_NAME + (f" · сборка {self.build}" if self.build else ""))
        # окно можно сделать ниже — содержимое тогда прокручивается колёсиком
        try:
            want = int(self.cfg.get("window_h") or 790)
        except (TypeError, ValueError):
            want = 790
        h = max(self.MIN_H, min(want, self.winfo_screenheight() - 90))
        self.geometry(f"580x{h}")
        self.minsize(560, self.MIN_H)
        try:
            self.iconbitmap(resource("icon.ico"))
        except Exception:
            pass
        self.configure(bg=C["bg"])
        style_titlebar(self)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        if not SAFE_TITLEBAR:
            self.build_titlebar()         # своя полоса заголовка вместо стандартной Windows
        self.build_scroll()
        self.build_header()
        self.build_now_playing()
        self.build_tabs()

        self.after(200, self.poll)
        self.after(20000, self.update_tick)
        self.after(4000, self.check_whats_new)
        self.after(15000, self.show_digest)
        self.register_hotkey(silent=True)
        self.tray = None
        if HAS_TRAY:
            try:
                self.tray = Tray(self)
            except Exception:
                self.tray = None
        self.bind("<Unmap>", self.on_minimize)
        if self.cfg["client_id"]:
            self.toggle()
        else:
            self.set_state("off", "Не подключено к Discord. Нажми «Подключить по шагам» — это 2 минуты.")
            self.show_tab("main")
            if "--minimized" not in sys.argv:
                self.after(700, self.open_setup)
        if "--minimized" in sys.argv:
            if self.tray:
                self.withdraw()
            else:
                self.iconify()
        if "--updated" in sys.argv and self.tray:
            self.after(2500, lambda: self.tray.notify(f"Обновлено до сборки {self.build}."))
        if self.autostart_note:
            self.after(3000, lambda: self.status_lbl.config(text=self.autostart_note))

    # ── своя полоса заголовка ──
    # Стандартную полосу Windows убираем (стиль окна без WS_CAPTION), а рамку оставляем родной:
    # растягивание за края, прилипание к краям экрана, панель задач и Alt+Tab работают как обычно.
    TB_H = 36
    TB_BTN = 46

    def build_titlebar(self):
        cv = tk.Canvas(self, height=self.TB_H, bg=CAPTION, highlightthickness=0)
        cv.pack(side="top", fill="x")
        self.tbar, self.tb_hover, self.tb_down, self.tb_active = cv, None, None, True
        self.tb_restore, self.tb_drag_from = None, None
        cv.bind("<Configure>", lambda e: self.draw_titlebar())
        cv.bind("<Motion>", lambda e: self.tb_set_hover(self.tb_hit(e.x)))
        cv.bind("<Leave>", lambda e: self.tb_set_hover(None))
        cv.bind("<ButtonPress-1>", self.tb_press)
        cv.bind("<B1-Motion>", self.tb_motion)
        cv.bind("<ButtonRelease-1>", self.tb_release)
        cv.bind("<Double-Button-1>", lambda e: self.tb_hit(e.x) is None and self.tb_toggle_max())
        self.bind("<FocusIn>", lambda e: self.after(20, self.tb_focus), add="+")
        self.bind("<FocusOut>", lambda e: self.after(20, self.tb_focus), add="+")
        self.bind("<Map>", self.tb_frameless, add="+")
        self.after(50, self.tb_frameless)

    def tb_buttons(self):
        w = self.tbar.winfo_width()
        return [("close", w - self.TB_BTN, w), ("max", w - 2 * self.TB_BTN, w - self.TB_BTN),
                ("min", w - 3 * self.TB_BTN, w - 2 * self.TB_BTN)]

    def tb_hit(self, x):
        return next((name for name, a, b in self.tb_buttons() if a <= x < b), None)

    def tb_set_hover(self, name):
        if name != self.tb_hover:
            self.tb_hover = name
            self.draw_titlebar()

    def tb_focus(self):
        try:
            on = self.focus_get() is not None
        except Exception:                  # фокус в окне, которое уже закрыли
            on = True
        if on != self.tb_active:
            self.tb_active = on
            self.draw_titlebar()

    def draw_titlebar(self):
        cv = self.tbar
        cv.delete("all")
        w, h = cv.winfo_width(), self.TB_H
        if w < 10:
            return
        fg = C["cream"] if self.tb_active else C["muted"]
        cv.create_rectangle(0, 0, w, h, fill=CAPTION, outline="")
        # продолжение шапки: та же «луна» и штриховка, чтобы полоса и шапка были одним целым
        for r, col in ((70, "#0d1734"), (52, "#0f1b3e"), (36, "#122047")):
            cv.create_oval(w - 110 - r, h - 6 - r, w - 110 + r, h - 6 + r, fill=col, outline="")
        for x in range(-60, w, 34):
            cv.create_line(x + 46, h, x + 46 + 46 * h / 80, 0, fill="#0d1734")
        if self.tb_active:                 # тонкий голубой отблеск сверху — окно активно
            a, b = _hex(C["blue"]), _hex(CAPTION)
            for i in range(24):
                t = i / 24
                col = "#%02x%02x%02x" % tuple(int(x + (y - x) * t) for x, y in zip(a, b))
                cv.create_line(w * i / 24 * 0.6, 0, w * (i + 1) / 24 * 0.6 + 1, 0, fill=col)
        draw_butterfly(cv, 22, h // 2 + 1, 0.42,
                       fill=C["blue"] if self.tb_active else C["line"],
                       outline=C["glow"] if self.tb_active else C["muted"])
        cv.create_text(40, h // 2, text="Music → Discord", anchor="w", fill=fg, font=(SANS, 9, "bold"))
        if self.build:
            x0 = 40 + tkfont.Font(family=SANS, size=9, weight="bold").measure("Music → Discord") + 10
            label = f"сборка {self.build}"
            tw = tkfont.Font(family=SANS, size=8).measure(label)
            rounded_rect(cv, x0, h // 2 - 9, x0 + tw + 16, h // 2 + 9, 9, fill=C["panel2"], outline=C["line"])
            cv.create_text(x0 + 8 + tw / 2, h // 2, text=label, fill=C["muted"], font=(SANS, 8))
        zoomed = bool(self.tb_restore) or self.state() == "zoomed"
        for name, a, b in self.tb_buttons():
            hot = self.tb_hover == name
            if hot:
                bg = "#c42b45" if name == "close" else C["hover"]
                if self.tb_down == name:
                    bg = "#9e2238" if name == "close" else C["line"]
                cv.create_rectangle(a, 0, b, h, fill=bg, outline="")
            col = "#ffffff" if hot and name == "close" else fg
            cx, cy = (a + b) // 2, h // 2
            if name == "min":
                cv.create_line(cx - 5, cy, cx + 6, cy, fill=col)
            elif name == "max" and not zoomed:
                cv.create_rectangle(cx - 5, cy - 5, cx + 5, cy + 5, outline=col)
            elif name == "max":
                cv.create_rectangle(cx - 5, cy - 3, cx + 3, cy + 5, outline=col)
                cv.create_line(cx - 3, cy - 3, cx - 3, cy - 5, cx + 5, cy - 5, cx + 5, cy + 3, cx + 3, cy + 3,
                               fill=col)
            else:
                cv.create_line(cx - 5, cy - 5, cx + 6, cy + 6, fill=col)
                cv.create_line(cx + 5, cy - 5, cx - 6, cy + 6, fill=col)

    def tb_hwnd(self):
        return ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()

    def tb_press(self, e):
        btn = self.tb_hit(e.x)
        if btn:
            self.tb_down = btn
            self.draw_titlebar()
            return
        if os.name == "nt" and not self.tb_restore:
            try:                           # перетаскивание силами Windows: с прилипанием к краям экрана
                u = ctypes.windll.user32
                u.ReleaseCapture()
                u.SendMessageW(self.tb_hwnd(), 0xA1, 2, 0)         # WM_NCLBUTTONDOWN, HTCAPTION
                return
            except Exception:
                pass
        self.tb_drag_from = (e.x_root - self.winfo_x(), e.y_root - self.winfo_y())

    def tb_motion(self, e):
        if self.tb_down:
            self.tb_set_hover(self.tb_hit(e.x) if 0 <= e.y < self.TB_H else None)
        elif self.tb_drag_from and not self.tb_restore:
            dx, dy = self.tb_drag_from
            self.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")

    def tb_release(self, e):
        btn, self.tb_down, self.tb_drag_from = self.tb_down, None, None
        if btn and btn == self.tb_hit(e.x) and 0 <= e.y < self.TB_H:
            if btn == "close":
                self.on_close()
            elif btn == "min":
                self.iconify()
            else:
                self.tb_toggle_max()
        self.draw_titlebar()

    def tb_toggle_max(self):
        """Развернуть на рабочую область экрана (без панели задач) и обратно."""
        if self.state() == "zoomed":
            self.state("normal")
        elif self.tb_restore:
            self.geometry(self.tb_restore)
            self.tb_restore = None
        else:
            self.tb_restore = self.geometry()
            x, y, w, h = 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()
            bx = by = 0
            if os.name == "nt":
                try:
                    r = ctypes.wintypes.RECT()
                    ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
                    x, y, w, h = r.left, r.top, r.right - r.left, r.bottom - r.top
                    bx, by = self.winfo_rootx() - self.winfo_x(), self.winfo_rooty() - self.winfo_y()
                except Exception:
                    pass
            self.geometry(f"{w}x{h}+{x - bx}+{y - by}")   # невидимые края рамки — за экраном
        self.after(50, self.draw_titlebar)

    def tb_frameless(self, ev=None):
        """Убрать стандартную полосу заголовка Windows, оставив рамку (растягивание, тень, Aero Snap)."""
        if os.name != "nt" or (ev is not None and ev.widget is not self):
            return
        try:
            u = ctypes.windll.user32
            hwnd = self.tb_hwnd()
            st = u.GetWindowLongW(hwnd, -16) & 0xFFFFFFFF                     # GWL_STYLE
            new = (st & ~0x00C00000) | 0x00040000 | 0x00020000 | 0x00010000 | 0x00080000
            if new != st:              # −WS_CAPTION, +WS_THICKFRAME, MINIMIZEBOX, MAXIMIZEBOX, SYSMENU
                u.SetWindowLongW(hwnd, -16, ctypes.c_long(new - (1 << 32) if new & 0x80000000 else new))
                u.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)   # FRAMECHANGED | NOMOVE | NOSIZE | NOZORDER
                try:                       # после смены стиля Windows показывает на панели задач перо Tk
                    self.iconbitmap(default=resource("icon.ico"))
                except Exception:
                    pass
        except Exception:
            pass

    # ── прокрутка всего окна ──
    MIN_H = 380
    BAR_W = 8
    MAX_W = 720            # на развёрнутом окне содержимое — колонкой по центру, а не во всю ширину

    def build_scroll(self):
        """Всё содержимое лежит в self.body внутри холста: если окно ниже содержимого,
        оно крутится колёсиком, а справа появляется тонкая полоса."""
        self.sbar = tk.Canvas(self, width=self.BAR_W, bg=C["bg"], highlightthickness=0, cursor="hand2")
        self.scroll_cv = tk.Canvas(self, bg=C["bg"], highlightthickness=0, yscrollincrement=20)
        self.scroll_cv.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.scroll_cv, bg=C["bg"])
        self.body_win = self.scroll_cv.create_window(0, 0, window=self.body, anchor="nw")
        self.body_need, self.wheel_acc, self.bar_shown, self.drag_from = 0, 0.0, False, None
        self.scroll_cv.bind("<Configure>", lambda e: self.layout_scroll())
        self.sbar.bind("<Button-1>", self.bar_press)
        self.sbar.bind("<B1-Motion>", self.bar_drag)
        self.sbar.bind("<Configure>", lambda e: self.draw_bar())
        self.bind_all("<MouseWheel>", self.on_wheel)
        for key, pages in (("<Prior>", -1), ("<Next>", 1)):
            self.bind(key, lambda e, n=pages: self.scroll_pages(e, n))

    def layout_scroll(self):
        cv = self.scroll_cv
        w, view = cv.winfo_width(), cv.winfo_height()
        if w < 2 or view < 2:
            return
        need = self.body.winfo_reqheight()
        self.body_need = need
        h = max(need, view)                        # высокое окно — вкладка растягивается, как раньше
        bw = min(w, self.MAX_W)
        cv.coords(self.body_win, (w - bw) // 2, 0)
        cv.itemconfigure(self.body_win, width=bw, height=h)
        cv.configure(scrollregion=(0, 0, w, h))
        self.draw_band(w)
        show = need > view + 1
        if show != self.bar_shown:
            self.bar_shown = show
            if show:
                self.sbar.pack(side="right", fill="y", before=cv)
            else:
                self.sbar.pack_forget()
                cv.yview_moveto(0)
        self.draw_bar()

    def draw_band(self, w):
        """Шапка во всю ширину окна: полоса того же градиента за колонкой."""
        cv = self.scroll_cv
        if getattr(self, "band_w", None) == w:
            return
        self.band_w = w
        cv.delete("band")
        top, bot = _hex("#0f1b3d"), _hex(C["bg"])
        for y in range(0, 80, 2):
            t = y / 80
            col = "#%02x%02x%02x" % tuple(int(a + (b - a) * t) for a, b in zip(top, bot))
            cv.create_rectangle(0, y, w, y + 2, outline="", fill=col, tags="band")
        cv.create_line(0, 79, w, 79, fill=C["line"], width=2, tags="band")
        cv.tag_lower("band")

    def draw_bar(self):
        if not self.bar_shown:
            return
        a, b = self.scroll_cv.yview()
        h = self.sbar.winfo_height()
        self.sbar.delete("all")
        y0, y1 = a * h, max(b * h, a * h + 24)
        self.sbar.create_rectangle(2, y0 + 2, self.BAR_W - 1, y1 - 2, fill=C["line"], outline="")

    def scroll_by(self, units):
        if self.bar_shown and units:
            self.scroll_cv.yview_scroll(units, "units")
            self.draw_bar()

    def scroll_pages(self, event, pages):
        if isinstance(event.widget, (tk.Text, tk.Entry)):
            return
        self.scroll_by(pages * max(1, self.scroll_cv.winfo_height() // 20 - 2))

    def on_wheel(self, event):
        w = event.widget
        if isinstance(w, str):                     # выпадающий список и т.п.
            return
        try:
            if w.winfo_toplevel() is not self:     # другие окна программы крутят сами себя
                return
            if isinstance(w, tk.Text) and w.yview() != (0.0, 1.0):
                return                             # в списке есть что листать — листаем его
        except Exception:
            return
        self.wheel_acc += event.delta
        steps = int(self.wheel_acc / 40)
        self.wheel_acc -= steps * 40
        self.scroll_by(-steps)

    def bar_press(self, event):
        a, b = self.scroll_cv.yview()
        h = max(1, self.sbar.winfo_height())
        if not a * h <= event.y <= b * h:          # клик мимо ползунка — прыгнуть туда
            self.scroll_cv.yview_moveto(max(0.0, event.y / h - (b - a) / 2))
            a = self.scroll_cv.yview()[0]
            self.draw_bar()
        self.drag_from = (event.y, a)

    def bar_drag(self, event):
        if self.drag_from:
            y0, a0 = self.drag_from
            self.scroll_cv.yview_moveto(max(0.0, a0 + (event.y - y0) / max(1, self.sbar.winfo_height())))
            self.draw_bar()

    # ── шапка ──
    def build_header(self):
        cv = tk.Canvas(self.body, height=80, bg=C["bg"], highlightthickness=0)
        cv.pack(fill="x")
        self.header = cv
        cv.bind("<Configure>", lambda e: self.draw_header())

    def draw_header(self):
        cv = self.header
        cv.delete("all")
        w, h = cv.winfo_width(), 80
        top, bot = _hex("#0f1b3d"), _hex(C["bg"])
        for y in range(0, h, 2):                        # градиент сверху вниз
            t = y / h
            col = "#%02x%02x%02x" % tuple(int(a + (b - a) * t) for a, b in zip(top, bot))
            cv.create_rectangle(0, y, w, y + 2, outline="", fill=col)
        for r, col in ((70, "#0d1734"), (52, "#0f1b3e"), (36, "#122047")):   # «луна» справа, целиком в шапке
            cv.create_oval(w - 110 - r, -6 - r, w - 110 + r, -6 + r, fill=col, outline="")
        for x in range(-60, w, 34):                     # тонкая штриховка
            cv.create_line(x, h, x + 46, 0, fill="#0d1734")
        for r, col in ((27, "#0f2150"), (19, "#153069")):
            cv.create_oval(44 - r, 40 - r, 44 + r, 40 + r, fill=col, outline="")
        draw_butterfly(cv, 44, 40, 0.95)
        cv.create_text(84, 30, text="Music → Discord", anchor="w", fill=C["cream"], font=(SERIF, 17))
        cv.create_text(85, 54, text="the music you hear tonight, shown to everyone",
                       anchor="w", fill=C["muted"], font=(SANS, 9))
        a, b = _hex(C["blue"]), _hex(C["bg"])
        steps = 40
        for i in range(steps):                          # светящаяся линия снизу, гаснет вправо
            t = i / steps
            col = "#%02x%02x%02x" % tuple(int(x + (y - x) * t) for x, y in zip(a, b))
            cv.create_line(w * i / steps, h - 1, w * (i + 1) / steps + 1, h - 1, fill=col, width=2)

    # ── карточка «сейчас звучит» ──
    COVER = 92

    def build_now_playing(self):
        outer, box = frame_box(self.body, None)
        outer.pack(fill="x", padx=16, pady=(12, 8))

        head = tk.Frame(box, bg=C["panel"])
        head.pack(fill="x")
        section(head, "Сейчас звучит", pady=(0, 0)).pack(side="left")
        self.badge = tk.Label(head, bg=C["panel"], fg=C["cream"], font=(SANS, 8, "bold"), compound="center")
        self.badge.pack(side="right")
        self.status_lbl = tk.Label(box, text="", bg=C["panel"], fg=C["muted"],
                                   font=(SANS, 9), anchor="w", wraplength=500, justify="left")
        self.status_lbl.pack(fill="x", pady=(6, 0))

        main = tk.Frame(box, bg=C["panel"])
        main.pack(fill="x", pady=(10, 0))
        self.cover_cv = tk.Canvas(main, width=self.COVER, height=self.COVER, bg=C["panel"],
                                  highlightthickness=0, cursor="hand2")
        self.cover_cv.pack(side="left", anchor="n")
        self.cover_cv.bind("<Button-1>", lambda e: self.open_cover_dialog())
        info = tk.Frame(main, bg=C["panel"])
        info.pack(side="left", fill="both", expand=True, padx=(14, 0))
        info.bind("<Configure>", lambda e: (self.track_lbl.config(wraplength=max(200, e.width - 6)),
                                            self.artist_lbl.config(wraplength=max(200, e.width - 6))))
        box.bind("<Configure>", lambda e: (self.status_lbl.config(wraplength=max(300, e.width - 40)),
                                           self.hk_hint.config(wraplength=max(300, e.width - 40))))
        self.track_lbl = tk.Label(info, text="—", bg=C["panel"], fg=C["cream"], cursor="hand2",
                                  font=(SERIF, 15), wraplength=390, justify="left", anchor="w")
        self.track_lbl.pack(fill="x")
        self.artist_lbl = tk.Label(info, text="", bg=C["panel"], fg=C["glow"], cursor="hand2",
                                   font=(SANS, 10), wraplength=390, justify="left", anchor="w")
        self.artist_lbl.pack(fill="x", pady=(2, 0))
        for w in (self.track_lbl, self.artist_lbl):      # клик по названию — скопировать трек
            w.bind("<Button-1>", lambda e: self.copy_track())
        self.app_lbl = tk.Label(info, text="", bg=C["panel"], fg=C["muted"], font=(SANS, 8), anchor="w")
        self.app_lbl.pack(fill="x", pady=(6, 0))
        self.prog_cv = tk.Canvas(info, height=26, bg=C["panel"], highlightthickness=0)
        self.prog_cv.pack(fill="x", pady=(4, 0))
        self.prog_cv.bind("<Configure>", lambda e: self.draw_progress(force=True))
        self.np, self.prog_sig = None, None
        self.cover_cache, self.cover_busy, self.cover_want = {}, set(), None
        self.draw_cover(None)

        row = tk.Frame(box, bg=C["panel"])
        row.pack(fill="x", pady=(12, 0))
        self.start_btn = PButton(row, "▶  Начать", self.toggle, accent=True)
        self.start_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.hide_btn = PButton(row, "◐  Невидимка", self.toggle_hidden)
        self.hide_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.hide_btn.bind("<Button-3>", self.hide_menu)          # правый клик — на время
        PButton(row, "📋  Копировать", self.copy_track).pack(side="left", padx=(0, 6))
        PButton(row, "🖼  Обложка", self.open_cover_dialog).pack(side="left")
        self.hk_hint = tk.Label(box, text="", bg=C["panel"], fg=C["muted"], font=(SANS, 8),
                                wraplength=500, justify="right")
        self.hk_hint.pack(anchor="e", pady=(6, 0))
        self.update_hk_hint()

    def draw_cover(self, img):
        """Обложка в карточке; без картинки — заглушка с бабочкой."""
        cv, n = self.cover_cv, self.COVER
        cv.delete("all")
        if img is not None:
            cv.create_image(n // 2, n // 2, image=img)
            return
        ph = ui_image("rrect", w=n, h=n, color=C["panel2"])
        if ph is not None:
            cv.create_image(n // 2, n // 2, image=ph)
        else:
            cv.create_rectangle(0, 0, n - 1, n - 1, fill=C["panel2"], outline=C["line"])
        draw_butterfly(cv, n // 2, n // 2, 0.9, fill="#1d3a78", outline="#2c56a8")

    def show_cover(self, url):
        """Подгрузить обложку текущего трека (в фоне) и показать."""
        if url == self.cover_want:
            return
        self.cover_want = url
        if not url:
            self.draw_cover(None)
            return
        if url in self.cover_cache:
            self.draw_cover(self.cover_cache[url])
            return
        self.draw_cover(None)
        if url in self.cover_busy:
            return
        self.cover_busy.add(url)

        def work():
            try:
                img = cover_thumb(url, self.COVER)
            except Exception:
                img = None
            self.q.put({"cmd": "cover_img", "url": url, "img": img})
        threading.Thread(target=work, daemon=True).start()

    def got_cover(self, url, img):
        self.cover_busy.discard(url)
        photo = None
        if img is not None:
            try:
                from PIL import ImageTk
                photo = ImageTk.PhotoImage(img)
            except Exception:
                photo = None
        if len(self.cover_cache) > 40:                     # не копим; показанную оставляем
            keep = self.cover_cache.get(self.cover_want)
            self.cover_cache.clear()
            if keep is not None:
                self.cover_cache[self.cover_want] = keep
        self.cover_cache[url] = photo
        if url == self.cover_want:
            self.draw_cover(photo)

    def set_now(self, track):
        """Карточка «Сейчас звучит»: название, исполнитель, плеер, обложка, полоса времени."""
        if track:
            self.track_lbl.config(text=track["title"])
            extra = "  ·  " + track["album"] if track.get("album") else ""
            self.artist_lbl.config(text=(track["artist"] or "Неизвестный исполнитель") + extra)
            bits = [("видео · " if is_video(track) else "") + (track.get("app") or "")]
            if track.get("plays"):
                bits.append(track["plays"])
            self.app_lbl.config(text="  ·  ".join(b for b in bits if b))
            self.np = {"time": track.get("time") or 0, "length": track.get("length") or 0,
                       "playing": track.get("playing"), "at": time.monotonic()}
            self.show_cover(track.get("cover_url") or "")
        else:
            self.track_lbl.config(text="—")
            self.artist_lbl.config(text="")
            self.app_lbl.config(text="")
            self.np = None
            self.show_cover("")
        self.draw_progress()

    def draw_progress(self, force=False):
        cv = self.prog_cv
        np = self.np
        pos = length = 0
        if np:
            length = np["length"]
            pos = np["time"] + (time.monotonic() - np["at"] if np["playing"] else 0)
            if length > 0:
                pos = min(pos, length)
        sig = (bool(np), int(pos), length, cv.winfo_width())
        if sig == self.prog_sig and not force:
            return
        self.prog_sig = sig
        cv.delete("all")
        w = cv.winfo_width()
        if w < 20:
            return
        x0, x1, y = 5, w - 5, 7
        if not np:                                   # ничего не играет — полосы нет
            return
        cv.create_line(x0, y, x1, y, fill=C["line"], width=4, capstyle="round")
        fmt = lambda t: f"{int(t) // 60}:{int(t) % 60:02d}"
        if length > 0:
            xe = x0 + (x1 - x0) * (pos / length)
            if xe > x0:
                cv.create_line(x0, y, xe, y, fill=C["blue"] if np["playing"] else C["muted"],
                               width=4, capstyle="round")
            cv.create_oval(xe - 5, y - 5, xe + 5, y + 5, fill=C["cream"], outline="")
            cv.create_text(x1, y + 13, text=fmt(length), anchor="e", fill=C["muted"], font=(SANS, 8))
        cv.create_text(x0, y + 13, text=fmt(pos), anchor="w", fill=C["muted"], font=(SANS, 8))

    def set_state(self, state, text):
        label, col = self.STATES.get(state, self.STATES["off"])
        tint = "#%02x%02x%02x" % tuple(int(p + (c - p) * 0.22) for p, c in zip(_hex(C["panel"]), _hex(col)))
        img = ui_image("pill", w=100, h=22, color=tint, dot=col)
        if img is not None:
            self.badge.config(image=img, text="   " + label, fg=C["cream"])
        else:
            self.badge.config(image="", text="●  " + label, fg=col)
        if time.time() < self.flash_until:        # «Скопировано…» повисит пару секунд
            return
        self.status_lbl.config(text=text)

    def flash(self, text, sec=4):
        """Сообщение в строке состояния, которое рабочий поток не затрёт сразу."""
        self.flash_until = time.time() + sec
        self.status_lbl.config(text=text)

    # ── вкладки ──
    def build_tabs(self):
        """Вкладки — сегменты в одной плашке; выбранная залита синим."""
        wrap = tk.Frame(self.body, bg=C["line"], padx=1, pady=1)
        wrap.pack(fill="x", padx=16, pady=(4, 0))
        bar = tk.Frame(wrap, bg=C["panel"], padx=3, pady=3)
        bar.pack(fill="x")
        self.tab_btns, self.tabs = {}, {}
        self.active_tab = ""
        tabs = (("main", "Главное"), ("status", "Статус"), ("buttons", "Вид"),
                ("sources", "Источники"), ("hide", "Скрытие"), ("history", "История"))
        for i, (key, title) in enumerate(tabs):
            lbl = tk.Label(bar, text=title, bg=C["panel"], fg=C["muted"], font=(SANS, 10),
                           padx=4, pady=5, cursor="hand2")
            lbl.grid(row=0, column=i, sticky="nsew", padx=1)
            bar.columnconfigure(i, weight=1, uniform="tab")
            lbl.bind("<Button-1>", lambda e, k=key: self.show_tab(k))
            lbl.bind("<Enter>", lambda e, k=key: k != self.active_tab and self.tab_btns[k].config(
                fg=C["cream"], bg=C["hover"]))
            lbl.bind("<Leave>", lambda e, k=key: k != self.active_tab and self.tab_btns[k].config(
                fg=C["muted"], bg=C["panel"]))
            self.tab_btns[key] = lbl

        holder = tk.Frame(self.body, bg=C["bg"])
        holder.pack(fill="both", expand=True, padx=16, pady=(8, 14))
        self.tabs["main"] = self.build_main_tab(holder)
        self.tabs["status"] = self.build_status_tab(holder)
        self.tabs["buttons"] = self.build_buttons_tab(holder)
        self.tabs["sources"] = self.build_sources_tab(holder)
        self.tabs["hide"] = self.build_hide_tab(holder)
        self.tabs["history"] = self.build_history_tab(holder)
        self.render_preview()
        self.show_tab("main")

    def show_tab(self, key):
        for k, f in self.tabs.items():
            f.pack_forget()
            self.tab_btns[k].config(fg=C["muted"], bg=C["panel"], font=(SANS, 10))
        self.tabs[key].pack(fill="both", expand=True)
        self.tab_btns[key].config(fg="#ffffff", bg=C["accent"], font=(SANS, 10, "bold"))
        self.active_tab = key
        if key == "history":
            self.refresh_history()
        elif key == "status":
            self.refresh_presets()
        self.after_idle(self.layout_scroll)

    def entry(self, master, var, width=22):
        return tk.Entry(master, textvariable=var, width=width, font=(SANS, 10), bg=C["input"],
                        fg=C["cream"], insertbackground=C["glow"], relief="flat",
                        highlightthickness=1, highlightbackground=C["line"], highlightcolor=C["blue"])

    def build_main_tab(self, holder):
        outer, box = frame_box(holder, "Договор с Discord")
        row = tk.Frame(box, bg=C["panel"])
        row.pack(fill="x")
        tk.Label(row, text="Application ID", bg=C["panel"], fg=C["cream"], font=(SANS, 10)).pack(side="left")
        self.id_var = tk.StringVar(value=self.cfg["client_id"])
        self.entry(row, self.id_var).pack(side="left", padx=8, ipady=3, fill="x", expand=True)
        PButton(row, "Подключить по шагам", self.open_setup).pack(side="left")

        tk.Frame(box, bg=C["line"], height=1).pack(fill="x", pady=10)
        self.tg_fcover = PToggle(box, "Обложка из самого файла (MP3 Плеер, VLC)",
                                 self.cfg.get("file_covers", True), self.save_opts)
        self.tg_cover = PToggle(box, "Искать обложки альбомов в интернете", self.cfg["covers"], self.save_opts)
        self.tg_ytm = PToggle(box, "Искать трек на YouTube Music (обложка и ссылка в названии)",
                              self.cfg.get("ytmusic", True), self.save_opts)
        self.tg_anime = PToggle(box, "Песни из аниме: «OP 1 · Магическая битва» (AnimeThemes)",
                                self.cfg.get("anime_songs", True), self.save_opts)
        self.tg_ffirst = PToggle(box, "Сначала обложка из файла, iTunes — запасной",
                                 self.cfg.get("cover_order", "itunes") == "file", self.save_opts)
        self.tg_pause = PToggle(box, "Показывать, когда на паузе", self.cfg["show_paused"], self.save_opts)
        self.tg_auto = PToggle(box, "Запускать вместе с Windows", self.cfg["autostart"], self.save_opts)
        for t in (self.tg_fcover, self.tg_cover, self.tg_ytm, self.tg_anime, self.tg_ffirst, self.tg_pause,
                  self.tg_auto):
            t.pack(fill="x", pady=2)

        drow = tk.Frame(box, bg=C["panel"])
        drow.pack(fill="x", pady=(8, 0))
        tk.Label(drow, text="Показывать новый трек через", bg=C["panel"], fg=C["cream"],
                 font=(SANS, 10)).pack(side="left")
        self.delay_var = tk.StringVar(value=str(self.cfg.get("show_delay", 10)))
        sp = tk.Spinbox(drow, from_=0, to=60, width=4, textvariable=self.delay_var, font=(SANS, 10),
                        bg=C["input"], fg=C["cream"], buttonbackground=C["panel2"], relief="flat",
                        insertbackground=C["glow"], highlightthickness=1, highlightbackground=C["line"],
                        command=self.save_delay)
        sp.pack(side="left", padx=6)
        sp.bind("<KeyRelease>", lambda e: self.save_delay())
        tk.Label(drow, text="с   (0 — сразу)", bg=C["panel"], fg=C["muted"], font=(SANS, 9)).pack(side="left")

        prow = tk.Frame(box, bg=C["panel"])
        prow.pack(fill="x", pady=(6, 0))
        tk.Label(prow, text="Убирать паузу из статуса через", bg=C["panel"], fg=C["cream"],
                 font=(SANS, 10)).pack(side="left")
        self.pause_var = tk.StringVar(value=str(self.cfg.get("pause_hide_min", 10)))
        sp = tk.Spinbox(prow, from_=0, to=240, width=4, textvariable=self.pause_var, font=(SANS, 10),
                        bg=C["input"], fg=C["cream"], buttonbackground=C["panel2"], relief="flat",
                        insertbackground=C["glow"], highlightthickness=1, highlightbackground=C["line"],
                        command=self.save_pause_hide)
        sp.pack(side="left", padx=6)
        sp.bind("<KeyRelease>", lambda e: self.save_pause_hide())
        tk.Label(prow, text="мин   (0 — никогда)", bg=C["panel"], fg=C["muted"], font=(SANS, 9)).pack(side="left")

        tk.Frame(box, bg=C["line"], height=1).pack(fill="x", pady=(12, 0))
        section(box, "ТЕКСТ ПЕСНИ В СТАТУСЕ")
        lrow = tk.Frame(box, bg=C["panel"])
        lrow.pack(fill="x", pady=(4, 0))
        self.lyr_toggles = {}
        for key, text in (("off", "Выкл"), ("state", "Вместо строки 2"), ("details", "Вместо строки 1")):
            t = PToggle(lrow, text, self.cfg.get("lyrics", "off") == key, lambda k=key: self.set_lyrics(k), radio=True)
            t.pack(side="left", padx=(0, 14))
            self.lyr_toggles[key] = t
        tk.Label(box, text="Строчки из MP3 Плеера или с lrclib.net. Discord меняет статус не чаще раза "
                           "в ~4 с, поэтому быстрые строки идут по две-три сразу («строка / следующая») — "
                           "текст не отстаёт от песни.",
                 bg=C["panel"], fg=C["muted"], font=(SANS, 8), wraplength=470,
                 justify="left").pack(anchor="w", pady=(2, 0))
        self.tg_romaji = PToggle(box, "Японские песни — латиницей (ромадзи), чтобы друзья прочли",
                                 self.cfg.get("romaji", True), self.save_romaji)
        self.tg_romaji.pack(anchor="w", pady=(6, 0))

        tk.Frame(box, bg=C["line"], height=1).pack(fill="x", pady=10)
        PButton(box, "⚙  Настроить VLC", self.setup_vlc).pack(fill="x")
        tk.Label(box, text="Закрой VLC и нажми один раз — появятся время трека, альбом и пауза.",
                 bg=C["panel"], fg=C["muted"], font=(SANS, 8), wraplength=400,
                 justify="left").pack(anchor="w", pady=(4, 0))
        return outer

    def build_buttons_tab(self, holder):
        outer, box = frame_box(holder, "Кнопки под статусом")
        tk.Label(box, text="Друзья нажмут — и откроется поиск трека.\n"
                           "Сам ты свои кнопки в Discord не увидишь — так он устроен.",
                 bg=C["panel"], fg=C["muted"], font=(SANS, 9), justify="left").pack(anchor="w")
        names = [v[0] for v in BUTTONS.values()]
        self.btn_vars = []
        cur = (self.cfg.get("buttons") or []) + ["none", "none"]
        for i in range(2):
            row = tk.Frame(box, bg=C["panel"])
            row.pack(fill="x", pady=(10 if i == 0 else 4, 0))
            tk.Label(row, text=str(i + 1), bg=C["panel"], fg=C["gold"],
                     font=(SANS, 11, "bold"), width=3).pack(side="left")
            var = tk.StringVar(value=BUTTONS.get(cur[i], BUTTONS["none"])[0])
            om = tk.OptionMenu(row, var, *names, command=lambda _: self.save_buttons())
            om.config(bg=C["panel2"], fg=C["cream"], activebackground=C["hover"],
                      activeforeground=C["cream"], font=(SANS, 10), relief="flat", indicatoron=False,
                      highlightthickness=1, highlightbackground=C["line"], width=24, anchor="w",
                      padx=10, pady=5, cursor="hand2")
            om["menu"].config(bg=C["panel2"], fg=C["cream"], activebackground=C["blue"],
                              activeforeground=C["bg"], font=(SANS, 10))
            om.pack(side="left", fill="x", expand=True)
            arrow = tk.Label(row, text="▾", bg=C["panel2"], fg=C["muted"], font=(SANS, 10), padx=8,
                             highlightthickness=1, highlightbackground=C["line"], cursor="hand2")
            arrow.pack(side="left", fill="y")
            arrow.bind("<Button-1>", lambda e, w=om: w.event_generate("<Button-1>"))
            self.btn_vars.append(var)

        tk.Frame(box, bg=C["line"], height=1).pack(fill="x", pady=(12, 0))
        section(box, "КАРТИНКА, ЕСЛИ ОБЛОЖКА НЕ НАШЛАСЬ")
        row = tk.Frame(box, bg=C["panel"])
        row.pack(fill="x", pady=(6, 0))
        self.fb_var = tk.StringVar(value=self.cfg.get("fallback_image", ""))
        self.entry(row, self.fb_var).pack(side="left", ipady=3, fill="x", expand=True)
        PButton(row, "OK", self.save_fallback).pack(side="left", padx=(8, 4))
        PButton(row, "?", self.help_image).pack(side="left")
        tk.Label(box, text="имя картинки из Discord (например  logo) или ссылка https://…  ·  пусто — без картинки",
                 bg=C["panel"], fg=C["muted"], font=(SANS, 8), wraplength=460, justify="left").pack(anchor="w", pady=(2, 0))

        tk.Frame(box, bg=C["line"], height=1).pack(fill="x", pady=12)
        head = tk.Frame(box, bg=C["panel"])
        head.pack(fill="x")
        tk.Frame(head, bg=C["blue"], width=3, height=12).pack(side="left", padx=(0, 7))
        tk.Label(head, text="ЗНАЧОК В УГЛУ ОБЛОЖКИ", bg=C["panel"], fg=C["gold"],
                 font=(SANS, 8, "bold")).pack(side="left")
        PButton(head, "?", self.help_icons).pack(side="right")
        self.badge_toggles = {}
        for key, text in (("none", "Без значка"), ("logo", "Мой логотип"),
                          ("app", "Значок приложения, где играет (Spotify, VLC…)")):
            t = PToggle(box, text, self.cfg.get("badge") == key, lambda k=key: self.set_badge(k), radio=True)
            t.pack(fill="x", pady=1)
            self.badge_toggles[key] = t
        row = tk.Frame(box, bg=C["panel"])
        row.pack(fill="x", pady=(6, 0))
        tk.Label(row, text="Сайт, если ссылка не нашлась", bg=C["panel"], fg=C["cream"],
                 font=(SANS, 9)).pack(side="left")
        self.browser_var = tk.StringVar(value=self.cfg.get("browser_icon", "youtube"))
        self.entry(row, self.browser_var, 12).pack(side="left", padx=8, ipady=2)
        PButton(row, "OK", self.save_fallback).pack(side="left")
        return outer

    # ── вкладка «Статус» ──
    SAMPLE = {"title": "Группа крови", "artist": "Кино", "album": "Группа крови",
              "app": "Spotify", "playing": True, "time": 75, "length": 287,
              "fav": "♥", "ab": "", "skin": "Флешка", "plays": "в 7-й раз"}

    # заготовки: (ключ, название, верхняя строка, нижняя строка, подсказка на обложке, что под ником)
    STATUS_PRESETS = (
        ("classic", "Название и исполнитель", "{title}", "{artist}", "{album}", "state"),
        ("artist_first", "Исполнитель — название", "{artist} — {title}", "{album}", "{album}", "details"),
        ("with_album", "С альбомом", "{title}", "{artist} · {album}", "{album}", "state"),
        ("with_app", "С названием плеера", "{title}", "{artist} · {app}", "{album}", "state"),
        ("fav", "С сердечком для любимых", "{fav} {title}", "{artist}", "{album}", "state"),
        ("plays", "Со счётчиком", "{title}", "{artist} · {plays}", "{album}", "state"),
        ("minimal", "Только название", "{title}", "{app}", "{artist}", "details"),
    )
    LIST_LABELS = (("state", "нижнюю строку"), ("details", "верхнюю строку"), ("name", "имя приложения"))

    def current_preset(self):
        c = self.cfg
        for key, _n, d, st, lg, ls in self.STATUS_PRESETS:
            if (c.get("fmt_details"), c.get("fmt_state"), c.get("fmt_large"), c.get("list_shows", "state")) \
                    == (d, st, lg, ls):
                return key
        return "custom"

    def build_status_tab(self, holder):
        outer, box = frame_box(holder, "Как выглядит статус")
        tk.Label(box, text="Выбери вариант — применится сразу:", bg=C["panel"], fg=C["muted"],
                 font=(SANS, 9)).pack(anchor="w", pady=(0, 4))
        grid = tk.Frame(box, bg=C["panel"])
        grid.pack(fill="x")
        self.preset_cards = {}
        t = self.sample_track()
        for i, (key, name, d, st, _lg, _ls) in enumerate(self.STATUS_PRESETS):
            card = tk.Frame(grid, bg=C["panel2"], padx=12, pady=8, cursor="hand2",
                            highlightthickness=1, highlightbackground=C["line"])
            card.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0 if i % 2 == 0 else 6, 0), pady=3)
            title = tk.Label(card, text=name, bg=C["panel2"], fg=C["cream"], font=(SANS, 10, "bold"),
                             anchor="w", cursor="hand2")
            title.pack(fill="x")
            ex = tk.Label(card, text="", bg=C["panel2"], fg=C["muted"], font=(SANS, 8), anchor="w",
                          justify="left", cursor="hand2")
            ex.pack(fill="x")
            for w in (card, title, ex):
                w.bind("<Button-1>", lambda e, k=key: self.apply_status_preset(k))
            self.preset_cards[key] = (card, title, ex)
        grid.columnconfigure(0, weight=1, uniform="preset")
        grid.columnconfigure(1, weight=1, uniform="preset")

        section(box, "ТАК УВИДЯТ ДРУЗЬЯ", pady=(12, 6))
        self.preview = tk.Frame(box, bg="#2b2d31", padx=10, pady=8)
        self.preview.pack(fill="x")

        # свой вариант — свёрнут
        self.custom_btn = tk.Label(box, text="", bg=C["panel"], fg=C["glow"], font=(SANS, 9, "underline"),
                                   cursor="hand2", anchor="w")
        self.custom_btn.pack(anchor="w", pady=(10, 0))
        self.custom_btn.bind("<Button-1>", lambda e: self.toggle_custom())
        self.custom_box = tk.Frame(box, bg=C["panel"])
        self.tpl_vars = {}
        self.focused_tpl = None
        for key, label in (("fmt_details", "Верхняя строка"), ("fmt_state", "Нижняя строка"),
                           ("fmt_large", "Подсказка на обложке")):
            row = tk.Frame(self.custom_box, bg=C["panel"])
            row.pack(fill="x", pady=2)
            tk.Label(row, text=label, bg=C["panel"], fg=C["cream"], font=(SANS, 9),
                     width=19, anchor="w").pack(side="left")
            var = tk.StringVar(value=self.cfg.get(key, DEFAULT_CFG[key]))
            e = self.entry(row, var)
            e.pack(side="left", fill="x", expand=True, ipady=2)
            e.bind("<FocusIn>", lambda ev, w=e: setattr(self, "focused_tpl", w))
            e.bind("<KeyRelease>", lambda ev: self.render_preview())
            self.tpl_vars[key] = var
        chips = tk.Frame(self.custom_box, bg=C["panel"])
        chips.pack(fill="x", pady=(4, 0))
        tk.Label(chips, text="вставить:", bg=C["panel"], fg=C["muted"], font=(SANS, 8)).pack(side="left")
        for k, nice in (("title", "название"), ("artist", "исполнитель"), ("album", "альбом"),
                        ("app", "плеер"), ("fav", "♥"), ("lyrics", "текст"), ("ab", "A–B"), ("skin", "скин"),
                        ("plays", "который раз")):
            c = tk.Label(chips, text=nice, bg=C["panel2"], fg=C["glow"], font=(SANS, 8), padx=6, cursor="hand2")
            c.pack(side="left", padx=2)
            c.bind("<Button-1>", lambda ev, k=k: self.insert_placeholder(k))
        lrow = tk.Frame(self.custom_box, bg=C["panel"])
        lrow.pack(fill="x", pady=(8, 0))
        tk.Label(lrow, text="Под ником в списке:", bg=C["panel"], fg=C["cream"], font=(SANS, 9)).pack(side="left")
        self.list_toggles = {}
        for key, text in self.LIST_LABELS:
            tg = PToggle(lrow, text, self.cfg.get("list_shows", "state") == key,
                         lambda k=key: self.set_list_shows(k), radio=True)
            tg.pack(side="left", padx=(10, 0))
            self.list_toggles[key] = tg
        PButton(self.custom_box, "Сохранить свой вариант", self.save_templates, accent=True).pack(fill="x", pady=(8, 0))
        self.custom_open = self.current_preset() == "custom"
        self.refresh_presets()
        return outer

    def sample_track(self):
        t = dict(self.SAMPLE)
        if self.current:
            t.update({k: self.current.get(k, "") or t.get(k, "") for k in ("title", "artist", "album", "app", "plays")})
        t["fav"] = "♥"
        return t

    def refresh_presets(self):
        if not hasattr(self, "preset_cards"):
            return
        cur = self.current_preset()
        t = self.sample_track()
        for key, name, d, st, _lg, _ls in self.STATUS_PRESETS:
            card, title, ex = self.preset_cards[key]
            on = key == cur
            bg = "#14295e" if on else C["panel2"]
            for w in (card, title, ex):
                w.config(bg=bg)
            card.config(highlightbackground=C["blue"] if on else C["line"])
            title.config(text=("✓  " if on else "") + name)
            ex.config(text=(render_tpl(d, t) or t["title"])[:38] + "\n" + (render_tpl(st, t) or "")[:38],
                      fg=C["cream"] if on else C["muted"])
        self.custom_btn.config(text=("▾ Свой вариант (выбран)" if cur == "custom" else "▾ Свой вариант")
                               if self.custom_open else
                               ("▸ Свой вариант (выбран) — настроить" if cur == "custom" else "▸ Свой вариант…"))
        if self.custom_open:
            self.custom_box.pack(fill="x", pady=(4, 0))
        else:
            self.custom_box.pack_forget()
        self.render_preview()

    def toggle_custom(self):
        self.custom_open = not self.custom_open
        self.refresh_presets()

    def apply_status_preset(self, key):
        p = next(x for x in self.STATUS_PRESETS if x[0] == key)
        _k, name, d, st, lg, ls = p
        self.cfg.update(fmt_details=d, fmt_state=st, fmt_large=lg, list_shows=ls)
        for k, v in (("fmt_details", d), ("fmt_state", st), ("fmt_large", lg)):
            self.tpl_vars[k].set(v)
        for k, tg in self.list_toggles.items():
            tg.value = (k == ls)
            tg.render()
        self.push_cfg()
        self.status_lbl.config(text=f"Статус: «{name}»")
        self.refresh_presets()

    def insert_placeholder(self, key):
        e = self.focused_tpl
        if not e:
            return
        e.insert("insert", "{" + key + "}")
        e.focus_set()
        self.render_preview()

    def preview_cfg(self):
        c = dict(self.cfg)
        for k, v in getattr(self, "tpl_vars", {}).items():
            c[k] = v.get()
        return c

    def render_preview(self):
        if not hasattr(self, "preview"):
            return
        for w in self.preview.winfo_children():
            w.destroy()
        t = dict(self.SAMPLE)
        if self.current:
            t.update({k: self.current.get(k, "") for k in ("title", "artist", "album", "app", "fav", "ab", "skin")})
            t["plays"] = self.current.get("plays") or t["plays"]
        cfg = self.preview_cfg()
        t["lyrics"] = "строчка текста песни" if cfg.get("lyrics", "off") != "off" else ""
        details = render_tpl(cfg["fmt_details"], t) or t["title"]
        state = render_tpl(cfg["fmt_state"], t) or t["artist"] or t["app"]
        if cfg.get("lyrics", "off") == "details":
            details = "♪ " + t["lyrics"]
        elif cfg.get("lyrics", "off") == "state":
            state = "♪ " + t["lyrics"]
        large = render_tpl(cfg["fmt_large"], t) or t["app"]
        shown = {"state": state, "details": details, "name": "<имя приложения в Discord>"}
        D_BG, D_FG, D_MUT = "#2b2d31", "#f2f3f5", "#b5bac1"

        tk.Label(self.preview, text="под ником: Слушает " + shown[cfg.get("list_shows", "state")],
                 bg=D_BG, fg=D_MUT, font=(SANS, 8, "italic"), anchor="w").pack(fill="x")
        body = tk.Frame(self.preview, bg=D_BG)
        body.pack(fill="x", pady=(4, 0))
        art = tk.Canvas(body, width=58, height=58, bg="#1e1f22", highlightthickness=0)
        art.pack(side="left", anchor="n")
        art.create_text(29, 29, text="♪", fill=D_MUT, font=(SANS, 20))
        if cfg.get("badge", "none") != "none":
            art.create_oval(40, 40, 56, 56, fill=C["blue"], outline=D_BG, width=2)
        txt = tk.Frame(body, bg=D_BG)
        txt.pack(side="left", fill="x", expand=True, padx=(10, 0))
        for text, font, fg in ((details, (SANS, 10, "bold"), D_FG), (state, (SANS, 9), D_FG),
                               (f"на обложке: {large}", (SANS, 8), D_MUT),
                               ("1:15 ━━━━━─────── 4:47", (SANS, 8), D_MUT)):
            tk.Label(txt, text=text[:60], bg=D_BG, fg=fg, font=font, anchor="w").pack(fill="x")
        for bid in self.cfg.get("buttons", []):
            if bid in BUTTONS and bid != "none":
                tk.Label(self.preview, text=BUTTONS[bid][1], bg="#4e5058", fg=D_FG,
                         font=(SANS, 9, "bold"), pady=4).pack(fill="x", pady=(5, 0))

    def set_list_shows(self, key):
        for k, t in self.list_toggles.items():
            t.value = (k == key)
            t.render()
        self.cfg["list_shows"] = key
        self.push_cfg()
        self.refresh_presets()

    def save_templates(self):
        for k, v in self.tpl_vars.items():
            tpl = v.get().strip()
            try:
                tpl.format_map(_Blank())
            except (ValueError, IndexError):
                messagebox.showwarning(APP_NAME, f"Ошибка в шаблоне: {tpl}\nПроверь фигурные скобки.")
                return
            self.cfg[k] = tpl
        self.push_cfg()
        self.status_lbl.config(text="Свой вариант статуса сохранён")
        self.refresh_presets()

    def reset_templates(self):
        for k, v in self.tpl_vars.items():
            v.set(DEFAULT_CFG[k])
        self.save_templates()
        self.render_preview()

    # ── вкладка «История» ──
    PERIODS = (("today", "Сегодня", 0), ("week", "Неделя", 7), ("month", "Месяц", 30), ("year", "Год", 365),
               ("all", "Всё время", None))

    def build_history_tab(self, holder):
        outer, box = frame_box(holder, None)
        top = tk.Frame(box, bg=C["panel"])
        top.pack(fill="x")
        self.period_lbls = {}
        for key, title, _ in self.PERIODS:
            l = tk.Label(top, text=title, bg=C["panel"], fg=C["muted"], font=(SERIF, 10),
                         padx=8, pady=2, cursor="hand2")
            l.pack(side="left")
            l.bind("<Button-1>", lambda e, k=key: self.set_period(k))
            self.period_lbls[key] = l
        self.hist_sum = tk.Label(box, text="", bg=C["panel"], fg=C["glow"], font=(SANS, 11),
                                 anchor="w")
        self.hist_sum.pack(fill="x", pady=(8, 4))
        cols = tk.Frame(box, bg=C["panel"])
        cols.pack(fill="x")
        cols.columnconfigure(0, weight=1, uniform="c")
        cols.columnconfigure(1, weight=1, uniform="c")
        self.hist_artists = tk.Frame(cols, bg=C["panel"])
        self.hist_tracks = tk.Frame(cols, bg=C["panel"])
        self.hist_artists.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.hist_tracks.grid(row=0, column=1, sticky="nsew")

        section(box, "Недавно", pady=(14, 4))
        self.hist_recent = tk.Frame(box, bg=C["panel"])
        self.hist_recent.pack(fill="x")

        bot = tk.Frame(box, bg=C["panel"])
        bot.pack(fill="x", pady=(8, 0))
        PButton(bot, "Экспорт в CSV", self.export_history).pack(side="left", fill="x", expand=True, padx=(0, 6))
        PButton(bot, "Last.fm…", self.open_lastfm).pack(side="left", fill="x", expand=True)
        self.lfm_lbl = tk.Label(box, text="", bg=C["panel"], fg=C["muted"], font=(SANS, 8), anchor="e")
        self.lfm_lbl.pack(fill="x", pady=(4, 0))
        self.tg_digest = PToggle(box, "Итоги недели — уведомлением в начале недели",
                                 self.cfg.get("week_digest", True), self.save_digest_opt)
        self.tg_digest.pack(fill="x", pady=(4, 0))
        return outer

    def save_digest_opt(self):
        self.cfg["week_digest"] = self.tg_digest.value
        save_cfg(self.cfg)

    def set_period(self, key):
        self.hist_period = key
        self.refresh_history()

    def refresh_history(self):
        for k, l in self.period_lbls.items():
            on = k == self.hist_period
            l.config(fg=C["cream"] if on else C["muted"], bg=C["panel2"] if on else C["panel"],
                     font=(SERIF, 10, "bold" if on else "normal"))
        for f in (self.hist_artists, self.hist_tracks, self.hist_recent):
            for w in f.winfo_children():
                w.destroy()
        self.update_lfm_label()
        if not self.history:
            self.hist_sum.config(text="История недоступна")
            return
        days = {k: d for k, _, d in self.PERIODS}[self.hist_period]
        since = day_start() if days == 0 else int(time.time() - days * 86400) if days else 0
        count, secs, artists = self.history.totals(since)
        h, m = divmod(int(secs) // 60, 60)
        self.hist_sum.config(
            text=(f"{count} {plural(count, 'трек', 'трека', 'треков')}  ·  {h} ч {m} мин  ·  "
                  f"{artists} {plural(artists, 'исполнитель', 'исполнителя', 'исполнителей')}")
            if count else "Пока пусто — трек засчитывается после половины или 4 минут")
        self.fill_top(self.hist_artists, "ИСПОЛНИТЕЛИ", list(self.history.top_artists(since)))
        self.fill_top(self.hist_tracks, "ТРЕКИ",
                      [(t + (f" — {a}" if a else ""), n) for a, t, n in self.history.top_tracks(since)])
        self.fill_recent(self.history.recent(5))

    def fill_recent(self, rows):
        """Последние засчитанные треки; клик — скопировать «исполнитель — название»."""
        if not rows:
            tk.Label(self.hist_recent, text="—", bg=C["panel"], fg=C["muted"], font=(SANS, 9),
                     anchor="w").pack(fill="x")
            return
        for ts, artist, title in rows:
            line = f"{artist} — {title}" if artist else title
            row = tk.Frame(self.hist_recent, bg=C["panel"], cursor="hand2")
            row.pack(fill="x", pady=(1, 0))
            when = tk.Label(row, text=when_text(ts), bg=C["panel"], fg=C["muted"], font=(SANS, 8),
                            width=11, anchor="w", cursor="hand2")
            when.pack(side="left")
            name = tk.Label(row, text=line[:52] + ("…" if len(line) > 52 else ""), bg=C["panel"],
                            fg=C["cream"], font=(SANS, 9), anchor="w", cursor="hand2")
            name.pack(side="left", fill="x", expand=True)
            for w in (row, when, name):
                w.bind("<Button-1>", lambda e, t=line: self.copy_text(t))

    def fill_top(self, frame, title, rows):
        tk.Label(frame, text=title, bg=C["panel"], fg=C["gold"], font=(SERIF, 9, "bold"),
                 anchor="w").pack(fill="x", pady=(0, 2))
        top = max([n for _, n in rows] or [1])
        for i, (name, n) in enumerate(rows, 1):
            row = tk.Frame(frame, bg=C["panel"])
            row.pack(fill="x", pady=(3, 0))
            tk.Label(row, text=f"{i}", bg=C["panel"], fg=C["gold"], font=(SERIF, 10, "bold"),
                     width=2, anchor="w").pack(side="left")
            tk.Label(row, text=str(n), bg=C["panel"], fg=C["muted"], font=(SANS, 9)).pack(side="right")
            short = name[:24] + ("…" if len(name) > 24 else "")
            tk.Label(row, text=short, bg=C["panel"], fg=C["cream"], font=(SANS, 9),
                     anchor="w").pack(side="left", fill="x", expand=True)
            bar = tk.Frame(frame, bg=C["bg"], height=3)
            bar.pack(fill="x", padx=(22, 0))
            tk.Frame(bar, bg=C["red"] if i == 1 else C["blue"]).place(relwidth=n / top, relheight=1)

    def update_lfm_label(self):
        c = self.cfg
        if c.get("lastfm_session") and c.get("lastfm_on"):
            err = self.lastfm.last_error
            self.lfm_lbl.config(text=f"Last.fm: {c.get('lastfm_user')} ✓" + (f"  ·  {err}" if err else ""),
                                fg=C["err"] if err else C["glow"])
        else:
            self.lfm_lbl.config(text="Last.fm не подключён", fg=C["muted"])

    def export_history(self):
        if not self.history:
            return
        path = os.path.join(os.path.expanduser("~"), "Documents", "История музыки.csv")
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            n = self.history.export_csv(path)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Не получилось: {e}")
            return
        self.status_lbl.config(text=f"Сохранено записей: {n} → Документы")
        try:
            os.startfile(path)
        except Exception:
            pass

    def open_lastfm(self):
        LastFMDialog(self)

    def show_digest(self, manual=False):
        """Итоги прошлой недели: сами — один раз за неделю, из меню трея — когда попросишь."""
        if not self.history:
            return
        _s, _u, week = last_week()
        if not manual:
            if not (self.tray and self.cfg.get("week_digest", True)) or self.cfg.get("digest_week") == week:
                return
            self.cfg["digest_week"] = week
            save_cfg(self.cfg)
        try:
            text = week_digest(self.history)
        except Exception:
            text = None
        if not text:
            if manual:
                text = "За прошлую неделю почти ничего не засчитано — итогов пока нет."
            else:
                return
        if self.tray:
            self.tray.notify(text)
        else:
            messagebox.showinfo(APP_NAME, text)

    def build_sources_tab(self, holder):
        outer, box = frame_box(holder, "Откуда брать музыку")
        self.src_toggles = {}
        modes = (("auto", "Всё сразу — показывать то, что играет"),
                 ("vlc", "Только VLC"),
                 ("system", "Только приложения Windows (Spotify, браузер, AIMP…)"))
        for key, text in modes:
            t = PToggle(box, text, self.cfg.get("source_mode") == key,
                        lambda k=key: self.set_source_mode(k), radio=True)
            t.pack(fill="x", pady=2)
            self.src_toggles[key] = t
        if not HAS_SMTC:
            tk.Label(box, text="⚠ Нет модулей winrt — приложения Windows не видны.\n"
                               "Собери exe через build.bat, там они ставятся сами.",
                     bg=C["panel"], fg=C["err"], font=(SANS, 9), justify="left").pack(anchor="w", pady=(6, 0))

        tk.Frame(box, bg=C["line"], height=1).pack(fill="x", pady=(12, 0))
        section(box, "ЕСЛИ ИГРАЮТ И МУЗЫКА, И ВИДЕО")
        self.multi_toggles = {}
        for key, text in MULTI_MODES.items():
            t = PToggle(box, text, self.cfg.get("multi", "auto") == key, lambda k=key: self.set_multi(k), radio=True)
            t.pack(fill="x", pady=2)
            self.multi_toggles[key] = t
        vrow = tk.Frame(box, bg=C["panel"])
        vrow.pack(fill="x", pady=(4, 0))
        tk.Label(vrow, text="ID приложения для видео", bg=C["panel"], fg=C["cream"],
                 font=(SANS, 10)).pack(side="left")
        self.vid_var = tk.StringVar(value=self.cfg.get("client_id_video", ""))
        self.entry(vrow, self.vid_var).pack(side="left", padx=8, ipady=3, fill="x", expand=True)
        PButton(vrow, "OK", self.save_video_id).pack(side="left")
        PButton(vrow, "?", self.help_video_id).pack(side="left", padx=(4, 0))
        tk.Label(box, text="нужно только для «обе карточки»; переключать можно и из трея",
                 bg=C["panel"], fg=C["muted"], font=(SANS, 8)).pack(anchor="w", pady=(2, 0))

        tk.Frame(box, bg=C["line"], height=1).pack(fill="x", pady=(12, 0))
        section(box, "VPN ИЗ NEKOBOXP3R")
        self.tg_vpn = PToggle(box, "Показывать в Discord, что я в VPN (страна и время)",
                              self.cfg.get("vpn_card", True), self.save_vpn_opts)
        self.tg_vpn.pack(fill="x", pady=2)
        self.tg_vpn_srv = PToggle(box, "Показывать название сервера",
                                  self.cfg.get("vpn_show_server", True), self.save_vpn_opts)
        self.tg_vpn_srv.pack(fill="x", pady=2)
        self.tg_vpn_stats = PToggle(box, "Показывать пинг и сколько данных прошло (NekoBoxP3R 0.20.3+)",
                                    self.cfg.get("vpn_stats", True), self.save_vpn_opts)
        self.tg_vpn_stats.pack(fill="x", pady=2)
        self.tg_vpn_kind = PToggle(box, "VPN — не игра: «Соревнуется в…», отдельно от игр",
                                   self.cfg.get("vpn_not_game", True), self.save_vpn_opts)
        self.tg_vpn_kind.pack(fill="x", pady=2)
        nrow = tk.Frame(box, bg=C["panel"])
        nrow.pack(fill="x", pady=(4, 0))
        tk.Label(nrow, text="ID приложения для VPN", bg=C["panel"], fg=C["cream"],
                 font=(SANS, 10)).pack(side="left")
        self.vpn_var = tk.StringVar(value=self.cfg.get("client_id_vpn", ""))
        self.entry(nrow, self.vpn_var).pack(side="left", padx=8, ipady=3, fill="x", expand=True)
        PButton(nrow, "OK", self.save_vpn_id).pack(side="left")
        PButton(nrow, "?", self.help_vpn_id).pack(side="left", padx=(4, 0))
        tk.Label(box, text="отдельная карточка «Играет в NekoBoxP3R»: флаг страны, сервер, «прошло 00:42», клик → GitHub",
                 bg=C["panel"], fg=C["muted"], font=(SANS, 8)).pack(anchor="w", pady=(2, 0))

        tk.Frame(box, bg=C["line"], height=1).pack(fill="x", pady=10)
        row = tk.Frame(box, bg=C["panel"])
        row.pack(fill="x")
        tk.Label(row, text="Не брать из", bg=C["panel"], fg=C["cream"], font=(SANS, 10)).pack(side="left")
        self.ign_var = tk.StringVar(value=", ".join(self.cfg.get("ignore_apps", [])))
        self.entry(row, self.ign_var).pack(side="left", padx=8, ipady=3, fill="x", expand=True)
        PButton(row, "OK", self.save_ignore).pack(side="left")
        tk.Label(box, text="через запятую, например:  chrome, telegram",
                 bg=C["panel"], fg=C["muted"], font=(SANS, 8)).pack(anchor="w", pady=(2, 0))

        tk.Frame(box, bg=C["line"], height=1).pack(fill="x", pady=(12, 0))
        section(box, "СЕЙЧАС ВИЖУ")
        self.sessions_box = tk.Frame(box, bg=C["panel"])
        self.sessions_box.pack(fill="x", pady=(4, 0))
        self._sessions_shown = None
        self.render_sessions([])
        return outer

    def render_sessions(self, sessions):
        snapshot = (sessions, bool(self.worker))
        if snapshot == self._sessions_shown:
            return
        self._sessions_shown = snapshot
        for w in self.sessions_box.winfo_children():
            w.destroy()
        if not sessions:
            tk.Label(self.sessions_box, text="ничего не играет" if self.worker else "запусти, чтобы увидеть",
                     bg=C["panel"], fg=C["muted"], font=(SANS, 9, "italic")).pack(anchor="w")
            return
        for app, artist, title, playing in sessions[:6]:
            row = tk.Frame(self.sessions_box, bg=C["panel"])
            row.pack(fill="x", pady=1)
            tk.Label(row, text="●" if playing else "○", bg=C["panel"],
                     fg=C["ok"] if playing else C["muted"], font=(SANS, 9)).pack(side="left")
            tk.Label(row, text=app, bg=C["panel"], fg=C["glow"], font=(SANS, 9, "bold"),
                     width=13, anchor="w").pack(side="left", padx=(4, 0))
            line = f"{artist} — {title}" if artist else title
            tk.Label(row, text=line[:48] + ("…" if len(line) > 48 else ""), bg=C["panel"],
                     fg=C["cream"] if playing else C["muted"], font=(SANS, 9), anchor="w").pack(side="left")

    def set_source_mode(self, key):
        for k, t in self.src_toggles.items():
            t.value = (k == key)
            t.render()
        self.cfg["source_mode"] = key
        self.push_cfg()

    def set_multi(self, key):
        if key == "both" and not (self.cfg.get("client_id_video") or "").strip():
            self.show_window()
            self.help_video_id()
        for k, t in getattr(self, "multi_toggles", {}).items():
            t.value = (k == key)
            t.render()
        self.cfg["multi"] = key
        self.push_cfg()
        if self.tray:
            self.tray.refresh()

    def save_video_id(self):
        vid = self.vid_var.get().strip()
        if vid:
            vid, why = parse_app_id(vid)
            if not vid:
                messagebox.showwarning(APP_NAME, why)
                return
            self.vid_var.set(vid)
        if vid and vid == self.cfg.get("client_id", ""):
            messagebox.showwarning(APP_NAME, "Нужен ДРУГОЙ ID, не тот, что для музыки: "
                                             "Discord показывает одну карточку на приложение.")
            return
        self.cfg["client_id_video"] = vid
        if vid and self.cfg.get("multi") != "both":
            self.set_multi("both")
        else:
            self.push_cfg()
        self.status_lbl.config(text="ID для видео сохранён")

    def save_vpn_opts(self):
        self.cfg["vpn_card"] = self.tg_vpn.value
        self.cfg["vpn_show_server"] = self.tg_vpn_srv.value
        self.cfg["vpn_stats"] = self.tg_vpn_stats.value
        self.cfg["vpn_not_game"] = self.tg_vpn_kind.value
        if self.tg_vpn.value and not (self.cfg.get("client_id_vpn") or "").strip():
            self.show_window()
            self.help_vpn_id()
        self.push_cfg()
        if self.worker:
            self.worker.n_key = None

    def save_vpn_id(self):
        vid = self.vpn_var.get().strip()
        if vid:
            vid, why = parse_app_id(vid)
            if not vid:
                messagebox.showwarning(APP_NAME, why)
                return
            self.vpn_var.set(vid)
        if vid and vid in (self.cfg.get("client_id", ""), self.cfg.get("client_id_video", "")):
            messagebox.showwarning(APP_NAME, "Нужен ДРУГОЙ ID, не тот, что для музыки или видео: "
                                             "Discord показывает одну карточку на приложение.")
            return
        self.cfg["client_id_vpn"] = vid
        self.push_cfg()
        if self.worker:
            self.worker.n_key = None
        self.status_lbl.config(text="ID для VPN сохранён" if vid else "Карточка VPN выключена")

    def help_vpn_id(self):
        messagebox.showinfo("Карточка VPN из NekoBoxP3R",
            "Discord показывает одну карточку на одно приложение, поэтому для VPN нужно своё:\n\n"
            "1. discord.com/developers/applications → New Application → назови «NekoBoxP3R»\n"
            "   (будет «Соревнуется в NekoBoxP3R» — отдельно от игр).\n"
            "2. Скопируй его Application ID и вставь в поле «ID приложения для VPN» → OK.\n\n"
            "Карточка появляется, когда NekoBoxP3R подключён, и пропадает, когда отключаешься\n"
            "или закрываешь его. Показывает флаг и страну, сервер и режим, время подключения.\n"
            "Клик по названию, картинке или кнопке открывает репозиторий NekoBoxP3R на GitHub\n"
            "(кнопку видят друзья, ты в своём профиле её не видишь — так устроен Discord).\n\n"
            "Нужен NekoBoxP3R v0.19.0 или новее.")

    def help_video_id(self):
        messagebox.showinfo("Две карточки: музыка и видео",
            "Discord показывает одну карточку на одно приложение, поэтому для видео нужно второе:\n\n"
            "1. discord.com/developers/applications → New Application → назови «YouTube»\n"
            "   (это имя будет в строке «Смотрит YouTube»).\n"
            "2. Скопируй его Application ID и вставь в поле «ID приложения для видео» → OK.\n"
            "3. По желанию: Rich Presence → Art Assets — загрузи картинку с именем youtube;\n"
            "   она будет, если у ролика нет превью.\n\n"
            "Превью самого ролика плеер берёт из Windows (как в панели громкости).")

    def save_ignore(self):
        self.cfg["ignore_apps"] = [a.strip() for a in self.ign_var.get().split(",") if a.strip()]
        self.push_cfg()
        self.status_lbl.config(text="Список исключённых приложений сохранён")

    def build_hide_tab(self, holder):
        outer, box = frame_box(holder, "Невидимка и чёрный список")
        row = tk.Frame(box, bg=C["panel"])
        row.pack(fill="x")
        tk.Label(row, text="Горячая клавиша", bg=C["panel"], fg=C["cream"], font=(SANS, 10)).pack(side="left")
        self.hk_var = tk.StringVar(value=self.cfg["hotkey"])
        self.entry(row, self.hk_var, 14).pack(side="left", padx=8, ipady=3)
        PButton(row, "Применить", self.register_hotkey).pack(side="left")

        tk.Label(box, text="Не показывать никогда — по строке на правило:\n"
                           "• кусок названия/исполнителя, например  подкаст\n"
                           "• папка, например  D:\\Музыка\\Голосовые",
                 bg=C["panel"], fg=C["muted"], font=(SANS, 9), justify="left").pack(anchor="w", pady=(12, 4))
        self.bl_text = tk.Text(box, height=6, font=(SANS, 10), bg=C["input"], fg=C["cream"],
                               insertbackground=C["glow"], relief="flat", wrap="none",
                               highlightthickness=1, highlightbackground=C["line"],
                               highlightcolor=C["blue"])
        self.bl_text.pack(fill="both", expand=True)
        self.bl_text.insert("1.0", "\n".join(self.cfg.get("blacklist", [])))

        row2 = tk.Frame(box, bg=C["panel"])
        row2.pack(fill="x", pady=(8, 0))
        PButton(row2, "Сохранить список", self.save_blacklist).pack(side="left", fill="x", expand=True, padx=(0, 6))
        PButton(row2, "✕ Скрыть этот трек", self.blacklist_current).pack(side="left", fill="x", expand=True)

        tk.Label(box, text="Скрытые сайты — видео с них не попадёт ни в статус, ни в историю.\n"
                           "По строке: адрес (pornhub.com) или слово из названия сайта (rule34):",
                 bg=C["panel"], fg=C["muted"], font=(SANS, 9), justify="left").pack(anchor="w", pady=(14, 4))
        self.hs_text = tk.Text(box, height=5, font=(SANS, 10), bg=C["input"], fg=C["cream"],
                               insertbackground=C["glow"], relief="flat", wrap="none",
                               highlightthickness=1, highlightbackground=C["line"],
                               highlightcolor=C["blue"])
        self.hs_text.pack(fill="both", expand=True)
        self.hs_text.insert("1.0", "\n".join(hidden_sites(self.cfg)))
        self.tg_unknown = PToggle(box, "Пока сайт не определился — не показывать (если не определится, покажу,\nно только когда в Firefox не открыт скрытый сайт)",
                                  self.cfg.get("hide_unknown_sites", True), self.save_hidden_sites)
        self.tg_unknown.pack(anchor="w", pady=(6, 0))
        row3 = tk.Frame(box, bg=C["panel"])
        row3.pack(fill="x", pady=(6, 0))
        PButton(row3, "Сохранить сайты", self.save_hidden_sites).pack(side="left", fill="x", expand=True, padx=(0, 6))
        PButton(row3, "Как было", self.reset_hidden_sites).pack(side="left")
        return outer

    def save_hidden_sites(self, *_):
        lines = [l.strip() for l in self.hs_text.get("1.0", "end").splitlines() if l.strip()]
        self.cfg["hidden_sites"] = lines
        self.cfg["hide_unknown_sites"] = self.tg_unknown.value
        self.push_cfg()
        self.status_lbl.config(text=f"Скрытые сайты сохранены ({len(lines)})")

    def reset_hidden_sites(self):
        self.hs_text.delete("1.0", "end")
        self.hs_text.insert("1.0", "\n".join(HIDDEN_SITES_DEFAULT))
        self.save_hidden_sites()

    # ── действия ──
    def open_setup(self, note=""):
        """Мастер подключения к Discord (одно окно на программу)."""
        win = getattr(self, "setup_win", None)
        if win is not None and win.alive:
            win.come_forward()
            return win
        if self.state() in ("withdrawn", "iconic"):
            self.show_window()
        self.setup_win = SetupWizard(self, note)
        return self.setup_win

    def connect_with(self, cid):
        """Мастер проверил ID — запомнить и (пере)запустить показ статуса."""
        self.id_var.set(cid)
        if self.worker:
            self.toggle()                 # остановить со старым ID
        self.toggle()

    def push_cfg(self):
        save_cfg(self.cfg)
        if self.worker:
            self.worker.cfg = self.cfg
            self.worker.last_key = None      # перерисовать статус с новыми настройками

    def save_delay(self):
        try:
            v = max(0, min(60, int(self.delay_var.get())))
        except ValueError:
            return
        if v != self.cfg.get("show_delay"):
            self.cfg["show_delay"] = v
            save_cfg(self.cfg)

    def save_pause_hide(self):
        try:
            v = max(0, min(240, int(self.pause_var.get())))
        except ValueError:
            return
        if v != self.cfg.get("pause_hide_min"):
            self.cfg["pause_hide_min"] = v
            save_cfg(self.cfg)

    def save_romaji(self):
        self.cfg["romaji"] = self.tg_romaji.value
        self.push_cfg()

    def set_lyrics(self, key):
        for k, t in self.lyr_toggles.items():
            t.value = (k == key)
            t.render()
        self.cfg["lyrics"] = key
        self.push_cfg()
        self.render_preview()

    def save_opts(self):
        self.cfg["covers"] = self.tg_cover.value
        self.cfg["file_covers"] = self.tg_fcover.value
        self.cfg["cover_order"] = "file" if self.tg_ffirst.value else "itunes"
        self.cfg["ytmusic"] = self.tg_ytm.value
        self.cfg["anime_songs"] = self.tg_anime.value
        self.cfg["show_paused"] = self.tg_pause.value
        if self.tg_auto.value != self.cfg["autostart"]:
            try:
                set_autostart(self.tg_auto.value)
                self.cfg["autostart"] = self.tg_auto.value
            except Exception as e:
                messagebox.showerror(APP_NAME, f"Не удалось изменить автозапуск: {e}")
                self.tg_auto.value = self.cfg["autostart"]
                self.tg_auto.render()
        self.push_cfg()

    def save_buttons(self):
        by_name = {v[0]: k for k, v in BUTTONS.items()}
        self.cfg["buttons"] = [by_name.get(v.get(), "none") for v in self.btn_vars]
        self.render_preview()
        self.push_cfg()

    def save_blacklist(self, silent=False):
        lines = [l.strip() for l in self.bl_text.get("1.0", "end").splitlines() if l.strip()]
        self.cfg["blacklist"] = lines
        self.push_cfg()
        if not silent:
            self.status_lbl.config(text=f"Чёрный список сохранён ({len(lines)})")

    def blacklist_current(self):
        t = self.current
        if not t:
            messagebox.showinfo(APP_NAME, "Сейчас ничего не играет.")
            return
        rule = t.get("path") or t.get("filename") or t["title"]
        if not messagebox.askyesno(APP_NAME, f"Больше никогда не показывать:\n\n{rule}"):
            return
        text = self.bl_text.get("1.0", "end").rstrip()
        self.bl_text.delete("1.0", "end")
        self.bl_text.insert("1.0", (text + "\n" if text else "") + rule)
        self.save_blacklist()

    def register_hotkey(self, silent=False):
        if not user32:
            return
        if self.hotkey:
            self.hotkey.stop()
            self.hotkey = None
        combo = self.hk_var.get().strip() if hasattr(self, "hk_var") else self.cfg["hotkey"]
        hk = Hotkey(combo, lambda: self.q.put({"cmd": "toggle_hidden"}))
        hk.start()
        try:
            err = hk.result.get(timeout=2)
        except queue.Empty:
            err = "не удалось"
        if err:
            if not silent:
                messagebox.showwarning(APP_NAME, f"Горячая клавиша: {err}")
            return
        self.hotkey = hk
        self.cfg["hotkey"] = combo
        save_cfg(self.cfg)
        self.update_hk_hint()
        if not silent:
            self.status_lbl.config(text=f"Горячая клавиша: {combo}")

    def update_hk_hint(self):
        self.hk_hint.config(text=f"клик по названию — копировать  ·  невидимка — {self.cfg['hotkey']}  ·  "
                                 f"правый клик — на время")

    def save_fallback(self):
        self.cfg["fallback_image"] = self.fb_var.get().strip()
        self.cfg["browser_icon"] = self.browser_var.get().strip().lower()
        self.push_cfg()
        self.status_lbl.config(text="Картинки сохранены")

    def set_badge(self, key):
        for k, t in self.badge_toggles.items():
            t.value = (k == key)
            t.render()
        self.cfg["badge"] = key
        self.push_cfg()
        self.render_preview()

    def help_icons(self):
        messagebox.showinfo("Значки приложений",
            "Значок ставится сам, загружать ничего не нужно:\n\n"
            "• видео в браузере — значок сайта (YouTube, Twitch, VK…), по ссылке на ролик;\n"
            "• музыка — значок плеера: Spotify, Яндекс Музыка, VLC, AIMP, foobar2000, "
            "Apple Music, Deezer, VK, SoundCloud, MP3 Плеер.\n\n"
            "«Сайт, если ссылка не нашлась» — какой значок ставить для браузера, когда "
            "программа не знает, что за сайт (например youtube или twitch).\n"
            "Если значка для приложения нет — ставится твой логотип.")

    def open_cover_dialog(self):
        tr = self.current
        if not tr or not (tr.get("title") or tr.get("artist")):
            messagebox.showinfo("Своя обложка", "Сначала включи музыку — обложка задаётся для того, "
                                                "что сейчас играет.")
            return
        CoverDialog(self, tr)

    def set_custom_cover(self, track, image, scope):
        """image=None — убрать свою. scope: 'track' / 'album'."""
        cc = self.cfg.setdefault("custom_covers", {})
        t, a = cover_keys(track)
        if image is None:
            cc.pop(t, None)
            if a:
                cc.pop(a, None)
        else:
            if scope == "album" and a:
                cc[a] = image
                cc.pop(t, None)
            else:
                cc[t] = image
        self.cfg["cover_rev"] = self.cfg.get("cover_rev", 0) + 1      # статус обновится сразу
        save_cfg(self.cfg)

    def help_image(self):
        messagebox.showinfo("Своя картинка",
            "1. Открой discord.com/developers/applications → своё приложение\n"
            "2. Rich Presence → Art Assets → Add Image(s)\n"
            "3. Загрузи картинку (лучше 1024×1024) и назови её, например, logo\n"
            "4. Впиши это имя сюда и нажми OK.\n\n"
            "Discord показывает новую картинку не сразу — иногда через 10–15 минут.\n"
            "Можно вместо имени вставить прямую ссылку на картинку https://…")

    def on_minimize(self, event):
        if event.widget is self and self.tray and self.state() == "iconic":
            self.withdraw()

    def show_window(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def toggle_hidden(self):
        self.set_hidden(not self.hidden)

    def set_hidden(self, on, until=0):
        """Невидимка: until — до какого момента (time.time); 0 — пока не выключишь сам."""
        self.hidden = on
        self.hide_until = until if on else 0
        if self.worker:
            self.worker.hidden = self.hidden
            self.worker.hidden_until = self.hide_until
        till = time.strftime("%H:%M", time.localtime(self.hide_until)) if self.hide_until else ""
        self.hide_btn.config(text=(f"◑  Показать (до {till})" if till else "◑  Показывать")
                             if self.hidden else "◐  Невидимка")
        self.hide_btn.set_accent(False)
        self.hide_btn.config(bg="#3a2f66" if self.hidden else C["panel2"])
        self.hide_btn.base = "#3a2f66" if self.hidden else C["panel2"]
        if self.tray:
            self.tray.refresh()
        if not self.worker:
            self.set_state("hidden" if self.hidden else "off",
                           (f"Невидимка до {till}" if till else "Невидимка включена")
                           if self.hidden else "Остановлено")

    def hide_for(self, minutes):
        """Скрыть статус на время — потом он вернётся сам."""
        self.set_hidden(True, time.time() + minutes * 60)
        till = time.strftime("%H:%M", time.localtime(self.hide_until))
        self.flash(f"Невидимка до {till} — потом статус вернётся сам")

    def hide_menu(self, event):
        m = tk.Menu(self, tearoff=0, bg=C["panel2"], fg=C["cream"], activebackground=C["blue"],
                    activeforeground=C["bg"], font=(SANS, 10))
        for mins, text in HIDE_FOR:
            m.add_command(label="Скрыть " + text, command=lambda n=mins: self.hide_for(n))
        m.add_separator()
        m.add_command(label="Показывать" if self.hidden else "Скрыть, пока не включу",
                      command=lambda: self.set_hidden(not self.hidden))
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            m.grab_release()

    def copy_track(self):
        """«Исполнитель — Название» и ссылка — в буфер обмена, чтобы скинуть другу."""
        t = self.current
        text = share_text(t) if t else ""
        if not text:
            self.flash("Сейчас ничего не играет — копировать нечего")
            return
        self.copy_text(text)

    def copy_text(self, text):
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
        except Exception as e:
            self.flash(f"Не получилось скопировать: {e}")
            return
        msg = "Скопировано: " + text.replace("\n", "  ")
        self.flash(msg)
        if self.tray and self.state() in ("withdrawn", "iconic"):
            self.tray.notify(msg[:200])

    def setup_vlc(self):
        if vlc_is_running():
            messagebox.showwarning(APP_NAME, "Сначала закрой VLC, потом нажми ещё раз.")
            return
        try:
            configure_vlc(self.cfg["vlc_port"], self.cfg["vlc_password"])
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Не получилось: {e}")
            return
        messagebox.showinfo(APP_NAME,
            "Готово! Запусти VLC — теперь будут видны время трека, альбом и пауза.\n\n"
            "Если Windows спросит про брандмауэр — можно нажать «Отмена», "
            "интерфейс работает только на этом ПК.")

    def toggle(self):
        if self.worker:
            self.worker.stop()
            self.worker = None
            self.start_btn.config(text="▶  Начать")
            self.start_btn.set_accent(True)
            self.set_state("off", "Остановлено")
            self.set_now(None)
            self.current = None
            self.render_sessions([])
            if self.tray:
                self.tray.set_title(APP_NAME)
            return
        cid, why = parse_app_id(self.id_var.get())
        if not cid:
            self.show_tab("main")
            self.open_setup(why if self.id_var.get().strip() else "")
            return
        self.id_var.set(cid)
        self.cfg["client_id"] = cid
        self.save_blacklist(silent=True)
        self.worker = Worker(self.cfg, self.q, self.history, self.lastfm)
        self.worker.hidden = self.hidden
        self.worker.hidden_until = self.hide_until
        self.worker.start()
        self.start_btn.config(text="■  Остановить")
        self.start_btn.set_accent(False)
        self.set_state("idle", "Подключаюсь…")

    def poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                cmd = msg.get("cmd")
                if cmd == "toggle_hidden":
                    self.toggle_hidden()
                    continue
                if cmd == "hide_for":
                    self.hide_for(msg["min"])
                    if self.tray and self.state() in ("withdrawn", "iconic"):
                        self.tray.notify(f"Статус скрыт до "
                                         f"{time.strftime('%H:%M', time.localtime(self.hide_until))}")
                    continue
                if cmd == "copy":
                    self.copy_track()
                    continue
                if cmd == "cover_img":
                    self.got_cover(msg["url"], msg["img"])
                    continue
                if cmd == "digest":
                    self.show_digest(manual=True)
                    continue
                if cmd == "played":
                    if getattr(self, "active_tab", "") == "history":
                        self.refresh_history()
                    continue
                if cmd == "show":
                    self.show_window()
                    continue
                if cmd == "multi":
                    self.set_multi(msg["mode"])
                    continue
                if cmd == "quit":
                    self.quit_app()
                    return
                if cmd == "whats_new":
                    self.show_whats_new(max(0, self.build - 5), manual=True)
                    continue
                if cmd == "news":
                    self.news_window(msg["notes"], msg["title"])
                    continue
                if cmd == "check_update":
                    self.check_update(manual=msg.get("manual", False))
                    continue
                if cmd == "toggle_auto_update":
                    self.cfg["auto_update"] = not self.cfg.get("auto_update", True)
                    save_cfg(self.cfg)
                    if self.tray:
                        self.tray.refresh()
                    continue
                if cmd == "update_msg":
                    if self.tray and msg.get("text"):
                        self.tray.notify(msg["text"])
                    elif msg.get("text"):
                        messagebox.showinfo(APP_NAME, msg["text"])
                    if self.tray:
                        self.tray.refresh()
                    continue
                if cmd == "update_ready":
                    self.install_update(msg["path"], msg["build"])
                    return
                if not self.worker:
                    continue
                self.set_state(msg["state"], msg["text"])
                track = msg.get("track")
                self.current = track
                self.set_now(track)
                self.render_sessions(msg.get("sessions") or [])
                if self.tray:
                    if track and msg["state"] in ("live", "paused"):
                        line = f"{track['artist']} — {track['title']}" if track["artist"] else track["title"]
                        self.tray.set_title(("♪ " if track["playing"] else "⏸ ") + line)
                    elif self.hidden:
                        self.tray.set_title(APP_NAME + " — статус скрыт")
                    else:
                        self.tray.set_title(APP_NAME)
        except queue.Empty:
            pass
        if self.np and self.np["playing"]:
            self.draw_progress()                           # полоса времени бежит между сообщениями
        if self.hidden and self.hide_until and time.time() >= self.hide_until:
            self.set_hidden(False)                         # невидимка на время закончилась
            self.flash("Невидимка закончилась — статус снова виден")
            if self.tray and self.state() in ("withdrawn", "iconic"):
                self.tray.notify("Невидимка закончилась — статус снова виден.")
        if self.body.winfo_reqheight() != self.body_need:
            self.layout_scroll()
        self.after(200, self.poll)

    def remember_size(self):
        try:
            if (self.state() == "normal" and not getattr(self, "tb_restore", None)
                    and self.winfo_height() != self.cfg.get("window_h")):
                self.cfg["window_h"] = self.winfo_height()
                save_cfg(self.cfg)
        except Exception:
            pass

    def on_close(self):
        self.remember_size()
        if self.tray:                     # крестик прячет в трей
            self.withdraw()
            if not self.cfg.get("tray_hint_shown"):
                self.tray.notify("Я в трее возле часов. Правый клик — меню и выход.")
                self.cfg["tray_hint_shown"] = True
                save_cfg(self.cfg)
            return
        self.quit_app()

    # ------------------------------------------------------------ автообновление
    def update_menu_text(self):
        st = self.update_state
        if st.startswith("downloading"):
            return f"Скачиваю обновление… {st.split()[-1]}"
        if st == "checking":
            return "Проверяю обновления…"
        return f"Проверить обновления (сборка {self.build or '—'})"

    def check_whats_new(self):
        if not updater.can_update():
            return
        last = int(self.cfg.get("last_seen_build") or 0)
        self.cfg["last_seen_build"] = self.build
        save_cfg(self.cfg)
        if 0 < last < self.build:
            self.show_whats_new(last)

    def show_whats_new(self, after, manual=False):
        q = self.q

        def work():
            try:
                notes = updater.notes_since(UPDATE_REPO, after, self.build)
            except Exception as e:
                if manual:
                    q.put({"cmd": "update_msg", "text": f"Не удалось загрузить список изменений: {e}"})
                return
            if notes:
                q.put({"cmd": "news", "notes": notes,
                       "title": "Что нового" if manual else f"Обновлено до сборки {self.build}"})
            elif manual:
                q.put({"cmd": "update_msg", "text": "Список изменений пуст."})
        threading.Thread(target=work, daemon=True).start()

    def news_window(self, notes, title):
        w = tk.Toplevel(self)
        w.title(title)
        w.configure(bg=C["bg"])
        style_titlebar(w)
        w.attributes("-topmost", True)
        try:
            w.iconbitmap(resource("icon.ico"))
        except Exception:
            pass
        box = tk.Frame(w, bg=C["panel"], padx=16, pady=12, highlightthickness=1,
                       highlightbackground=C["line"])
        box.pack(fill="both", expand=True, padx=12, pady=12)
        tk.Label(box, text=title.upper(), bg=C["panel"], fg=C["gold"], font=(SERIF, 13, "bold"),
                 anchor="w").pack(fill="x")
        txt = tk.Text(box, bg=C["panel"], fg=C["cream"], relief="flat", wrap="word", width=54, height=14,
                      font=(SANS, 10), highlightthickness=0)
        txt.tag_configure("h", foreground=C["glow"], font=(SANS, 10, "bold"), spacing1=8)
        for build, text in notes:
            txt.insert("end", f"Сборка {build}\n", "h")
            for ln in text.splitlines():
                if ln.strip():
                    txt.insert("end", ("  " + ln if ln.startswith("•") else "  • " + ln) + "\n")
        txt.config(state="disabled")
        txt.pack(fill="both", expand=True, pady=(6, 8))
        row = tk.Frame(box, bg=C["panel"])
        row.pack(fill="x")
        PButton(row, "Все сборки на GitHub", lambda: webbrowser.open(
            f"https://github.com/{UPDATE_REPO}/releases")).pack(side="left")
        PButton(row, "Понятно", w.destroy, accent=True).pack(side="right")
        if self.state() in ("withdrawn", "iconic"):
            w.lift()

    def update_tick(self):
        if updater.can_update() and self.cfg.get("auto_update", True) \
                and updater.due(self.cfg.get("update_checked"), hours=6):
            self.check_update(manual=False)
        self.after(30 * 60 * 1000, self.update_tick)

    def check_update(self, manual=False):
        if not updater.can_update():
            if manual:
                messagebox.showinfo(APP_NAME, "Обновление работает только в собранной программе "
                                              "из релизов GitHub.")
            return
        if self.update_state in ("checking",) or self.update_state.startswith("downloading"):
            return
        self.update_state = "checking"
        threading.Thread(target=self._update_worker, args=(manual,), daemon=True).start()

    def _update_worker(self, manual):
        q = self.q
        try:
            rel = updater.latest(UPDATE_REPO, UPDATE_ASSET)
            self.cfg["update_checked"] = time.time()
            if not rel or rel["build"] <= self.build:
                self.update_state = "latest"
                if manual:
                    q.put({"cmd": "update_msg", "text": f"У тебя последняя версия (сборка {self.build})."})
                return
            if not manual and not self.cfg.get("auto_update", True):
                self.update_state = ""
                return
            q.put({"cmd": "update_msg", "text": f"Вышла сборка {rel['build']} — скачиваю и обновлюсь сам."})
            dest = os.path.join(updater.work_dir("MusicDiscord"), f"Music-Discord-{rel['build']}.exe")

            def prog(p):
                self.update_state = f"downloading {int(p)}%"
            updater.download(rel["url"], dest, rel["size"], prog)
            self.update_state = f"ready {rel['build']}"
            q.put({"cmd": "update_ready", "path": dest, "build": rel["build"]})
        except Exception as e:
            self.update_state = ""
            if manual:
                q.put({"cmd": "update_msg", "text": f"Не удалось проверить обновление: {updater.friendly_error(e)}"})

    def install_update(self, path, build):
        save_cfg(self.cfg)
        try:
            hidden = self.state() in ("withdrawn", "iconic")
            updater.apply_exe(path, "MusicDiscord",
                              restart_args=(["--minimized"] if hidden else []) + ["--updated"])
        except Exception as e:
            self.update_state = ""
            messagebox.showerror(APP_NAME, f"Не удалось обновиться: {e}")
            self.after(200, self.poll)
            return
        self.quit_app()

    def quit_app(self):
        try:
            os.remove(START_MARK)          # сам закрыли — это не падение
        except OSError:
            pass
        self.remember_size()
        if self.tray:
            self.tray.stop()
        if self.hotkey:
            self.hotkey.stop()
        if self.worker:
            self.worker.stop()
            self.worker.join(timeout=3)
        self.destroy()


def already_running():
    """Одна копия программы: именованный мьютекс Windows (освобождается сам при выходе)."""
    if sys.platform != "win32":
        return False
    try:
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = ctypes.wintypes.HANDLE
        globals()["_SINGLE_MUTEX"] = k32.CreateMutexW(None, False, "Local\\MusicDiscordMonitor")
        return k32.GetLastError() == 183           # ERROR_ALREADY_EXISTS
    except Exception:
        return False


if __name__ == "__main__":
    if "--autostart" in sys.argv:
        time.sleep(20)      # при входе в Windows: дождаться панели задач, сети и Discord
    if already_running() and "--updated" not in sys.argv:
        if "--autostart" not in sys.argv:
            try:
                ctypes.windll.user32.MessageBoxW(None, "Music → Discord уже запущен — он в трее (возле часов).",
                                                 "Music → Discord", 0x40)
            except Exception:
                pass
        sys.exit(0)
    install_crash_log()
    try:                                   # прошлый запуск упал в первые секунды — без своей полосы заголовка
        os.makedirs(CFG_DIR, exist_ok=True)
        build = str(updater.current_build() or "dev")
        if os.path.exists(START_MARK):
            with open(SAFE_FILE, "w") as f:              # до следующей сборки — там попробуем снова
                f.write(build)
            log_crash("безопасный режим", (RuntimeError, RuntimeError(
                "прошлый запуск закрылся в первые 15 секунд — стандартный заголовок Windows"), None))
        if os.path.exists(SAFE_FILE):
            with open(SAFE_FILE) as f:
                SAFE_TITLEBAR = f.read().strip() == build
        open(START_MARK, "w").close()
    except Exception:
        pass

    def started_ok():
        try:
            os.remove(START_MARK)
        except OSError:
            pass
    try:
        app = App()
        app.after(15000, started_ok)
        app.report_callback_exception = lambda *e: log_crash("окно", e)
        app.mainloop()
    except Exception:
        log_crash("запуск")
        raise
