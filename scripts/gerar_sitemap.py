#!/usr/bin/env python3
"""Sitemap final: varre site/ depois de todos os geradores."""
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
BASE = "https://cofreabertobrasil.com.br/"
hoje = datetime.now(ZoneInfo("America/Campo_Grande")).strftime("%Y-%m-%d")
urls = sorted(str(p.relative_to(SITE)).replace("index.html", "")
              for p in SITE.rglob("index.html"))
(SITE / "sitemap.xml").write_text(
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    + "".join(f"<url><loc>{BASE}{u}</loc><lastmod>{hoje}</lastmod></url>\n" for u in urls)
    + "</urlset>\n", encoding="utf-8")
print(f"sitemap {len(urls)} URLs")
