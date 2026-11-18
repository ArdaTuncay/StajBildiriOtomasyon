# StajBildiriOtomasyon — Ajan Kuralları

Telegram üzerinden seçili şehirlerdeki yazılım stajı ilanlarını, yazılım etkinliklerini ve faydalı haberleri bildiren bot.

- Mimari ve veri sözleşmeleri: `docs/RAPOR.md` (özellikle §4, §5, §7)
- Görev kartları ve dosya sahipliği: `docs/GOREVLER.md`

## Kurallar
- Python 3.12, async (`httpx`, `python-telegram-bot` v21+), lint `ruff`.
- Ortam: `python -m venv .venv` + `.venv\Scripts\python -m pip install -e ".[dev]"`.
  Testler: `.venv\Scripts\python -m pytest` · Lint: `.venv\Scripts\python -m ruff check .`
  Kontrol: `.venv\Scripts\python -m stajbot --check`
- Yalnızca görev kartında sahibi olduğun dosyaları değiştir. `models.py`, `collectors/base.py`, `db/schema.py` sözleşmedir; değiştirme, gerekirse gerekçesiyle raporla.
- Toplayıcılar yalnızca `list[RawItem]` döner; DB'ye yazmaz, Telegram'a mesaj göndermez.
- Tüm HTTP istekleri `collectors/http.py` içindeki `HttpClient` üzerinden yapılır (rate limit + robots.txt).
- Scraping son çaredir: önce resmî API / RSS / e-posta alarmı. Kullanım şartları scraping'i yasaklayan sitelerden (LinkedIn, Indeed vb.) doğrudan veri çekme.
- Her toplayıcı dosyasının başına kaynak notu yaz: yöntem, robots.txt durumu, kontrol tarihi.
- Testler ağa çıkmaz; `tests/fixtures/` içindeki kayıtlı yanıtları ve `respx` kullan. Canlı testler `@pytest.mark.live`.
- Gizli bilgiler yalnızca `.env` içinde durur; asla commit'lenmez veya log'a yazılmaz.
- Telegram mesajlarında `parse_mode=HTML` kullanılır ve tüm dinamik metin `html.escape` ile escape edilir.
- Türkçe metin karşılaştırmalarında `pipeline/normalize.py` içindeki `tr_lower()` / `tr_fold()` kullanılır (`str.lower()` İ/I harflerini yanlış çevirir).
- Saat dilimi: `Europe/Istanbul`.
- HTML ayrıştırma: `from selectolax.lexbor import LexborHTMLParser` (selectolax 1.0'da `selectolax.parser` kaldırıldı).
- HTML/metin temizliği için `pipeline/normalize.py` → `clean_text()`; toplayıcılar ham metni olduğu gibi verebilir.
