# Devam Raporu: Kaldığımız Yer

> Son güncelleme: 18 Kasım 2026
> Yeni sohbette bu dosyayı ver ve şunu yaz: **"docs/DEVAM_RAPORU.md'yi oku, kaldığımız yerden (A7) devam et."**

---

## 1. Kısa durum

| Faz / Görev | Durum | Not |
|---|---|---|
| **A0** Temel ve sözleşmeler | ✅ Bitti | Ayarlar, modeller, veritabanı, HTTP istemcisi, toplayıcı arayüzü |
| **A6** İşleme hattı | ✅ Bitti | Konum, sınıflandırma, tekrar eleme, puanlama, kullanıcı eşleştirme |
| **A2** ATS toplayıcıları | ✅ Bitti | Greenhouse ve Lever, 12 doğrulanmış şirket panosu |
| **A1** Telegram botu | ✅ Bitti | Komutlar, butonlar, sihirbaz, bildirim gönderici, uygulama kurulumu (canlı deneme `.env` bekliyor) |
| **A7** Zamanlayıcı, sağlık takibi, Docker | 🟡 **Sıradaki iş** | Bitince → **ilk çalışan sürüm (MVP)** |
| A3 Türk ilan siteleri | ⏳ Bekliyor | Youthall → Kariyer.net → Toptalent → Anbean → Kariyer Kapısı |
| A4 Etkinlik toplayıcıları | ⏳ Bekliyor | Kommunity, Meetup, GDG, Coderspace, Techcareer, Devpost |
| A5 Haber / RSS / Gmail | ⏳ Bekliyor | |
| A8 Test ve kalite / CI | ⏳ Bekliyor | |

**Kod durumu:** 315 test geçiyor (103'ü `tests/bot/`), `ruff check` ve `ruff format` temiz, yarım kalan dosya yok. `git init` yapıldı ama **hiç commit atılmadı.**

---

## 2. Ortam ve komutlar

- Windows 11, Python 3.12.5. Sanal ortam: `.venv` (uv yok, standart `venv` + `pip`).
- Kurulu ana sürümler: python-telegram-bot **22.8**, httpx 0.28.1, SQLAlchemy **2.1.9**, pydantic 2.14, selectolax **1.0.2**, pytest 9.2, pytest-asyncio 1.5, ruff 0.17.

```powershell
.venv\Scripts\python -m pip install -e ".[dev]"   # kurulum (pip çıktısı sessizken yavaş görünebilir)
.venv\Scripts\python -m pytest -q                 # testler
.venv\Scripts\python -m ruff format . ; .venv\Scripts\python -m ruff check .
.venv\Scripts\python -m stajbot --check           # ayarları + DB'yi kontrol eder, toplayıcıları listeler
```

> ⚠️ `ruff format`, `docs/*.md` içindeki Python kod bloklarını da biçimlendiriyor. Bu normal.

---

## 3. Dosya haritası (yazılmış olanlar)

```
config.yaml                   uygulama ayarları; greenhouse ve lever ETKİN
.env.example                  gizli ayar şablonu (.env henüz YOK)
data/locations_tr.yaml        81 il + ilçe/teknokent eşlemesi + başlıkta belirsiz kelimeler
data/keywords.yaml            staj / yazılım / olumsuz / etkinlik / haber / zorunlu / uzun dönem / çalışma şekli kelimeleri
data/companies.yaml           doğrulanmış ATS şirket listesi + "custom" (kendi portalı olanlar)
src/stajbot/
  config.py                   EnvSettings(.env) + AppConfig(config.yaml) → Settings; DATA_DIR, load_yaml
  models.py                   RawItem, Item, UserPrefs, Delivery, SourceRun, enum'lar (SÖZLEŞME)
  __main__.py                 şimdilik yalnızca --check
  collectors/base.py          BaseCollector, @register_collector, load_collector_modules, get_enabled_collectors
  collectors/http.py          HttpClient: site başına hız sınırı, robots.txt, yeniden deneme / Retry-After
  collectors/ats/common.py    ATSCollector (paralel şirket, şirket başına zaman aşımı), CompanyEntry, yardımcılar
  collectors/ats/greenhouse.py
  collectors/ats/lever.py
  db/schema.py                items, users, deliveries, source_runs (UTCDateTime tipi)
  db/repo.py                  Database + tüm CRUD fonksiyonları
  pipeline/normalize.py       tr_lower, tr_fold, clean_text, canonical_url, keyword_pattern
  pipeline/location.py        LocationResolver (şehir + çalışma şekli), default_resolver()
  pipeline/classify.py        Classifier (kural tabanlı), default_classifier()
  pipeline/dedup.py           make_fingerprint, norm_title/company, find_duplicate (bulanık)
  pipeline/score.py           compute_score (0–100), SOURCE_RELIABILITY
  pipeline/run.py             Pipeline.enrich / Pipeline.process, user_matches, match_users
  bot/formatting.py           mesaj şablonları (staj/etkinlik/haber kartı, özet, hatırlatma, ayarlar)
  bot/keyboards.py            inline klavyeler + parse_callback (callback_data ≤ 64 bayt)
  bot/handlers.py             komutlar + buton işleyicileri + access_guard; mantık *_text/toggle_* fonksiyonlarında
  bot/notifier.py             Notifier (send_pending / send_digests / send_deadline_reminders / send_admin_alert),
                              RateLimiter, in_quiet_hours
  bot/app.py                  build_application(settings, db), register_handlers, Türkçe komut menüsü
tests/                        conftest (FakeClock, db, http, make_item), models, config, db,
                              collectors/(http, base, ats), pipeline/(normalize, location, classify, dedup, score, run),
                              bot/(conftest: FakeBot + settings, formatting, keyboards, handlers, notifier)
tests/fixtures/ats/           greenhouse_jobs.json, lever_postings.json (gerçek yanıt yapısında, el yapımı)
```

### Önemli API'ler (A1 ve A7 bunları kullanacak)

```python
# Veritabanı
db = Database(settings.env.database_url); await db.create_all()
async with db.session() as s:   # blok sonunda commit
    repo.get_user / upsert_user / set_user_active / list_active_users
    repo.pending_deliveries(s, chat_id=None, limit=100) -> list[(Delivery, Item)]
    repo.update_delivery_status(s, id, DeliveryStatus.SENT, message_id=...)
    repo.set_feedback(s, chat_id, item_id, Feedback.SAVED)   # SAVED / APPLIED / DISMISSED
    repo.items_with_feedback(s, chat_id, Feedback.SAVED)      # son başvuru tarihine göre sıralı
    repo.recent_items(s, since, type=None, company=None) ; repo.search_items(s, "python")
    repo.get_item(s, id) ; repo.record_source_run(s, SourceRun(...)) ; repo.recent_source_runs(s, "lever")

# İşleme hattı
new_items, stats = await Pipeline().process(db, raw_items)   # yalnızca yeni ve ilgili item'lar
created = await match_users(db, new_items)                   # deliveries'e "pending" kayıt
user_matches(user, item, now)                                # /son komutu için de kullanılabilir

# Toplayıcılar
load_collector_modules(); collectors = get_enabled_collectors(settings, http)
raw_items = await collector.fetch()   # hata olursa istisna fırlatır (sağlık takibi çağıranda)
```

---

## 4. Plandan sapmalar ve öğrenilenler (RAPOR.md'den farklı olanlar)

1. **uv yerine venv + pip** kullanılıyor (bilgisayarda uv yoktu).
2. **Alembic yok.** Tablolar `create_all` ile oluşuyor. Şema değişirse şimdilik `data/stajbot.db` silinip yeniden oluşturulabilir; şema oturunca Alembic eklenecek.
3. **selectolax 1.0:** `selectolax.parser` kaldırılmış → `from selectolax.lexbor import LexborHTMLParser`.
4. **Bulanık tekrar eleme** RAPOR'daki `token_set_ratio` yerine `token_sort_ratio ≥ 90` kullanıyor. Set oranı "Backend Intern" ile "Backend Java Intern" ilanlarını yanlışlıkla birleştiriyordu.
5. **Fingerprint:** staj kelimeleri (stajyer/intern/internship) tek bir "intern" token'ına indiriliyor, şehir adları başlıktan atılıyor, kelimeler sıralanıyor. Etkinliklerde tarih de anahtara dahil.
6. **Alakasızdan ilgiliye yükseltme:** Önce "alakasız" sayılan bir ilan başka kaynaktan staj olarak gelirse kayıt güncellenip yeni ilan gibi işleniyor (`repo.reclassify_item`).
7. **Sınıflandırma kuralı:** "mühendis", "IT", "web" gibi zayıf yazılım kelimeleri olumsuz alanı ezemez ("Makine Mühendisliği Stajyeri" → alakasız). Başlıkta duyuru ifadesi geçen ve yazılım kelimesi olmayan staj başlıkları → HABER.
8. **Şehri bilinmeyen** staj ve etkinlikler, kullanıcının puan eşiğinin +10 üstünde olmalı. Haberler için bu şart yok.
9. **Veri dosyaları** paketin içinde değil, proje kökündeki `data/` klasöründe (`config.DATA_DIR`). Docker'da tüm repo kopyalanmalı.

### Kaynak doğrulama sonuçları (18 Kasım 2026, gerçek isteklerle)

- **Greenhouse** (robots ✓): `goodjobgames` (27 TR ilanı), `dreamgames`.
  ❌ Yanlış şirketler: `insider` = Business Insider, `peak` = Peak Physical Therapy. `udemy`, `binance` ve diğer global şirketlerde TR ilanı yok.
- **Lever** (robots ✓): `trendyol`, `insiderone`, `dreamgames`, `peakgames`, `loopgames`, `codeway`, `iyzico`, `commencis`, `picus`, `intenseye`.
  - Lever yanıtında `country` ("TR"), `workplaceType` ve `categories.commitment` ("Intern", "New Grad") alanları var; Türkiye filtresi ve staj tespiti bunlarla yapılıyor.
  - Peak Games konum alanına "Full-time" yazıyor. Bu yüzden `default_location: İstanbul` verildi.
  - ⚠️ **api.lever.co bu ağdan çok yavaş** (yaklaşık 10 KB/sn, gzip yok): `insiderone` 2,7 MB, yaklaşık 4 dakika. Önlem olarak paralel çekim (en fazla 3), şirket başına 600 sn zaman aşımı ve 6 saatte bir çalıştırma eklendi.
- **SmartRecruiters:** robots.txt API'yi engelliyor → kullanılmıyor.
- **Workable:** Bilinmeyen şirket için de boş liste dönüyor ve hızla 429 veriyor; hiçbir şirket doğrulanamadı → kullanılmıyor.
- Canlı denemede şu an **Greenhouse'ta 0 staj ilanı** var (normal: staj ilanları genelde Aralık–Mart'ta açılıyor). Lever'da Commencis'in 2 "Intern" ilanı vardı (biri "Cloud Sales Intern" → alakasız elenir).

---

## 5. A1 özeti ve sıradaki iş (A7)

### ✅ A1'de yapılanlar (18 Kasım 2026)

- **Komutlar:** `/start` (sihirbaz: şehir → tür → mod), `/sehirler`, `/tur`, `/mod`, `/saat 9`, `/ayarlar`,
  `/filtre +python -satış` (`/filtre temizle`), `/sessiz 23-08` (`/sessiz kapat`), `/son`, `/ara`,
  `/kaydedilenler`, `/durdur`, `/devam`, `/durum` (yalnızca admin), `/yardim` (`/help`).
- **Sihirbaz** ConversationHandler yerine `context.user_data["wizard"]` bayrağıyla yapıldı: "Tamam"
  butonu bir sonraki klavyeyi açar, mod seçilince kurulum biter. Daha basit ve test edilebilir.
- **Erişim:** `access_guard` grup -1'de çalışır. İzinsiz sohbete chat ID'sini söyler ve sonraki işleyicileri durdurur.
- **Geri bildirim butonları:** Seçili buton tekrar basılınca geri alınır. Mevcut durum klavyedeki ✓ işaretinden
  okunur (repo'ya yeni fonksiyon gerekmedi).
- **Filtre kelimeleri** yazıldığı gibi saklanır, tekrar kontrolü `tr_fold` ile yapılır ("Intern" = "intern").
  (`tr_lower("Intern")` → "ıntern" verdiği için bu yol seçildi; eşleştirme zaten `tr_fold` kullanıyor.)
- **Notifier:**
  - Anlık modda 10'dan fazla bekleyen varsa tek özet mesajı gider.
  - Sessiz saatte kayıtlar pending kalır.
  - Pasif kullanıcıların ve süresi geçmiş item'ların kayıtları SKIPPED olur.
  - Hatalar: `RetryAfter` → bekleyip bir kez tekrar dener, ikincide pending bırakır. `Forbidden` / "chat not found" →
    kullanıcı pasif, kayıtları SKIPPED. `BadRequest` → FAILED + hata metni, sonraki ilanla devam. `NetworkError` /
    `TimedOut` → pending, o kullanıcı için tur durur.
  - Gönderim sırasında DB oturumu açık tutulmaz (SQLite yazma kilidi bot komutlarını bekletmesin).
  - Hatırlatma (3 gün ve 1 gün kala) tekrar gönderimi engellemek için bir kayıt tutmuyor; **günde bir kez** çağrılmalı.
- **app.py:** `Defaults(parse_mode=HTML, link preview kapalı, tzinfo=Europe/Istanbul)`. `bot_data`: db, settings,
  tz, resolver, notifier. `post_init` içinde `set_my_commands`.
- PTB 22.2+ `RetryAfter.retry_after` için deprecation uyarısı veriyor. `_retry_seconds` hem int hem timedelta'yı
  karşılıyor, yani PTB 23'te de çalışır.

### ⏳ A7: yapılacaklar (bu sırayla)

1. **`scheduler.py`** (`app.job_queue` üstünde):
   - Her etkin toplayıcı için `run_repeating(interval=interval_minutes, first=rastgele 5–60 sn)`.
     Aynı toplayıcının işi üst üste binmesin (çalışıyorsa atla).
   - Akış: `fetch` → `record_source_run` → `Pipeline().process` → `match_users` → `bot_data["notifier"].send_pending()`.
   - Ayrıca: `send_pending` için 5 dakikada bir iş (sessiz saat bitince birikenler gitsin), saat başı
     `send_digests`, her gün 10:00'da `send_deadline_reminders` (`run_daily`, tz = Europe/Istanbul).
   - `SourceRun.source` olarak toplayıcının `name` değeri kullanılmalı (`/durum` bu adla arıyor).
2. **`__main__.py`:**
   - Bayraklar: `--check`, `--run-once <toplayıcı>` (göndermeden sonuçları yazdır), `--dry-run`. Bayrak yoksa bot + zamanlayıcı.
   - ⚠️ Windows'ta çıktı bir boruya yönlendirilince (`... | tail`) cp1254 kodlaması "✓" karakterinde çöküyor.
     Başa `sys.stdout.reconfigure(encoding="utf-8")` ekle.
3. **`health.py`:** 3 ardışık hata veya 3 ardışık 0 sonuç → `notifier.send_admin_alert`. `/durum` için özet
   (şimdilik `handlers.status_text` yalnızca son çalışmayı gösteriyor).
4. **`Dockerfile` + `docker-compose.yml`** (`data/` volume, `restart: unless-stopped`, tüm repo kopyalanır) + `README.md`.
5. **İlk canlı deneme:** `.env` hazır olunca `/start` → izinsiz mesajdan chat ID al → `ADMIN_CHAT_ID` yaz → yeniden başlat.

## 6. Senden gerekenler (ilk canlı denemeden önce)

1. Telegram'da **@BotFather** → `/newbot` → token'ı al.
2. `.env.example` dosyasını `.env` olarak kopyala ve `TELEGRAM_BOT_TOKEN=` satırını doldur.
3. Chat ID'yi bilmiyorsan boş bırak. Bot ilk mesajında sana ID'ni söyleyecek; sonra `ADMIN_CHAT_ID` olarak yazarsın.
4. İstersen `config.yaml` → `default_cities` listesini kendi şehirlerinle değiştir.

---

## 7. Açık konular ve fikirler

- `docs/RAPOR.md` §5.5 (fingerprint) ve §6.2 (ATS listesi), bu rapordaki 4. bölüme göre güncellenmeli.
- Workable ve SmartRecruiters dışarıda kaldı; Türk şirketlerinin çoğu kendi portalını kullanıyor (Aselsan, Havelsan, Turkcell…). Bunlar A3'teki ilan siteleri ve A5'teki e-posta alarmlarıyla yakalanacak. Gerekirse özel toplayıcı yazılabilir.
- İlk commit henüz atılmadı. Devam etmeden önce bir commit atmak iyi olur.
