# Devam Raporu: Kaldığımız Yer

> Son güncelleme: 18 Kasım 2026
> Yeni sohbette bu dosyayı ver ve şunu yaz: **"docs/DEVAM_RAPORU.md'yi oku, kaldığımız yerden devam et."**

---

## 0. ŞU AN NEREDEYİZ (önce bunu oku)

**Kod tamam (A0–A8). Bot Oracle sunucusunda ÇALIŞIYOR, ama henüz kimseye bildirim göndermiyor.**
Kurulumun son iki adımı kaldı (§6 → "Sunucu kurulumu: kalan adımlar").

| | |
|---|---|
| Sunucu | Oracle Cloud Always Free, **VM.Standard.E2.1.Micro** (x86, 1 GB RAM + 2 GB swap), Ubuntu 24.04, Frankfurt AD-1 |
| Genel IP | Oracle Cloud konsolunda (ephemeral, repoda tutulmaz) |
| Bağlanma | Bu bilgisayardan: **`ssh stajbot`** (`~/.ssh/config` kısayolu → **port 443**, anahtar `~/.ssh/oracle-stajbot.key`) |
| Bot | **@ardat_staj_bot**, konteyner `stajbot` Up, `restart: unless-stopped`; 11 toplayıcı zamanlayıcıda |
| Proje klasörü | sunucuda `~/StajBildiriOtomasyon` (git clone; deploy key salt okunur) |
| `.env` | `TELEGRAM_BOT_TOKEN` dolu ✅ · `ADMIN_CHAT_ID` dolu ✅ (18 Kasım) · `GMAIL_*` dolu ✅ (ayrı bot hesabı, IMAP testi geçti) |

⚠️ **Bu bilgisayarın ağı 22. portu (SSH) engelliyor** (github.com:22'ye bile çıkamıyor). Bu yüzden sunucuda SSH
ayrıca **443**'ü dinliyor: `/etc/ssh/sshd_config.d/10-stajbot-ports.conf` + iptables kuralı (netfilter-persistent) +
Oracle güvenlik listesinde TCP 443 ingress. 22 de açık (Oracle Cloud Shell'den bağlanmak için).

---

## 1. Kısa durum

| Faz / Görev | Durum | Not |
|---|---|---|
| **A0** Temel ve sözleşmeler | ✅ Bitti | Ayarlar, modeller, veritabanı, HTTP istemcisi, toplayıcı arayüzü |
| **A6** İşleme hattı | ✅ Bitti | Konum, sınıflandırma, tekrar eleme, puanlama, kullanıcı eşleştirme |
| **A2** ATS toplayıcıları | ✅ Bitti | Greenhouse ve Lever, 12 doğrulanmış şirket panosu |
| **A1** Telegram botu | ✅ Bitti | Komutlar, butonlar, sihirbaz, bildirim gönderici, uygulama kurulumu (canlı deneme `.env` bekliyor) |
| **A7** Zamanlayıcı, sağlık takibi, Docker | ✅ Bitti | **MVP hazır.** Oracle kurulumu ve ilk canlı deneme bekliyor |
| **A3** Türk ilan siteleri | ✅ Bitti | Toptalent, Techcareer, Anbean Kampüs. Youthall ve Kariyer.net kullanılamıyor (bkz. §5) |
| **A4** Etkinlik toplayıcıları | ✅ Bitti | Kommunity, GDG, Coderspace, Techcareer, MLH. Devpost kullanılamıyor, Meetup ertelendi (bkz. §5) |
| **A5** Haber / RSS / Gmail | ✅ Bitti | 7 RSS akışı; Gmail alarmları IMAP ile (kullanıcının Gmail kurulumu bekliyor) | |
| **A8** Test ve kalite / CI | ✅ Bitti | GitHub Actions yeşil (lint, test, Docker amd64 + arm64); haftalık canlı test |

**Kod durumu:** 400 test geçiyor (+11 canlı test, varsayılan kapalı). CI: GitHub Actions, `ruff check` ve `ruff format` temiz, yarım kalan dosya yok. Kod GitHub'da: https://github.com/ArdaTuncay/StajBildiriOtomasyon (özel repo, dal `main`). Her adım ayrı commit'lerle gönderiliyor.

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
  bot/app.py                  build_application(settings, db, on_startup=, on_shutdown=), Türkçe komut menüsü
  scheduler.py                Scheduler.run_collector (uçtan uca tur) + install(job_queue); alert_on_empty()
  health.py                   evaluate / check_after_run (3 ardışık hata veya 0 sonuç → uyarı, düzelince bildirim),
                              source_health (/durum)
  __main__.py                 bot + zamanlayıcı · --check · --run-once <ad..> · --dry-run · -v
Dockerfile, docker-compose.yml, .dockerignore, .gitattributes
deploy/                       oracle-setup.sh (swap + Docker), update.sh, backup.sh
docs/ORACLE_KURULUM.md        Oracle Always Free adım adım kurulum rehberi
src/stajbot/collectors/jobboards/
  __init__.py                 KULLANILMAYAN kaynakların gerekçeleri (Youthall, Kariyer.net, Kariyer Kapısı, Coderspace)
  common.py                   JobBoardCollector (alert_on_empty=False), StructureError, parse_tr_date, trailing_id
  toptalent.py                HTML; sayfa doluysa POST /Job/SearchJob ile sonraki sayfalar
  techcareer.py               __NEXT_DATA__ JSON; ad "techcareer_jobs", kaynak "techcareer:jobs"
  anbean.py                   HTML (anbeankampus.co); kapalı ilanlar atlanır, açık ilan olmayan sayfada durulur
tests/fixtures/jobboards/     gerçek sayfa yapısından sadeleştirilmiş HTML'ler
src/stajbot/collectors/events/
  __init__.py                 KULLANILMAYAN kaynakların gerekçeleri (Devpost, Eventbrite, Meetup, Teknofest)
  common.py                   EventCollector, parse_iso, json_ld, next_data, event_tags ("ileri tarihli" > 60 gün)
  kommunity.py                api.kommunity.com JSON: TR şehirleri tek tek + Türkçe online
  gdg.py                      /chapters/ → localChapters (70 TR bölümü) → her bölümün __NEXT_DATA__'sı
  coderspace.py               JSON-LD Event + kart (tür, son başvuru, kapalı mı)
  techcareer.py               /events __NEXT_DATA__ openEvents; ad "techcareer", kaynak "techcareer:events"
  mlh.py                      schema.org mikroveri; yalnızca online/hibrit veya TR
tests/fixtures/events/        Kommunity JSON'ları, GDG/Coderspace/Techcareer/MLH HTML'leri
data/feeds.yaml               7 RSS akışı + akış başına `hint` ve `require` filtresi + alınmayan akışların gerekçeleri
src/stajbot/collectors/news/
  rss.py                      Feed, load_feeds, RSSCollector (max_age_days=30, bozuk akış turu düşürmez)
  email_parsers.py            SenderRule (linkedin/kariyernet/youthall/indeed), parse_alert_email; takip linki çözme
  gmail_alerts.py             IMAP (salt okunur, BODY.PEEK, son 3 gün); imap_factory/credentials enjekte edilebilir
.github/workflows/ci.yml      push/PR: ruff format+check, pytest → Docker amd64 derle + imajda --check + compose config;
                              main'e push'ta ek olarak arm64 (QEMU) derle + --check
.github/workflows/live.yml    Pazartesi 06:00 UTC + elle: pytest -m live (etkin toplayıcılar gerçek sitelerde)
tests/integration/            uçtan uca: sahte toplayıcı → Scheduler/Pipeline → DB → Notifier → sahte Telegram
tests/live/                   her etkin toplayıcı için canlı duman testi (gmail_alerts hariç)
docs/GMAIL_KURULUM.md         öğrenci dostu kurulum: ayrı hesap, 2FA, uygulama şifresi, filtreyle yönlendirme
tests/fixtures/news/          RSS/Atom akışları + .eml alarm e-postaları (LinkedIn, Kariyer.net, Youthall, yönlendirilmiş)
README.md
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

### ✅ A7'de yapılanlar (18 Kasım 2026)

- **Zamanlayıcı (PTB JobQueue):**

  | İş | Ne zaman |
  |---|---|
  | `collector:<ad>` | `interval_minutes` aralıkla, ilk çalışma 5–60 sn sonra; `max_instances=1` + kendi kilidi |
  | `send_pending` | 5 dakikada bir |
  | `digests` | Saat başı (cron, Europe/Istanbul) |
  | `reminders` | Her gün 10:00 |

  Gerçek JobQueue'ya kurulup sonraki çalışma zamanları doğrulandı.
- **Tur akışı:** `fetch` → `Pipeline.process` → `match_users` → `record_source_run` → sağlık kontrolü
  (gerekirse admin uyarısı) → gönderim varsa `send_pending`. Toplayıcı hatası turu düşürmez; FAILED run olarak kaydedilir.
- **Sağlık:** Uyarı, seri tam 3'e ulaştığında bir kez gider. Seri bitip kaynak düzelince "yeniden çalışıyor ✅" mesajı gider.
  - ⚠️ **"0 kayıt" alarmı ATS'de kapalı** (`ATSCollector.alert_on_empty = False`). ATS toplayıcıları yalnızca
    TR staj ilanlarını döndürüyor; sezon dışında 0 sonuç normal (canlı denemede Greenhouse: 0). Hata alarmı açık.
  - Site toplayıcılarında (A3/A4) varsayılan açık, çünkü orada 0 sonuç genelde "sayfa yapısı değişti" demek.
    `config.yaml` → `options.alert_on_empty` ile toplayıcı bazında değiştirilebilir.
- **`--dry-run`** = tüm etkin toplayıcılar için `--run-once`. İkisi de yalnızca `fetch` + `enrich` yapar;
  DB'ye yazmaz, mesaj göndermez. Bot başlarken admin'e "🚀 StajBot başladı" mesajı gider.
- Windows cp1254 çökmesi düzeltildi (`_utf8_stdout`).
- **Docker:**
  - 2 aşamalı imaj: builder'da wheel'ler hazırlanıyor. Proje paketi kurulmuyor, `PYTHONPATH=/app/src` ile çalışıyor,
    çünkü `config.DATA_DIR` kaynak konumuna bağlı.
  - DB, `stajbot-db` volume'unda (`/app/var`). `config.yaml` salt okunur bağlı, değişince `restart` yeter.
  - `mem_limit: 512m`, log rotasyonu açık.
  - selectolax, lxml ve rapidfuzz için aarch64 cp312 wheel'leri PyPI'da var (Ampere A1'de derleme gerekmez).
  - ⚠️ **İmaj henüz hiç derlenmedi**: geliştirme bilgisayarında Docker yok. İlk `docker compose up --build` sunucuda olacak.

### ✅ A3'te yapılanlar (18 Kasım 2026)

**Kaynak değerlendirmesi** (robots.txt + kullanım şartları, gerçek isteklerle):

| Site | Sonuç | Gerekçe |
|---|---|---|
| Youthall | ❌ Kullanılmıyor | robots.txt izin veriyor, ama **Kullanıcı Sözleşmesi 14.4** "bot, kazıyıcı veya benzeri otomatik araçlarla veri toplamak" yasak diyor |
| Kariyer.net | ❌ Kullanılmıyor | Otomatik istemcilere 403 dönüyor; şartlar sayfası bile okunamadı. Engeli aşmaya çalışılmadı |
| Kariyer Kapısı | ❌ İlan yok | Alan adı `kariyerkapisi.gov.tr` (cbiko alt alan adı çözülmüyor). Staj → Ulusal Staj Programı; ilanlar e-Devlet girişi arkasında, dönem API'si 401 |
| Coderspace | ➡️ A4 | Ayrı iş ilanı bölümü yok; hackathon, bootcamp, hiring challenge ve yetenek programı etkinlikleri var |
| **Toptalent** | ✅ "gri" | Bot yasağı yok, genel telif maddesi var |
| **Anbean Kampüs** | ✅ "gri" | Adres `anbeankampus.co` (anbean.com.tr oyun stüdyosu, anbean.co ajans). Geniş "verilerin kopyalanması/işlenmesi yasak" maddesi var |
| **Techcareer** | ✅ temiz | Şartlarda kısıt yok; sitemap-jobs.xml yayımlıyor. İlanların bir kısmı Kariyer.net kaynaklı |

**Kullanıcı kararı (gri siteler):** Kullanılacaklar, ama yalnızca başlık, şirket, şehir, tarih ve link alınacak.
İlan açıklaması kopyalanmaz. Anbean'da yalnızca sitenin kategori etiketi ("Tür: Uzun Dönem Staj") açıklama alanına
yazılıyor ki uzun dönem tespiti çalışsın.

**Teknik notlar:**
- **Sağlık takibi:** Üç toplayıcıda da "0 kayıt" alarmı kapalı (`JobBoardCollector.alert_on_empty = False`), çünkü yalnızca
  açık staj ilanları dönüyor. Bunun yerine sayfa yapısı bozulursa `StructureError` fırlatılıyor → hata alarmı.
  Örnekler: `#jobs` yok, `__NEXT_DATA__` yok, Anbean 1. sayfada hiç kart yok.
- **Techcareer:** `page` > pageCount iken site 1. sayfayı döndürüyor; döngü pageCount'ta duruyor (test var).
- **Canlı deneme (18 Kasım):** Toptalent 4 ilan, Techcareer 1 ilan, Anbean 0 açık ilan (21 kartın hepsi "Başvurular Tamamlandı").
- ⚠️ **Gürültü riski:** Açıklama olmadığı için alanı belirsiz staj ilanları ("Future Hub Programı", "Application Lab
  Intern") A6 kuralı gereği düşük güvenle staj sayılıyor ve ~59–64 puanla eşiği (50) geçiyor.
  - İyileştirme fikri: Toptalent `DepartmentIds` filtresiyle (bkz. `/Job/JobsFilter`) yazılım departmanındaki
    ilanları işaretlemek.
  - Gerçek kullanımda gürültü görülürse ele alınacak.

### ✅ A4'te yapılanlar (18 Kasım 2026)

**Kaynak değerlendirmesi:**

| Site | Sonuç | Yöntem / gerekçe |
|---|---|---|
| **Kommunity** | ✅ temiz | Sitenin kendi JSON API'si (`api.kommunity.com`, robots her şeye izin veriyor). Parametreler JS paketinden okundu. Canlı: **37** etkinlik |
| **GDG** | ✅ temiz | `/api/` robots'ta kapalı → HTML'e gömülü veri. Google şartları robots'a uyan otomatik erişime izin veriyor. Canlı: 70 bölümden **19** etkinlik, ~2,5 dk |
| **Coderspace** | ✅ "gri" | JSON-LD Event + kart. Anbean ile aynı sözleşme şablonu → tanıtım metni alınmıyor. Canlı: **4** |
| **Techcareer** | ✅ temiz | `/events` __NEXT_DATA__. Başlangıç tarihi yok, yalnızca son başvuru. Canlı: **2** bootcamp |
| **MLH** | ✅ "gri" | Mikroveri. Şartlar "kişisel, ticari olmayan kullanım"a izin veriyor. Canlı: **0** (tümü ABD/Kanada yüz yüze; online hackathon dönemsel) |
| Devpost | ❌ | Şartlar açıkça yasaklıyor: "automated software … to access, 'scrape,' 'crawl' or 'spider'" |
| Eventbrite | ❌ | Şartlar okunamadı (JS/404), herkese açık arama API'si yok, TR için değeri düşük |
| Meetup | ⏸ ertelendi | Şartlar 5.4 yalnızca TİCARİ scraping'i yasaklıyor ("gri"), ama ağır JS ve resmî API Meetup Pro istiyor |
| Teknofest | ➡️ A5 | Yarışmaların çoğu yazılım dışı (roket, İHA…); başvuru dönemi "haber" olarak daha uygun |

**Teknik notlar:**
- **Saat dilimleri** (kabul kriteri):
  - Kommunity yerel saat + `timezone` alanı verir.
  - GDG, Coderspace ve MLH UTC verir.
  - ⚠️ Kommunity'nin liste kartındaki saat **UTC** (detay JSON-LD ile doğrulandı); kart kullanılmıyor.
  - Testler 19:30 TR = 16:30 UTC dönüşümünü doğruluyor.
- **Coderspace JSON-LD:** Üst düzeyde `url` yok, link `location.url` içinde (canlı denemede yakalanıp düzeltildi).
  Tüm etkinlikler "online" işaretli, fiziksel olanlar dahil → konum boş bırakılıyor. Yılsız son başvuru tarihi,
  başlangıçtan önceki en yakın tarih olarak çözülüyor.
- **Tekrar eleme:** Birçok Türk GDG'si Kommunity'de de yayımlıyor. "DevFest Istanbul 2026" iki kaynaktan tek kayıt
  olarak birleşiyor (test var).
- **keywords.yaml (A6 verisi) değişikliği:** `software` listesine `ai`, `ai agent*`, `agentic`, `genai`, `generative ai`,
  `uretken yapay zeka`, `agent framework*`, `production ready` eklendi.
  - Neden: "Building Production-Ready Agents…" etkinliği "production" olumsuz kelimesine takılıyordu.
  - Tek başına "agent" bilinçli olarak eklenmedi ("Sales Agent Stajyeri" hâlâ alakasız).
- ⚠️ **Gürültü:** Etkinlik kaynaklarında sınıflandırma geniş (A6 kuralı: yalnızca olumsuz kelime + yazılım sinyali yoksa elenir).
  "Kitap Topluluğu Buluşması", "TOYP Gala Töreni", "ISO 46001 Su Verimliliği" gibi teknoloji dışı Kommunity etkinlikleri
  85–93 puanla geçiyor. Gerçek kullanımda can sıkarsa etkinliklerde de yazılım/etkinlik kelimesi şartı getirilebilir.

### ✅ A5'te yapılanlar (18 Kasım 2026)

**RSS (7 akış; kabul kriteri 5):** Kariyer Kapısı (kamu ilanları, `hint: none`), TÜBİTAK, Egirişim, ShiftDelete,
Medium #staj, Medium #stajyer, Huawei Student Developers Türkiye.
- Genel akışlarda `require` filtresi var (staj, burs, hackathon, başvuru…).
- Canlı deneme: 10 öğe geçti. Örneğin "2247-C STAR Stajyer Araştırmacı Burs Programı çağrısı açıldı" haber olarak geldi.
- **Alınmayanlar:**
  - Google News RSS: robots.txt `/rss`'i kapatıyor.
  - Webrazzi: `Disallow: /feed/`.
  - Youthall ve Toptalent blogları: sözleşme ve robots nedeniyle.
  - Coderspace, Kodluyoruz, Patika, Techcareer, BTK, Teknofest, İŞKUR: RSS yok.

**Gmail:** Kartta Gmail API + OAuth vardı. **IMAP + uygulama şifresi** seçildi. Gerekçe (docs/GMAIL_KURULUM.md sonunda):
- Google Cloud kurulumu gerekmiyor.
- "Testing" modundaki OAuth token'ı 7 günde düşüyor; IMAP'te böyle bir süre yok.
- Bağımlılık eklenmiyor.

Diğer kararlar:
- Gelen kutusu salt okunur açılıyor; **etiket eklenmiyor**. Her tur son 3 günü okuyor, tekrarları fingerprint eliyor.
  Böylece toplayıcı yan etkisiz kalıyor (kartta "etiket koy" vardı).
- LinkedIn sözleşmesi ikinci/sahte hesabı yasakladığı için rehber, kullanıcının kendi hesaplarındaki alarmları
  **Gmail filtresiyle bot adresine yönlendirmeyi** öneriyor.
- ⚠️ E-posta ayrıştırıcıları, sitelerin herkese açık ilan adresi kalıplarına ve tipik bülten düzenine göre yazıldı.
  Gerçek alarm e-postası henüz görülmedi. İlk e-postalar gelince `.eml` örnekleriyle doğrulanmalı.

**Sözleşme ve veri değişiklikleri:**
- `config.py` → `EnvSettings`: `gmail_address`, `gmail_app_password` eklendi (A0 dosyası; isteğe bağlı alanlar,
  geriye uyumlu). `.env.example` güncellendi.
- `keywords.yaml` negative: `kontrolor*`, `giris sinavi` eklendi. Neden: "Stajyer Hazine Kontrolörlüğü Giriş Sınavı"
  bir kamu kadrosu, staj değil.

### ✅ A8'de yapılanlar (18 Kasım 2026)

- **CI:** İlk çalışmada tüm işler yeşil. **Docker imajı ilk kez burada derlendi.** amd64 ve arm64 imajlarında
  `--check` başarılı, yani Oracle Ampere (ARM) sunucusunda da sorunsuz derlenmesi bekleniyor.
- **İlk canlı kaynak testi (GitHub'dan, 18 Kasım):** 11 toplayıcının 11'i geçti.
  - Sonuçlar: Kommunity 37, GDG 19, RSS 10, Coderspace 4, Toptalent 4, Lever 3, Techcareer 2, Techcareer iş 1;
    Greenhouse, Anbean ve MLH 0 (sezon dışı, beklenen).
  - ⚠️ **Lever GitHub sunucusundan 20 sn sürdü** (bu ağdan ~4 dk). Yavaşlık yerel ağdan kaynaklanıyormuş
    (bkz. §4); sunucuda sorun olması beklenmiyor.
  - En yavaşı GDG (148 sn, 70 bölüm sayfası).
- **Entegrasyon testleri** (`tests/integration/test_end_to_end.py`):
  - Şehre göre yönlendirme ve HTML kaçışı.
  - Aynı ilanın tekrar gelmesi ve başka kaynaktan farklı URL ile gelmesi → yeni bildirim yok, kaynaklar birleşiyor.
  - Sessiz saatte bekletme, bitince gönderme.
  - Günlük özet saati.
  - Botu engelleyen kullanıcı → pasif.
  - Bozuk kaynak → admin'e tek uyarı.
- **Kod incelemesinde bulunan hata (düzeltildi):** `send_admin_alert` metni kaçışlamıyordu. Hata mesajlarındaki URL'ler
  ('&') ve '<' yüzünden Telegram "can't parse entities" ile reddedip uyarıyı düşürecekti.
- **İnceleme, sorun bulunmayanlar:**
  - Diğer tüm mesajlarda dinamik metin `esc()`'li.
  - Token, uygulama şifresi ve Gmail adresi loglanmıyor. httpx log seviyesi WARNING olduğu için Telegram istek
    URL'sindeki token da loga düşmüyor.
  - `.env` git'te yok.
- **Notlar:**
  - Repo özel: Actions dakikaları aylık ücretsiz kotadan (2000 dk) düşer. CI ~5 dk, arm64 derlemesi daha uzun
    (yalnızca main push), canlı test haftalık.
  - Rozet (badge) eklenmedi; özel repoda herkese görünmez.

### Sıradaki iş

1. **Kullanıcı:** Oracle kurulumu (`docs/ORACLE_KURULUM.md`) ve Gmail kurulumu (`docs/GMAIL_KURULUM.md`), sonra ilk canlı deneme.
2. **İlk gerçek alarm e-postaları gelince:** `.eml` örnekleriyle e-posta ayrıştırıcılarını doğrula.
3. **Gerçek kullanımdan sonra:** gürültü ayarı (etkinlikler, alanı belirsiz staj ilanları; bkz. A3/A4 notları).
4. `docs/RAPOR.md` §5.5 (fingerprint) ve §6.2 (ATS listesi) bu rapora göre güncellenmeli.

## 6. Sunucu kurulumu: yapılanlar ve kalan adımlar (18 Kasım 2026)

### ✅ Yapılanlar
1. Oracle hesabı (tenancy `ardatuncay`, home region Germany Central/Frankfurt).
2. Sunucu: E2.1.Micro, Ubuntu 24.04. Ampere A1 Frankfurt'un 3 AD'sinde de "Out of capacity" verdi.
3. Genel IP sonradan atandı (oluştururken atanmamıştı): VNIC → IP administration → Ephemeral public IP.
4. SSH 443 (yukarıdaki not). `ssh stajbot` kısayolu bu bilgisayarda.
5. GitHub deploy key (salt okunur, adı "oracle-stajbot (salt okunur)") → repo sunucuya klonlandı.
6. `deploy/oracle-setup.sh`: Europe/Istanbul, 2 GB swap, Docker 29.10 + Compose v5.8, unattended-upgrades.
7. `docker compose build` sunucuda başarılı; konteyner içinde `--check` ✅.
8. Kullanıcı token'ı `.env`'ye kendisi yazdı (değer hiçbir yerde loglanmadı), `docker compose up -d` →
   log: `bot hazır: @ardat_staj_bot · 11 toplayıcı`.

### ⏳ Kalan adımlar (sıradaki sohbet buradan başlar)
1. **Kullanıcı:** Telegram'da @ardat_staj_bot'a `/start` yaz → bot "Bu bot özel. Chat ID'n: …" der → numarayı Claude'a ver.
2. ✅ (18 Kasım) **Claude:** `.env`'de `ADMIN_CHAT_ID` ayarla ve botu yeniden başlat:
   `ssh stajbot 'cd StajBildiriOtomasyon && sed -i "s/^ADMIN_CHAT_ID=.*/ADMIN_CHAT_ID=<ID>/" .env && docker compose up -d'`
   (`.env` değişince `up -d` konteyneri yeniden oluşturur). "🚀 StajBot başladı" mesajı gelmeli.
3. ✅ (18 Kasım; türler boş kaydedilmişti, elle açıldı) **Kullanıcı:** `/start` → sihirbaz (şehir → tür → mod). İlk bildirimleri bekle. `/son` ile son 24 saatteki ilanları görebilir
   (bot ilk açıldığından beri toplananlar veritabanında).
4. ✅ (18 Kasım, ilk yedek alındı) **Günlük yedek:** sunucuda `crontab -e` →
   `30 4 * * * cd ~/StajBildiriOtomasyon && bash deploy/backup.sh >/dev/null 2>&1`
5. ✅ (18 Kasım) Bot Gmail hesabı + uygulama şifresi + kişisel Gmail'de yönlendirme filtresi kuruldu,
   `gmail_alerts` açık (30 dk). Alarmlar kuruldu: LinkedIn ("Software Engineer Intern" · Türkiye, günlük e-posta),
   Kariyer.net ("yazılım stajyer" + şehirler), Youthall (e-posta tercihleri). Indeed kurulmadı (isteğe bağlı).
   ⏳ **Sıradaki:** ilk alarm e-postaları gelince (`--run-once gmail_alerts`) ayrıştırıcıyı gerçek e-postalarla doğrula.
   Eski not — **Gmail alarmları** (isteğe bağlı): `docs/GMAIL_KURULUM.md`, sonra `config.yaml` → `gmail_alerts.enabled: true` ve
   `git pull` + `docker compose up -d` (config.yaml sunucuda salt okunur bağlı; değişince `docker compose restart` yeter).
6. Birkaç gün sonra **gürültü ayarı** (bkz. §5 A3/A4 notları) ve ilk gerçek alarm e-postalarıyla ayrıştırıcı doğrulaması.
7. ⚠️ **Oracle boşta kalan sunucuyu geri alabilir** (Always Free, 7 gün düşük kullanım). Sunucu kaybolursa yedekten
   yeniden kurulum: `docs/ORACLE_KURULUM.md`. Tekrarlarsa hesabı Pay As You Go'ya yükseltmek önerilir (bütçe uyarısıyla).

### Sunucuda işe yarar komutlar (bu bilgisayardan)
```bash
ssh stajbot 'cd StajBildiriOtomasyon && docker compose logs --tail 50'      # loglar
ssh stajbot 'cd StajBildiriOtomasyon && docker compose ps'                  # durum
ssh stajbot 'cd StajBildiriOtomasyon && bash deploy/update.sh'              # GitHub'daki son sürüme güncelle
```

---

## 7. Açık konular ve fikirler

- `docs/RAPOR.md` §5.5 (fingerprint) ve §6.2 (ATS listesi), bu rapordaki 4. bölüme göre güncellenmeli.
- Workable ve SmartRecruiters dışarıda kaldı; Türk şirketlerinin çoğu kendi portalını kullanıyor (Aselsan, Havelsan, Turkcell…). Bunlar A3'teki ilan siteleri ve A5'teki e-posta alarmlarıyla yakalanacak. Gerekirse özel toplayıcı yazılabilir.
- İlk commit henüz atılmadı. Devam etmeden önce bir commit atmak iyi olur.
