# Staj Bildiri Otomasyonu — Proje Raporu ve Sistem Mimarisi

> Tarih: 17 Kasım 2026 · Durum: Tasarım (henüz kod yok)
> Amaç: Seçilen şehirlerdeki yazılım stajı ilanlarını, yazılım etkinliklerini ve işe yarayabilecek haberleri toplayıp Telegram üzerinden bildiren bot.

---

## 1. Özet

Sistem dört katmandan oluşur:

1. **Toplayıcılar (Collectors):** Her kaynak için ayrı, eklenti mantığında çalışan modüller (iş ilanı siteleri, şirket kariyer sayfaları, ATS API'leri, etkinlik platformları, RSS, e-posta alarmları).
2. **İşleme hattı (Pipeline):** Ham veriyi ortak formata çevirir, şehri tespit eder, türünü belirler (staj / etkinlik / haber), tekrarları eler ve puanlar.
3. **Depolama:** SQLite (ileride PostgreSQL). Gönderilen her şey kaydedilir, böylece aynı ilan iki kez gelmez.
4. **Telegram botu:** Tercihleri (şehir, anahtar kelime, bildirim sıklığı) komutlarla yönetir, eşleşen içerikleri anlık ya da günlük özet olarak gönderir.

**Zamanlama notu:** Büyük şirketlerin yaz stajı başvuruları genelde **Aralık–Mart** arasında açılır (savunma sanayii, bankalar, telekom şirketleri). Bugün 17 Kasım. Bu yüzden **MVP'yi 1–2 hafta içinde çalışır hale getirmek** öncelikli olmalı. Kaynakları sonradan artırabiliriz.

---

## 2. Gereksinimler

### 2.1 İşlevsel gereksinimler
| # | Gereksinim | Öncelik |
|---|---|---|
| F1 | Kullanıcı şehir listesini seçebilmeli (örn. İstanbul, Ankara, İzmir) + "Uzaktan" seçeneği | MVP |
| F2 | Staj ilanları toplanıp şehre göre filtrelenmeli | MVP |
| F3 | Yazılım etkinlikleri (hackathon, meetup, bootcamp, konferans, kariyer günü) bildirilmeli | MVP |
| F4 | Aynı ilan farklı sitelerden gelse bile **bir kez** gönderilmeli | MVP |
| F5 | Anahtar kelime dahil etme/hariç tutma (örn. dahil: "backend, python"; hariç: "satış, muhasebe") | MVP |
| F6 | Anlık bildirim veya günlük/haftalık özet modu | v1 |
| F7 | Mesaj altında butonlar: ⭐ Kaydet · ✅ Başvurdum · 🚫 İlgilenmiyorum | v1 |
| F8 | Son başvuru tarihi yaklaşan kayıtlı ilanlar için hatırlatma | v1 |
| F9 | "Zorunlu staj", "uzun dönem / part-time staj" etiketleri ve filtresi | v1 |
| F10 | Sessiz saatler (örn. 23:00–08:00 arası mesaj atma, sabah topla gönder) | v1 |
| F11 | Haberler: staj programı duyuruları (örn. Kariyer Kapısı / Ulusal Staj Programı dönemleri), burs, yarışma | v1 |
| F12 | LLM ile belirsiz ilanları sınıflandırma ve kısa özet çıkarma | v2 (opsiyonel) |
| F13 | Basit web panel / istatistik | v2 (opsiyonel) |

### 2.2 İşlevsel olmayan gereksinimler
- **Dayanıklılık:** Bir kaynak bozulursa diğerleri çalışmaya devam etmeli; bozulan kaynak admin'e bildirilmeli.
- **Nezaket:** robots.txt'e ve kullanım şartlarına uymalı; istekler arasında bekleme (rate limit) olmalı, `User-Agent` dürüst ve genel olmalı.
- **Maliyet:** Ücretsiz veya aylık ~5$ altında çalışabilmeli.
- **Genişletilebilirlik:** Yeni kaynak eklemek = tek bir dosya yazmak.

---

## 3. Teknoloji Seçimleri (Öneri)

| Alan | Seçim | Neden |
|---|---|---|
| Dil | **Python 3.12** | Scraping ekosistemi en güçlü dil; öğrenci projesi için en hızlı yol |
| Telegram | **python-telegram-bot v21+** (async) | Olgun, iyi dokümante, `JobQueue` dahili |
| HTTP | **httpx** (async) | Paralel istekler, timeout, retry |
| HTML ayrıştırma | **selectolax** veya **BeautifulSoup4 + lxml** | Hızlı ve basit |
| JS ağırlıklı siteler | **Playwright** (yalnızca gerektiğinde) | Ağır olduğu için son çare |
| RSS | **feedparser** | Standart |
| Zamanlayıcı | **APScheduler 3.x** (AsyncIOScheduler) | Kaynak başına farklı periyot |
| Veritabanı | **SQLite + SQLAlchemy 2.0** (+ Alembic) | Sıfır kurulum, sonra Postgres'e geçiş kolay |
| Benzerlik / dedup | **rapidfuzz** | Bulanık başlık eşleştirme |
| Ayarlar | **pydantic-settings** + `config.yaml` | Tip güvenli ayar |
| Log | **structlog** veya standart `logging` (JSON) | Hata ayıklama |
| Test | **pytest + pytest-asyncio + respx** | HTTP mock |
| Paketleme | **uv** (veya poetry) | Hızlı bağımlılık yönetimi |
| Dağıtım | **Docker + docker-compose** | VPS / Raspberry Pi / ev PC'sinde aynı şekilde çalışır |
| LLM (opsiyonel) | Claude Haiku (`claude-haiku-5-5`) | Ucuz ve hızlı sınıflandırma/özet |

### Barındırma seçenekleri
| Seçenek | Maliyet | Artı | Eksi |
|---|---|---|---|
| **Kendi bilgisayarın / Raspberry Pi** | 0₺ | Kolay | Bilgisayar kapanınca bot da durur |
| **Oracle Cloud Free Tier VM** | 0₺ | 7/24, yeterli güç | Kurulumu biraz uğraştırır |
| **Ucuz VPS (Hetzner vb.)** | ~4–5€/ay | 7/24, stabil | Ücretli |
| **GitHub Actions cron** | 0₺ | Sunucu yok | Bot komutlarına anlık cevap veremez (sadece tek yönlü bildirim), durum (state) saklamak zor |

**Öneri:** Geliştirme sırasında kendi bilgisayarında, MVP bitince Oracle Free Tier veya ucuz bir VPS'te Docker ile çalıştır.

---

## 4. Sistem Mimarisi

```
                ┌──────────────────────────────────────────────────────────┐
                │                    SCHEDULER (APScheduler)                │
                │   kaynak başına periyot: 30 dk / 2 saat / 6 saat / günlük │
                └───────────────┬──────────────────────────────────────────┘
                                │ tetikler
        ┌───────────────────────┼─────────────────────────────────────┐
        ▼                       ▼                         ▼           ▼
┌───────────────┐   ┌────────────────────┐   ┌──────────────────┐ ┌───────────────┐
│ İlan siteleri │   │ ATS API'leri       │   │ Etkinlik platf.  │ │ RSS / E-posta │
│ Kariyer.net,  │   │ Greenhouse, Lever, │   │ Kommunity,Meetup,│ │ alarmları     │
│ Youthall, ... │   │ Workable, şirket   │   │ Coderspace, ...  │ │ (Gmail API)   │
└──────┬────────┘   └─────────┬──────────┘   └────────┬─────────┘ └──────┬────────┘
       └──────────────────────┴───────────┬───────────┴──────────────────┘
                                          ▼  list[RawItem]
                         ┌─────────────────────────────────┐
                         │         İŞLEME HATTI            │
                         │ 1. Normalize (metin, tarih, URL)│
                         │ 2. Şehir tespiti (+ilçe/teknokent)
                         │ 3. Tür sınıflandırma            │
                         │    (staj/etkinlik/haber/alakasız)│
                         │ 4. Dedup (hash + bulanık eşleşme)│
                         │ 5. Puanlama                     │
                         │ 6. (ops.) LLM ile zenginleştirme │
                         └───────────────┬─────────────────┘
                                         ▼ Item
                         ┌─────────────────────────────────┐
                         │     VERİTABANI (SQLite)         │
                         │ items · users · deliveries ·    │
                         │ source_runs                     │
                         └───────────────┬─────────────────┘
                                         ▼
                         ┌─────────────────────────────────┐
                         │  EŞLEŞTİRİCİ (Matcher)          │
                         │ kullanıcı tercihleri × yeni item│
                         └───────────────┬─────────────────┘
                                         ▼
                         ┌─────────────────────────────────┐
                         │  BİLDİRİCİ (Notifier)           │
                         │ hız sınırlı kuyruk, sessiz saat,│
                         │ anlık / özet modu               │
                         └───────────────┬─────────────────┘
                                         ▼
                         ┌─────────────────────────────────┐
                         │  TELEGRAM BOT                   │◄── Kullanıcı komutları
                         │ /start /sehirler /filtre ...    │    ve buton geri bildirimi
                         └─────────────────────────────────┘
                                         │
                         Admin kanalı ◄──┘ (kaynak hata/sağlık uyarıları)
```

### 4.1 Akış
1. Scheduler bir toplayıcıyı çalıştırır → toplayıcı `list[RawItem]` döner.
2. Pipeline her RawItem'ı `Item`'a çevirir; alakasızları (örn. "Satış Stajyeri") eler.
3. `fingerprint` daha önce varsa → sadece `seen_count`/kaynak listesi güncellenir, **bildirim gitmez**.
4. Yeni item'lar için Matcher, her kullanıcının tercihleriyle eşleştirir → `deliveries` tablosuna "bekliyor" kaydı.
5. Notifier kuyruktan alır; kullanıcı anlık moddaysa gönderir, özet moddaysa belirlenen saatte toplu gönderir.
6. Kullanıcının buton tıklamaları `deliveries.feedback` alanına yazılır (ileride puanlamayı iyileştirmek için).

### 4.2 Klasör yapısı
```
StajBildiriOtomasyon/
├── CLAUDE.md                  # Ajanlar için kurallar
├── pyproject.toml
├── config.yaml                # Şehirler, kaynaklar, periyotlar (gizli bilgi YOK)
├── .env.example               # TELEGRAM_BOT_TOKEN, ADMIN_CHAT_ID, ...
├── Dockerfile
├── docker-compose.yml
├── docs/
│   ├── RAPOR.md               # bu dosya
│   └── GOREVLER.md            # ajan görev kartları
├── src/stajbot/
│   ├── __main__.py            # giriş noktası: bot + scheduler
│   ├── config.py              # pydantic-settings
│   ├── models.py              # RawItem, Item, enumlar (SÖZLEŞME)
│   ├── db/
│   │   ├── schema.py          # SQLAlchemy tabloları
│   │   └── repo.py            # CRUD fonksiyonları
│   ├── collectors/
│   │   ├── base.py            # BaseCollector (SÖZLEŞME) + registry
│   │   ├── http.py            # ortak httpx istemcisi, retry, rate limit, robots.txt
│   │   ├── ats/               # greenhouse.py, lever.py, workable.py, smartrecruiters.py
│   │   ├── jobboards/         # kariyernet.py, youthall.py, toptalent.py, anbean.py, kariyerkapisi.py
│   │   ├── companies/         # özel kariyer sayfaları (aselsan.py, ...)
│   │   ├── events/            # kommunity.py, meetup.py, coderspace.py, techcareer.py, gdg.py, devpost.py
│   │   └── news/              # rss.py, gmail_alerts.py
│   ├── pipeline/
│   │   ├── normalize.py
│   │   ├── location.py        # şehir/ilçe/teknokent sözlüğü
│   │   ├── classify.py        # kural tabanlı + (ops.) LLM
│   │   ├── dedup.py
│   │   ├── score.py
│   │   └── run.py             # pipeline orkestrasyonu
│   ├── bot/
│   │   ├── app.py             # Application kurulumu
│   │   ├── handlers.py        # komutlar
│   │   ├── keyboards.py       # inline butonlar
│   │   ├── formatting.py      # mesaj şablonları
│   │   └── notifier.py        # hız sınırlı gönderim kuyruğu, özet
│   ├── scheduler.py
│   └── health.py              # kaynak sağlık takibi
├── data/
│   ├── companies.yaml         # şirket → ATS türü / kariyer URL eşlemesi
│   ├── locations_tr.yaml      # il, ilçe, teknokent → il
│   └── keywords.yaml          # yazılım/staj/etkinlik anahtar kelimeleri
└── tests/
    ├── fixtures/              # kaydedilmiş HTML/JSON örnekleri
    └── ...
```

---

## 5. Veri Sözleşmeleri (ajanların paralel çalışabilmesi için kritik)

> Bu sözleşmeleri **Ajan 0** ilk iş olarak koda döker. Diğer ajanlar bunları **değiştirmez**. Değişiklik gerekirse Ajan 0'a/koordinatöre bildirilir.

> Kesin tanımlar koddadır: `src/stajbot/models.py`. Aşağıdakiler özettir.

### 5.1 `RawItem` (toplayıcının çıktısı)
```python
@dataclass(kw_only=True)
class RawItem:
    source: str  # "kariyernet", "greenhouse:trendyol" ...
    external_id: str | None = None  # kaynaktaki ID (varsa)
    url: str  # ilanın/etkinliğin orijinal linki (zorunlu)
    title: str
    company: str | None = None
    location_text: str | None = None  # ham konum metni: "İstanbul (Avrupa) / Hibrit"
    description: str | None = None  # düz metin, max ~4000 karakter
    posted_at: datetime | None = None
    deadline: datetime | None = None
    event_start: datetime | None = None  # etkinlikler için
    hint_type: ItemType | None = None  # kaynak türü biliyorsa (etkinlik sitesi → EVENT)
    tags: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)  # hata ayıklama için ham veri
```

### 5.2 `Item` (pipeline çıktısı, DB'ye yazılır)
```python
class ItemType(StrEnum):   INTERNSHIP, EVENT, NEWS, IRRELEVANT
class WorkMode(StrEnum):   ONSITE, HYBRID, REMOTE, UNKNOWN

Item = RawItem alanları +
    id: int
    type: ItemType
    cities: list[str]          # normalize il adları: ["İstanbul"]; uzaktan ise []
    work_mode: WorkMode
    is_mandatory_internship: bool | None   # "zorunlu staj" geçiyor mu
    is_long_term: bool | None              # uzun dönem / part-time
    fingerprint: str           # dedup anahtarı
    score: float               # 0–100
    sources: list[str]         # aynı ilanın bulunduğu tüm kaynaklar
    first_seen_at: datetime
```

### 5.3 `BaseCollector`
```python
class BaseCollector(ABC):
    name: ClassVar[str]  # benzersiz, config.yaml'daki anahtar
    default_interval_minutes: ClassVar[int] = 120

    def __init__(self, http: HttpClient, settings: CollectorSettings): ...

    @abstractmethod
    async def fetch(self) -> list[RawItem]:
        """Hata durumunda istisna fırlatır; sağlık takibini registry yapar.
        Ağ dışında yan etkisi yoktur; DB'ye yazmaz."""
```
Kayıt: `@register_collector` dekoratörü ile; `config.yaml`'da `enabled: true/false` ve `interval_minutes`.

### 5.4 Veritabanı tabloları
| Tablo | Önemli alanlar |
|---|---|
| `items` | id, fingerprint (unique), type, title, company, cities (JSON), work_mode, url, deadline, event_start, score, sources (JSON), first_seen_at, last_seen_at, raw (JSON) |
| `users` | chat_id (PK), cities (JSON), include_remote, include_keywords, exclude_keywords, types (JSON: staj/etkinlik/haber), mode (instant/daily/weekly), digest_hour, quiet_start, quiet_end, is_active, created_at |
| `deliveries` | id, chat_id, item_id, status (pending/sent/failed/skipped), sent_at, message_id, feedback (saved/applied/dismissed/null) — **unique(chat_id, item_id)** |
| `source_runs` | id, source, started_at, finished_at, ok, item_count, new_count, error |

### 5.5 Fingerprint (dedup) kuralı
```
fingerprint = sha1( norm(company) + "|" + norm(title) + "|" + sorted(cities) )
norm = küçük harf (Türkçe kurallarıyla: İ→i, I→ı), aksan/noktalama temizliği,
       "stajyer/intern/internship/staj programı" gibi gürültü kelimeleri kaldır
```
Ek olarak son 30 gündeki aynı şirket item'larıyla `rapidfuzz.token_set_ratio ≥ 90` ise aynı ilan kabul edilir. URL'deki `utm_*` parametreleri temizlenir.

---

## 6. Veri Kaynakları

> ⚠️ Aşağıdaki URL'ler ve API'ler **uygulayan ajan tarafından tek tek doğrulanmalıdır**. Siteler yapı değiştirir, bazıları scraping'i yasaklar. Her kaynak için önce **resmî API / RSS / e-posta alarmı** aranmalı, scraping son çare olmalı.

### 6.1 Staj ilanları — Türkiye iş/kariyer platformları
| Kaynak | Yöntem (öneri) | Not |
|---|---|---|
| **Kariyer.net** | Staj araması sayfası (HTML/iç JSON) veya **e-posta iş alarmı** | Kullanım şartlarını kontrol et; e-posta alarmı en güvenlisi |
| **Youthall** | Staj ilanları listesi | Öğrenci odaklı, çok değerli |
| **Toptalent.co** | Staj/genç yetenek programları | Program duyuruları |
| **Anbean** | Staj ilanları | Öğrenci odaklı |
| **Kariyer Kapısı (CBİKO)** | Ulusal Staj Programı duyuruları | Dönemsel; "haber" olarak da değerli |
| **Coderspace / Techcareer.net** | İş ilanı + bootcamp sayfaları | Yazılıma özel |
| **Secretcv, Yenibiris, Eleman.net** | HTML | Düşük öncelik, gürültülü |
| **LinkedIn / Indeed / Glassdoor** | ❌ Doğrudan scraping YAPMA (şartlara aykırı, engelleniyor) → ✅ **E-posta iş alarmı kur + Gmail API ile oku** | En çok ilan burada; dolaylı yoldan al |

### 6.2 Staj ilanları — Şirketlerin ATS sistemleri (en temiz kaynak)
Pek çok teknoloji şirketi ilanlarını herkese açık JSON API sunan ATS'lerde yayınlar:
- **Greenhouse:** `https://boards-api.greenhouse.io/v1/boards/{şirket}/jobs?content=true`
- **Lever:** `https://api.lever.co/v0/postings/{şirket}?mode=json`
- **Workable:** `https://apply.workable.com/api/v1/widget/accounts/{şirket}` (doğrulanmalı)
- **SmartRecruiters:** `https://api.smartrecruiters.com/v1/companies/{şirket}/postings`

Yapılacak: `data/companies.yaml` içinde şirket → ATS türü + slug eşlemesi. Türkiye'de yazılım stajı veren şirketlerden bir aday listesi (hangisinin hangi ATS'yi kullandığı **kontrol edilmeli**):
- **E-ticaret / ürün:** Trendyol, Hepsiburada, Getir, Insider, Peak Games, Dream Games, Papara, iyzico, Param, Logo Yazılım, Obss, Etiya, Commencis, Kafein, Univera
- **Telekom:** Turkcell (GNÇYTNK), Türk Telekom, Vodafone Türkiye, Netaş, Ericsson Türkiye
- **Banka teknoloji:** Garanti BBVA Teknoloji, Akbank, İş Bankası (Softtech), Yapı Kredi Teknoloji, QNB, Kuveyt Türk
- **Savunma (çoğu kendi portalını kullanır → `companies/` özel toplayıcı):** Aselsan, Havelsan, Baykar, TUSAŞ, Roketsan, STM, TÜBİTAK BİLGEM
- **Uluslararası (TR ofisi):** Microsoft, Google, Amazon, SAP, Siemens, Bosch, Huawei Türkiye Ar-Ge

Workday/SuccessFactors kullanan büyük şirketler için genel bir toplayıcı daha sonra yazılabilir (v1).

### 6.3 Yazılım etkinlikleri
| Kaynak | İçerik |
|---|---|
| **Kommunity** | Türkiye teknoloji topluluklarının etkinlikleri (şehir bilgili) |
| **Meetup** | Şehir bazlı teknoloji meetupları |
| **Eventbrite** | Konferans/workshop |
| **GDG / Google Developer Groups** (gdg.community.dev) | DevFest, Study Jam |
| **Coderspace** | Hackathon, bootcamp, kariyer etkinlikleri |
| **Techcareer.net** | Bootcamp, etkinlik |
| **Teknofest** | Yarışma başvuru tarihleri |
| **BTK Akademi, Patika.dev, Kodluyoruz** | Ücretsiz eğitim/bootcamp duyuruları |
| **Devpost, MLH** | Online hackathonlar (uzaktan seçeneği olanlar için) |
| **Üniversite kariyer merkezleri** | Kariyer günleri (kendi üniversitenin sitesi/RSS'i) |

### 6.4 Haberler / faydalı bilgiler
- Şirket blog/duyuru RSS'leri, üniversite duyuru sayfaları
- "Staj programı başvuruları açıldı" türü duyurular (Kariyer Kapısı, Toptalent, Youthall blog)
- TÜBİTAK/BTK/Teknofest başvuru dönemleri
- **Gmail alarm kutusu:** LinkedIn, Kariyer.net, Youthall vb. e-posta bültenlerine bu bot için açılmış ayrı bir Gmail hesabıyla abone ol → `gmail_alerts.py` bu e-postaları okuyup içindeki ilan linklerini RawItem'a çevirir. Hem yasal hem de kapsamı en geniş yöntem.

---

## 7. İşleme Hattı Detayları

### 7.1 Şehir tespiti (`location.py`)
- 81 il + yaygın ilçe ve teknokent sözlüğü (`data/locations_tr.yaml`). Örnekler:
  - Kadıköy, Ataşehir, Maslak, Levent, Teknopark İstanbul, İTÜ Arı Teknokent, Yıldız Teknopark → **İstanbul**
  - Çankaya, ODTÜ Teknokent, Bilkent Cyberpark, Hacettepe Teknokent, Gazi Teknopark → **Ankara**
  - Bornova, Ege Teknopark, İzmir Teknoloji Geliştirme Bölgesi (Urla) → **İzmir**
  - Gebze, Bilişim Vadisi → **Kocaeli**
- İngilizce varyantlar: "Istanbul, Turkey", "Ankara, TR"
- "Remote / Uzaktan / Hibrit" kelimeleri → `work_mode`
- Türkçe karakter normalizasyonu: büyük **İ / I** dönüşümüne dikkat (Python `lower()` Türkçe kurala uymaz, özel fonksiyon yazılmalı).

### 7.2 Sınıflandırma (`classify.py`)
1. **Kural tabanlı (MVP):**
   - Staj sinyali: staj, stajyer, intern, internship, uzun dönem stajyer, part-time stajyer, genç yetenek, yeni mezun programı (ayrı etiket)
   - Yazılım sinyali: yazılım, software, backend, frontend, full stack, mobile, android, ios, data, veri, yapay zeka, AI, ML, DevOps, cloud, test/QA, siber güvenlik, gömülü, oyun geliştirme, bilgisayar mühendisliği
   - Negatif sinyal: satış, muhasebe, insan kaynakları, pazarlama, çağrı merkezi, depo, kasiyer (yazılım sinyali yoksa → IRRELEVANT)
   - "Zorunlu staj" ve "uzun dönem / part-time" bayrakları ayrıca işaretlenir (4. sınıf öğrencisi için önemli).
2. **LLM (v2, opsiyonel):** Kurallar kararsız kaldığında (skor eşik aralığında) Claude Haiku'ya başlık + ilk 1000 karakter gönderilir, JSON çıktı istenir: `{type, cities, work_mode, is_software, summary_tr}`. Günlük çağrı limiti ve sonuç önbelleği olmalı. Uygulayan ajan güncel Claude API dokümanına bakmalı.

### 7.3 Puanlama (`score.py`)
```
score = 40·(yazılım uyumu) + 20·(şehir uyumu) + 15·(tazelik: son 3 gün)
      + 10·(son başvuru yakın ama geçmemiş) + 10·(kaynak güvenilirliği)
      + 5·(zorunlu staj kabul ediyor)
```
Kullanıcı başına eşik (varsayılan 50). Kullanıcı "İlgilenmiyorum" dediği şirketlere ileride negatif ağırlık verilebilir.

---

## 8. Telegram Bot Tasarımı

### 8.1 Komutlar
| Komut | İşlev |
|---|---|
| `/start` | Karşılama + kurulum sihirbazı (şehir → tür → mod) |
| `/sehirler` | Inline butonlarla şehir seç/kaldır (+ "Uzaktan") |
| `/filtre` | Dahil/hariç anahtar kelimeler |
| `/tur` | Staj / Etkinlik / Haber aç-kapat |
| `/mod` | Anlık · Günlük özet (saat seçimi) · Haftalık |
| `/sessiz 23-08` | Sessiz saatler |
| `/son` | Son 24 saatte eşleşen ilanlar |
| `/ara <kelime>` | Veritabanında arama |
| `/kaydedilenler` | ⭐ ile kaydedilen ilanlar + son başvuru tarihleri |
| `/durum` | Kaynak sağlığı, son tarama zamanı (admin) |
| `/durdur` · `/devam` | Bildirimleri durdur/devam ettir |

### 8.2 Mesaj formatı (örnek)
```
🎓 STAJ · İstanbul (Hibrit)
Backend Developer Intern — Trendyol
📅 Son başvuru: 15 Ocak 2027 (59 gün kaldı)
🏷️ zorunlu staj ✓ · uzun dönem ✓ · python, go
🔗 Kaynak: Greenhouse, Youthall

[🔗 İlana Git] [⭐ Kaydet] [✅ Başvurdum] [🚫 İlgilenmiyorum]
```
Etkinlikler için 📢, haberler için 📰 kullanılır; etkinlikte tarih/saat ve "takvime ekle" (.ics) linki eklenebilir.

### 8.3 Teknik kurallar
- Telegram limitleri: aynı sohbete saniyede ~1 mesaj, toplamda saniyede ~30 mesaj → Notifier'da **token bucket kuyruğu**. `RetryAfter` hatasında bekleyip tekrar dene.
- `parse_mode=HTML` kullan ve **tüm dinamik metni escape et** (`html.escape`). Kaynaklardan gelen metin güvenilmezdir.
- Long polling (webhook gerekmez → sunucuda domain/SSL gerekmez).
- Bot tek kullanıcılı başlayabilir ama veri modeli çok kullanıcılı tasarlanmıştır (arkadaşlarına da açabilirsin). Erişimi `ALLOWED_CHAT_IDS` ile sınırla.

---

## 9. Riskler ve Önlemler

| Risk | Etki | Önlem |
|---|---|---|
| Site HTML yapısı değişir, toplayıcı bozulur | İlan kaçırılır | `source_runs` ile sağlık takibi: 3 ardışık hata veya 0 sonuç → admin'e Telegram uyarısı; her toplayıcı için fixture tabanlı test |
| IP engeli / Cloudflare | Kaynak kullanılamaz | Düşük frekans, rate limit, cache; engelleyen siteyi e-posta alarmı yöntemine taşı |
| Hukuki / kullanım şartları ihlali | Hesap/IP yasaklanması | robots.txt kontrolü, resmî API/RSS/e-posta öncelikli, sadece başlık+link sakla (içeriği yeniden yayınlama), kişisel veri toplama |
| Spam (çok fazla bildirim) | Bot görmezden gelinir | Puan eşiği, özet modu, dedup, sessiz saatler |
| Yanlış şehir tespiti | Alakasız bildirim | Konum sözlüğü + "şehir bilinmiyor" item'larını ayrı ve düşük öncelikli gönder |
| Bot token'ı sızar | Bot ele geçirilir | `.env` git'e girmez (`.gitignore`), `.env.example` ile şablon, BotFather'dan token yenileme |
| Tarih formatları (TR: "3 gün önce", "15 Ocak") | Yanlış tazelik | `dateparser` kütüphanesi (Türkçe destekli) veya özel ayrıştırıcı + testler |
| Sunucu kapanır | Bildirim gelmez | Docker `restart: unless-stopped`, günlük "hayattayım" kalp atışı mesajı (opsiyonel) |

---

## 10. Yol Haritası

| Faz | Süre | Kapsam | Çıktı |
|---|---|---|---|
| **Faz 0 — Temel** | 1 gün | İskelet, sözleşmeler, DB, config | Boş ama çalışan proje |
| **Faz 1 — MVP** | 3–5 gün | Bot (/start, /sehirler, /tur), 2–3 ATS + Youthall + Kommunity + RSS, kural tabanlı pipeline, anlık bildirim | Telefonuna ilk gerçek staj bildirimi gelir |
| **Faz 2 — v1** | 1 hafta | Diğer ilan siteleri, savunma sanayii portalları, Gmail alarmları, butonlar, özet modu, hatırlatmalar, sağlık takibi, Docker dağıtımı | 7/24 çalışan bot |
| **Faz 3 — v2** | isteğe bağlı | LLM sınıflandırma/özet, geri bildirimle puan öğrenme, web panel, .ics takvim | Daha akıllı bot |

---

## 11. Ek Öneriler (staj arayışın için)

- **Okulunun staj takvimini** config'e ekle: zorunlu staj dönemine göre "bu ilan senin dönemine uyuyor mu?" bilgisi verilebilir.
- **"Başvurdum" takibi:** Botu küçük bir başvuru takip sistemine çevir (başvurduğun şirketler, tarihleri, durumları). Mülakat dönemlerinde çok işe yarar.
- **Haftalık rapor:** "Bu hafta 23 yeni staj, 6 etkinlik; en çok ilan: İstanbul" gibi bir özet.
- **Bu proje CV'ne yazılabilir.** Async Python, scraping, veritabanı, bot ve Docker dağıtımı içeren, gerçekten kullanılan bir proje. GitHub'da düzgün README ile yayınla (token'lar hariç). Staj mülakatlarında konuşmak için iyi bir konu olur.
