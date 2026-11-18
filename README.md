# StajBot

Seçtiğin şehirlerdeki **yazılım stajı ilanlarını**, **yazılım etkinliklerini** ve faydalı **haberleri**
toplayıp Telegram'dan bildiren kişisel bot.

- Şirketlerin resmî ilan API'lerinden (Greenhouse, Lever) düzenli aralıklarla ilan çeker.
- Konumu (81 il + ilçe/teknokent) ve türü (staj / etkinlik / haber / alakasız) kendisi tespit eder.
- Aynı ilanı farklı kaynaklardan gelse bile bir kez gönderir.
- Bildirimi anlık, günlük veya haftalık özet olarak gönderir. Sessiz saat, anahtar kelime filtresi,
  ⭐ kaydet ve son başvurudan önce hatırlatma desteği var.
- Bir kaynak bozulursa (3 ardışık hata veya 3 kez 0 sonuç) admin'e uyarı gönderir.

Mimari: [docs/RAPOR.md](docs/RAPOR.md) · Görevler: [docs/GOREVLER.md](docs/GOREVLER.md) ·
Güncel durum: [docs/DEVAM_RAPORU.md](docs/DEVAM_RAPORU.md)

## 1. Telegram botunu oluştur

1. Telegram'da **@BotFather** → `/newbot` → bir ad ve `..._bot` ile biten bir kullanıcı adı ver.
2. Verdiği token'ı (`123456789:AA...`) kopyala.
3. `.env.example` dosyasını `.env` olarak kopyala ve `TELEGRAM_BOT_TOKEN=` satırına yapıştır.
4. **Chat ID'ni bilmiyorsan** boş bırak. Botu çalıştırıp `/start` yazınca bot sana ID'ni söyler. Onu
   `ADMIN_CHAT_ID=` satırına yazıp botu yeniden başlat. Başka kişilere izin vermek için `ALLOWED_CHAT_IDS=111,222`.

### İsteğe bağlı: e-posta iş alarmları

Youthall, Kariyer.net ve LinkedIn ilanları doğrudan okunamıyor, ama iş alarmı e-postaları bota yönlendirilebilir.
Adım adım rehber: **[docs/GMAIL_KURULUM.md](docs/GMAIL_KURULUM.md)** (ayrı Gmail hesabı + uygulama şifresi, ~20 dk).

## 2. Sunucuya kur (önerilen: Oracle Cloud Always Free)

Adım adım rehber: **[docs/ORACLE_KURULUM.md](docs/ORACLE_KURULUM.md)**. Kısaca:

```bash
git clone git@github.com:ArdaTuncay/StajBildiriOtomasyon.git && cd StajBildiriOtomasyon
bash deploy/oracle-setup.sh           # swap + Docker (bir kez)
cp .env.example .env && nano .env
docker compose up -d --build
```

Docker kurulu herhangi bir Linux makinede (VPS, Raspberry Pi) de aynı komutlarla çalışır.

## 3. Yerel geliştirme (Windows)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m stajbot --check             # ayarlar + veritabanı + toplayıcı listesi
.venv\Scripts\python -m stajbot --run-once lever    # tek toplayıcı, sonucu yazdırır (DB/mesaj yok)
.venv\Scripts\python -m stajbot --dry-run           # tüm etkin toplayıcılar, aynı şekilde
.venv\Scripts\python -m stajbot                     # bot + zamanlayıcı
.venv\Scripts\python -m pytest -q                   # testler (ağa çıkmaz)
.venv\Scripts\python -m ruff format . ; .venv\Scripts\python -m ruff check .
```

> Bot aynı anda yalnızca bir yerde çalışabilir. Sunucudayken yerelde de başlatırsan Telegram
> "Conflict" hatası verir.

## 4. Bot komutları

| Komut | İşlev |
|---|---|
| `/start` | Kurulum sihirbazı: şehir → tür → mod |
| `/sehirler` | Şehir seç/kaldır (+ uzaktan) |
| `/tur` | Staj / etkinlik / haber aç-kapat |
| `/mod` · `/saat 9` | Anlık · günlük · haftalık özet ve özet saati |
| `/filtre +python -satış` | Anahtar kelime filtresi (`/filtre temizle`) |
| `/sessiz 23-08` | Sessiz saatler (`/sessiz kapat`) |
| `/son` | Son 24 saatte eşleşenler |
| `/ara kelime` | Veritabanında ara |
| `/kaydedilenler` | ⭐ ile kaydettiklerin |
| `/ayarlar` | Mevcut ayarların |
| `/durdur` · `/devam` | Bildirimleri durdur / sürdür |
| `/durum` | Kaynak sağlığı (yalnızca admin) |

## 5. Zamanlama

| İş | Ne zaman |
|---|---|
| Her toplayıcı | `config.yaml` → `interval_minutes` (Greenhouse 3 saatte, Lever 6 saatte bir) |
| Bekleyen anlık bildirimler | 5 dakikada bir |
| Günlük / haftalık özet | Her saat başı kontrol, kullanıcının saatinde gönderilir (haftalık: Pazartesi) |
| Son başvuru hatırlatması | Her gün 10:00 (kaydedilenlerden 3 gün ve 1 gün kalanlar) |

## 6. Yeni kaynak ekleme

1. `src/stajbot/collectors/` altına bir dosya aç. Başına kaynak notunu yaz: yöntem, robots.txt durumu, kontrol tarihi.
2. Toplayıcıyı yaz:

   ```python
   from stajbot.collectors.base import BaseCollector, register_collector
   from stajbot.models import RawItem


   @register_collector
   class OrnekCollector(BaseCollector):
       name = "ornek"
       default_interval_minutes = 240

       async def fetch(self) -> list[RawItem]:
           data = await self.http.get_json("https://ornek.com/api/ilanlar")
           return [
               RawItem(
                   source=self.name,
                   url=d["url"],
                   title=d["baslik"],
                   company=d.get("firma"),
                   location_text=d.get("sehir"),
               )
               for d in data
           ]
   ```

3. Kurallar:
   - Toplayıcı yalnızca `list[RawItem]` döner. DB'ye yazmaz, mesaj göndermez.
   - Tüm istekler `self.http` üzerinden yapılır (hız sınırı ve robots.txt kontrolü orada).
   - Önce resmî API veya RSS ara. Kullanım şartları yasaklıyorsa scraping yapma.
4. Test yaz: kayıtlı yanıtı `tests/fixtures/` altına koy ve `respx` ile taklit et. Testler ağa çıkmaz.
5. `config.yaml` → `collectors.ornek: { enabled: true, interval_minutes: 240 }`.
6. `python -m stajbot --run-once ornek` ile gerçek sonucu kontrol et.

Ayrıntılar: `CLAUDE.md` ve [docs/RAPOR.md](docs/RAPOR.md) §5.
