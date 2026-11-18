# Görev Dağılımı — Ajan Görev Kartları

> **Güncel durum ve kaldığımız yer:** [DEVAM_RAPORU.md](DEVAM_RAPORU.md) (A0, A6, A2 bitti; A1'de kaldık).

> Mimari ve sözleşmeler: [RAPOR.md](RAPOR.md). Her ajan işe başlamadan önce `CLAUDE.md` ve `docs/RAPOR.md` dosyalarının **4, 5 ve 7. bölümlerini** okumalıdır.

## Bağımlılık sırası

```
Faz 0:  [A0 Temel & Sözleşmeler]           ← önce bu biter, diğerleri buna bağlı
            │
Faz 1:      ├── [A1 Telegram Bot & Notifier]
(paralel)   ├── [A2 ATS & Şirket Toplayıcıları]
            ├── [A3 Türk İlan Siteleri Toplayıcıları]
            ├── [A4 Etkinlik Toplayıcıları]
            ├── [A5 Haber / RSS / Gmail]
            └── [A6 İşleme Hattı (Pipeline)]
            │
Faz 2:  [A7 Orkestrasyon, Sağlık, Dağıtım]   ← A1 + A6 + en az 2 toplayıcı bitince
            │
Sürekli: [A8 Test & Kalite]                  ← her faz sonunda inceleme
```

**Çakışmayı önleme kuralı:** Her ajan sadece kendi "Sahip olduğu dosyalar" listesindeki dosyaları değiştirir. `models.py`, `collectors/base.py`, `db/schema.py` dosyalarının sahibi A0'dır. Değişiklik gerekiyorsa gerekçesiyle birlikte rapor edilir.

---

## A0 — Temel & Sözleşmeler (Faz 0)

**Amaç:** Diğer ajanların paralel çalışabileceği iskeleti ve sözleşmeleri kurmak.

**Sahip olduğu dosyalar:** `pyproject.toml`, `config.yaml`, `.env.example`, `.gitignore`, `src/stajbot/config.py`, `src/stajbot/models.py`, `src/stajbot/collectors/base.py`, `src/stajbot/collectors/http.py`, `src/stajbot/db/*`, `tests/conftest.py`

**Görevler:**
1. `uv` ile proje kur (Python 3.12), bağımlılıklar: python-telegram-bot, httpx, selectolax, beautifulsoup4, lxml, feedparser, apscheduler<4, sqlalchemy>=2, alembic, pydantic-settings, pyyaml, rapidfuzz, dateparser, structlog; dev: pytest, pytest-asyncio, respx, ruff.
2. `git init`, `.gitignore` (`.env`, `data/*.db`, `__pycache__`, `.venv`).
3. `models.py`: RAPOR §5.1–5.2'deki `RawItem`, `Item`, `ItemType`, `WorkMode` (birebir).
4. `collectors/base.py`: `BaseCollector`, `@register_collector`, `get_enabled_collectors(settings)`.
5. `collectors/http.py`: ortak `HttpClient` — timeout, 3 deneme + üstel bekleme, alan adı başına rate limit (varsayılan 1 istek/2 sn), robots.txt kontrolü ve önbelleği, genel User-Agent (`StajBot/0.1`), JSON ve HTML yardımcıları.
6. `db/schema.py` + `db/repo.py`: RAPOR §5.4 tabloları; `upsert_item`, `get_item_by_fingerprint`, `create_delivery`, `pending_deliveries`, `get_user`, `upsert_user`, `record_source_run` fonksiyonları. Alembic ilk migration.
7. `config.py`: `.env` (TELEGRAM_BOT_TOKEN, ADMIN_CHAT_ID, ALLOWED_CHAT_IDS, DATABASE_URL, ANTHROPIC_API_KEY opsiyonel) + `config.yaml` (kaynak enabled/interval, varsayılan şehirler).
8. Örnek bir `DummyCollector` ve bunun testi (diğer ajanlara örnek olsun).

**Kabul kriterleri:** `uv run pytest` geçer; `uv run python -m stajbot --check` config'i yükleyip DB'yi oluşturur; ruff temiz.

---

## A1 — Telegram Bot & Notifier

**Amaç:** Kullanıcı etkileşimi ve güvenilir mesaj gönderimi.

**Sahip olduğu dosyalar:** `src/stajbot/bot/*`, `tests/bot/*`

**Görevler:**
1. `bot/app.py`: python-telegram-bot `Application`, long polling, `ALLOWED_CHAT_IDS` erişim filtresi.
2. `bot/handlers.py`: RAPOR §8.1'deki komutlar. `/start` için adım adım kurulum sihirbazı (ConversationHandler).
3. `bot/keyboards.py`: şehir seçimi (çoklu seçim, ✓ işaretli, sayfalı; popüler şehirler üstte), ilan mesajı butonları (Kaydet/Başvurdum/İlgilenmiyorum) → `deliveries.feedback`.
4. `bot/formatting.py`: RAPOR §8.2 şablonları (staj/etkinlik/haber), `html.escape` zorunlu, kalan gün hesabı, 4096 karakter sınırı, özet mesajı (gruplu, en fazla N item + "devamı için /son").
5. `bot/notifier.py`: `pending_deliveries`'i işleyen kuyruk; sohbet başına ~1 msg/sn, toplam ≤25 msg/sn; `RetryAfter` ve `Forbidden` (kullanıcı botu engelledi → `is_active=False`) yönetimi; sessiz saat ve özet modu; son başvuru hatırlatması (kaydedilmiş ilanlar için 3 gün ve 1 gün kala).
6. `send_admin_alert(text)` fonksiyonu (A7 kullanacak).

**Bağımlılık:** A0. A6 bitmeden test için sahte `Item`'larla çalış.
**Kabul kriterleri:** Gerçek bir test botunda tüm komutlar çalışır; formatter ve rate limiter için birim testleri; özel karakterli (`<`, `&`) başlıklar mesajı bozmaz.

---

## A2 — ATS & Şirket Kariyer Sayfası Toplayıcıları

**Amaç:** Şirketlerin kendi ilanlarını en temiz kaynaktan çekmek.

**Sahip olduğu dosyalar:** `src/stajbot/collectors/ats/*`, `src/stajbot/collectors/companies/*`, `data/companies.yaml`, `tests/collectors/ats/*`, `tests/collectors/companies/*`

**Görevler:**
1. Greenhouse, Lever, SmartRecruiters, Workable için genel toplayıcılar (her biri `companies.yaml`'daki tüm o-ATS şirketleri tek koşuda tarar). Endpoint'leri **gerçek istekle doğrula**.
2. `data/companies.yaml`: RAPOR §6.2'deki aday listesindeki her şirket için kariyer sayfasını incele, kullandığı ATS'yi ve slug'ı tespit et. Bulunamayanları `type: custom` + URL ile işaretle. Kaynakta doğrulanmamış bir eşleme ekleme.
3. Yalnızca staj/intern içeren ilanları ön filtrele (başlık + departman); konum alanını `location_text`'e aktar.
4. Savunma sanayii ve büyük şirket portalları (Aselsan, Havelsan, Baykar, TUSAŞ, Roketsan, TÜBİTAK BİLGEM, Turkcell vb.) için `companies/` altında özel toplayıcılar. Önce robots.txt ve şartları kontrol et; JS gerekiyorsa not düş, Playwright'ı yalnızca kaçınılmazsa kullan.
5. Her toplayıcı için kaydedilmiş gerçek yanıtla (fixture) test.

**Kabul kriterleri:** En az 15 şirket doğrulanmış ATS eşlemesiyle çalışır; her toplayıcının fixture testi var; ağ hatasında istisna fırlatır, çökertmez.

---

## A3 — Türk İş/Kariyer Platformları Toplayıcıları

**Sahip olduğu dosyalar:** `src/stajbot/collectors/jobboards/*`, `tests/collectors/jobboards/*`

**Görevler:**
1. Öncelik sırası: Youthall → Kariyer.net (staj araması) → Toptalent → Anbean → Coderspace/Techcareer iş ilanları → Kariyer Kapısı → (düşük öncelik) Secretcv/Yenibiris/Eleman.net.
2. Her site için önce: resmî API / RSS / sayfanın kullandığı iç JSON uç noktası var mı? robots.txt ne diyor? Sonucu dosyanın başına yorum olarak yaz.
3. Liste sayfasından ilanları çek (başlık, şirket, konum, tarih, link). Gerekmedikçe detay sayfasına gitme; gerekiyorsa yalnızca yeni ilanlar için git.
4. Türkçe göreli tarihleri ayrıştır ("2 gün önce", "Bugün", "15 Ocak").
5. Scraping'i yasaklayan veya engelleyen siteleri **atla** ve A5'e "e-posta alarmı ile alınmalı" notuyla bildir.

**Kabul kriterleri:** En az 3 platform çalışır; fixture testleri; her dosyanın başında kaynak notu (yöntem, robots.txt durumu, kontrol tarihi).

---

## A4 — Etkinlik Toplayıcıları

**Sahip olduğu dosyalar:** `src/stajbot/collectors/events/*`, `tests/collectors/events/*`

**Görevler:**
1. Kommunity, Meetup (şehir + teknoloji kategorisi), Eventbrite (Türkiye + teknoloji), GDG (gdg.community.dev), Coderspace (hackathon/etkinlik), Techcareer (bootcamp/etkinlik), Teknofest (başvuru takvimi), Devpost/MLH (online hackathonlar → `work_mode=REMOTE`).
2. `hint_type=EVENT`, `event_start` ve başvuru `deadline` doldurulmalı.
3. Geçmiş etkinlikleri ele; 60 günden uzak etkinlikleri işaretle.
4. Online etkinlikleri "Uzaktan" olarak işaretle.

**Kabul kriterleri:** En az 4 kaynak çalışır; etkinlik tarihleri Europe/Istanbul saat dilimine göre doğru.

---

## A5 — Haber, RSS ve E-posta Alarmları

**Sahip olduğu dosyalar:** `src/stajbot/collectors/news/*`, `data/feeds.yaml`, `tests/collectors/news/*`, `docs/GMAIL_KURULUM.md`

**Görevler:**
1. `rss.py`: `data/feeds.yaml`'daki RSS/Atom akışlarını okuyan genel toplayıcı (şirket blogları, üniversite duyuruları, kariyer platformu blogları). Akışları bul ve doğrula.
2. `gmail_alerts.py`: ayrı bir Gmail hesabındaki alarm e-postalarını (LinkedIn Job Alerts, Kariyer.net, Youthall, Indeed bültenleri) Gmail API ile okuyup e-postadaki her ilanı ayrı `RawItem`'a çeviren toplayıcı. Gönderen adresine göre ayrıştırıcı seçimi; okunan e-postaya etiket koy (tekrar işlenmesin).
3. `docs/GMAIL_KURULUM.md`: Google Cloud projesi, OAuth, token alma, hangi bültenlere nasıl abone olunacağı. Adım adım ve öğrenci dostu anlat.
4. Haberler için `hint_type=NEWS`; "başvurular açıldı", "staj programı", "burs", "yarışma" anahtar kelimeleri.

**Kabul kriterleri:** RSS toplayıcı en az 5 akışla çalışır; Gmail ayrıştırıcıları örnek e-posta fixture'larıyla test edilir; OAuth token dosyası `.gitignore`'da.

---

## A6 — İşleme Hattı (Pipeline)

**Sahip olduğu dosyalar:** `src/stajbot/pipeline/*`, `data/locations_tr.yaml`, `data/keywords.yaml`, `tests/pipeline/*`

**Görevler:**
1. `normalize.py`: boşluk/HTML temizliği, URL kanonikleştirme (`utm_*` sil), Türkçe-duyarlı `tr_lower()` / `tr_fold()`.
2. `location.py` + `locations_tr.yaml`: 81 il, büyük şehirlerin ilçeleri, teknokentler, İngilizce varyantlar → il listesi; remote/hybrid tespiti (RAPOR §7.1).
3. `classify.py` + `keywords.yaml`: RAPOR §7.2 kural tabanlı sınıflandırma; zorunlu staj ve uzun dönem bayrakları. LLM için `classify_llm()` arayüzünü yaz ama varsayılan kapalı olsun (v2).
4. `dedup.py`: RAPOR §5.5 fingerprint + rapidfuzz bulanık eşleşme; yinelenen item gelince `sources` listesini birleştir.
5. `score.py`: RAPOR §7.3.
6. `run.py`: `async def process(raw_items) -> list[Item]` (yalnızca **yeni** item'lar döner) ve `match_users(items)` → `deliveries` kayıtları (şehir, tür, dahil/hariç kelime, eşik).

**Kabul kriterleri:** En az 60 gerçekçi örnekle tablo-tabanlı testler (şehir, tür, dedup). "İSTANBUL", "Istanbul", "istanbul/Maslak", "Ankara - ODTÜ Teknokent", "Remote (Türkiye)" doğru çözülür. "Satış Stajyeri" → IRRELEVANT, "Yazılım Geliştirme Stajyeri (Zorunlu)" → INTERNSHIP + zorunlu bayrağı.

---

## A7 — Orkestrasyon, Sağlık Takibi ve Dağıtım (Faz 2)

**Sahip olduğu dosyalar:** `src/stajbot/__main__.py`, `src/stajbot/scheduler.py`, `src/stajbot/health.py`, `Dockerfile`, `docker-compose.yml`, `README.md`

**Görevler:**
1. `scheduler.py`: her etkin toplayıcı için periyodik iş (başlangıçta küçük rastgele gecikme), sonra `pipeline.process` → `match_users` → notifier'ı tetikleme. Aynı toplayıcı üst üste binmesin (`max_instances=1`).
2. `__main__.py`: bot + scheduler aynı event loop'ta; `--check`, `--run-once <collector>` (tek toplayıcıyı çalıştırıp sonucu yazdır, göndermeden), `--dry-run` bayrakları.
3. `health.py`: `source_runs` analizi; 3 ardışık hata veya 3 ardışık 0 sonuç → `send_admin_alert`; `/durum` komutu için özet fonksiyonu.
4. Docker: çok aşamalı imaj, `data/` volume, `restart: unless-stopped`, `.env` ile yapılandırma.
5. `README.md`: kurulum (BotFather'dan token alma, chat ID öğrenme), yerel çalıştırma, Oracle Free Tier/VPS'e dağıtım, yeni kaynak ekleme rehberi.

**Kabul kriterleri:** `docker compose up -d` ile bot ayağa kalkar ve gerçek bildirim gelir; bir toplayıcıyı bilerek bozunca admin uyarısı gelir.

---

## A8 — Test & Kalite (Sürekli)

**Sahip olduğu dosyalar:** `tests/integration/*`, CI ayarları (`.github/workflows/ci.yml`)

**Görevler:**
1. Uçtan uca entegrasyon testi: sahte toplayıcı → pipeline → DB → notifier (Telegram API'si mock) → doğru mesaj, tekrarı gönderilmez.
2. GitHub Actions: ruff + pytest.
3. Her faz sonunda kod incelemesi: sözleşmelere uyum, hata yönetimi, gizli bilgi sızıntısı (token'ın log'a yazılması vb.), escape edilmemiş HTML.
4. Toplayıcıların ağ testleri için ayrı işaretli (`@pytest.mark.live`) "canlı duman testi"; CI'da varsayılan kapalı, haftalık manuel çalıştırılır.

**Kabul kriterleri:** CI yeşil; entegrasyon testi dedup ve sessiz saat senaryolarını kapsıyor.

---

## Ajanları çalıştırma önerisi

1. **A0'ı tek başına çalıştır**, çıktısını gözden geçir (sözleşmeler doğru mu?).
2. A1–A6'yı **paralel** başlat. Her biri ayrı klasörde çalıştığı için çakışma riski düşük; ayrı git worktree/branch kullanmak daha da güvenli.
3. A1 + A6 + iki toplayıcı tamamlanınca A7'yi başlat → ilk uçtan uca çalışan sürüm (MVP).
4. A8'i her birleştirmeden sonra çalıştır.

Her ajana verilecek örnek görev metni:
> "Sen A3 ajanısın. `CLAUDE.md`, `docs/RAPOR.md` ve `docs/GOREVLER.md` dosyalarındaki A3 kartını oku. Yalnızca A3'ün sahip olduğu dosyaları değiştir. Görev bitince yaptıklarını, doğrulayamadığın kaynakları ve diğer ajanlara notlarını özetle."
