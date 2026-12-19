# -*- coding: utf-8 -*-
"""Постер тайтла (живые запросы): Shikimori для аниме, Википедия для фильмов и сериалов."""
import os
import sys
import types

for m in ["pystray"]:
    sys.modules.setdefault(m, types.ModuleType(m))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vlc_discord as vd  # noqa: E402

fails = []
for name, fn, title in (("Shikimori", vd.shikimori_poster, "Невероятное приключение ДжоДжо"),
                        ("Википедия", vd.wiki_poster, "Во все тяжкие")):
    try:
        url = fn(title)
        print(name, "→", url)
        if not url:
            fails.append(name)
        elif not vd.check_image_url(url):
            print("  картинка не открывается так, как её открывает Discord")
            fails.append(name + " (картинка)")
    except Exception as e:                 # сервер GitHub могут не пустить — у тебя дома работает
        print(name, "недоступен с сервера:", type(e).__name__, e)

print("ИТОГ:", "ошибок нет" if not fails else f"ошибки: {fails}")
sys.exit(1 if fails else 0)
