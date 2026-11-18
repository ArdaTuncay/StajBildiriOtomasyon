# Gmail İş Alarmı Kurulumu

Bu rehber, **Youthall, Kariyer.net, LinkedIn ve Indeed** iş alarmı e-postalarının bota nasıl ulaşacağını anlatır.
Toplam süre yaklaşık 20 dakika.

## Neden e-posta?

Youthall'ın sözleşmesi botları yasaklıyor, Kariyer.net de otomatik istekleri engelliyor. LinkedIn ve Indeed'den
doğrudan veri çekmek de yasak. Ama bu sitelerin hepsi sana **e-posta ile iş alarmı** gönderebilir. Bot yalnızca
**kendi gelen kutusunu** okur, sitelere hiç istek atmaz. Bu hem kurallara uygun hem de en geniş kapsamlı yöntemdir.

```
LinkedIn / Kariyer.net / Youthall ──e-posta──▶ senin Gmail'in ──filtre ile yönlendir──▶ bot Gmail'i ──IMAP──▶ StajBot
```

---

## 1. Bot için ayrı bir Gmail hesabı aç

1. https://accounts.google.com/signup adresinden yeni bir hesap aç (ör. `stajbot.adin@gmail.com`).
2. **Kendi kişisel hesabını kullanma.** Bota verilen şifre o hesabın tüm e-postalarını okuyabilir; ayrı hesap
   bu riski sıfırlar.

## 2. 2 Adımlı Doğrulama'yı aç (bot hesabında)

Uygulama şifresi oluşturmak için bu adım gerekli.

1. Bot hesabıyla https://myaccount.google.com/security adresine git.
2. **"Google'da oturum açma" → "2 Adımlı Doğrulama"** → telefon numaranla aç.

## 3. Uygulama şifresi oluştur

1. https://myaccount.google.com/apppasswords adresine git (bot hesabıyla).
2. Uygulama adına `StajBot` yaz → **Oluştur**.
3. Ekranda 16 harfli bir şifre çıkar (ör. `abcd efgh ijkl mnop`). **Bu şifre bir daha gösterilmez**, hemen kopyala.

> Sayfa "Bu ayar sizin hesabınız için kullanılamıyor" diyorsa 2 Adımlı Doğrulama henüz açılmamıştır
> (ya da hesap yalnızca güvenlik anahtarıyla korunuyordur).

## 4. IMAP'in açık olduğundan emin ol

Bot hesabının Gmail'inde **⚙️ → Tüm ayarları gör → Yönlendirme ve POP/IMAP** sekmesine git:
- **IMAP erişimi** seçeneği görünüyorsa "IMAP'i etkinleştir" seç ve kaydet.
- Seçenek görünmüyorsa IMAP zaten açıktır (Gmail yeni hesaplarda varsayılan olarak açıyor).

## 5. Bilgileri `.env` dosyasına yaz ve botu aç

Sunucuda (ya da bilgisayarında) proje klasöründeki `.env` dosyasına ekle:

```
GMAIL_ADDRESS=stajbot.adin@gmail.com
GMAIL_APP_PASSWORD=abcd efgh ijkl mnop
```

`config.yaml` içinde `gmail_alerts` satırında `enabled: false` değerini `enabled: true` yap.

---

## 6. İş alarmlarını bota yönlendir

**Önerilen yol: alarmları kendi hesaplarında kur, e-postaları Gmail filtresiyle bota yönlendir.**

Neden?
- Bot adresiyle yeni site hesapları açmana gerek kalmaz. LinkedIn'in kullanıcı sözleşmesi ikinci veya sahte hesabı
  yasaklıyor.
- Zaten kurulu alarmların varsa olduğu gibi kullanılır.

### 6a. Kişisel Gmail'inde yönlendirme adresi ekle

1. **Kişisel** Gmail'inde **⚙️ → Tüm ayarları gör → Yönlendirme ve POP/IMAP → "Yönlendirme adresi ekle"** → bot
   adresini yaz.
2. Google, bot adresine bir **onay e-postası** gönderir. Bot hesabına girip içindeki bağlantıya tıkla.
3. Yönlendirme ayarını "**Yönlendirmeyi devre dışı bırak**" olarak bırak. Her şeyi değil, yalnızca filtredeki
   e-postaları yönlendireceğiz.

### 6b. Filtre oluştur

1. Kişisel Gmail'inin arama kutusundaki **⚙ (arama seçenekleri)** simgesine tıkla.
2. **Kimden** alanına şunu yapıştır:
   ```
   jobalerts-noreply@linkedin.com OR kariyer.net OR youthall.com OR indeed.com
   ```
3. **Filtre oluştur** → **"Şuraya yönlendir: stajbot.adin@gmail.com"** seçeneğini işaretle → **Filtre oluştur**.

Filtrelenen e-postalar kişisel kutunda da kalır; bot yalnızca bir kopyasını alır.

### 6c. Sitelerde alarm kur (kendi hesabınla)

| Site | Nerede | Önerilen ayar |
|---|---|---|
| **LinkedIn** | İşler → `Software Engineer Intern` ara, konum **Türkiye** → **"İş ilanı bildirimi"** anahtarını aç | Sıklık: **Günlük**, e-posta ile. Ayrıca `Yazılım Stajyeri`, `Backend Intern` gibi aramalar da ekleyebilirsin |
| **Kariyer.net** | Aday hesabın → ilan ara: `yazılım stajyer`, şehir seç → **"İş Alarmı Oluştur"** | E-posta bildirimi açık, günlük |
| **Youthall** | Hesabın → Ayarlar → **Bildirim / e-posta tercihleri** | İlan önerileri ve bülten e-postaları açık; ilgi alanı: Yazılım / Bilgi Teknolojileri |
| **Indeed** (isteğe bağlı) | tr.indeed.com → `yazılım stajyer` ara → **"İş ilanı uyarısı al"** | Günlük |

> Menü adları sitelere göre değişebilir. Aradığın şey her sitede "iş alarmı / job alert / bildirim" adıyla geçer.

---

## 7. Dene

```bash
# bilgisayarında
.venv\Scripts\python -m stajbot --run-once gmail_alerts

# sunucuda
docker compose run --rm stajbot python -m stajbot --run-once gmail_alerts
docker compose up -d     # .env değiştiyse
```

Çıktıda son 3 günün alarm e-postalarındaki ilanlar listelenir. İlk alarm e-postası gelene kadar 0 görmen normal.

## Nasıl çalışır?

- Bot 30 dakikada bir, son 3 günün e-postalarını **salt okunur** okur. E-postaları okundu olarak işaretlemez,
  silmez, etiket eklemez.
- E-postadaki ilan bağlantılarını bulur. Takip (tracking) bağlantılarının içine gömülü asıl adresi de çözer.
  Başlık, şirket ve şehir bilgisini e-postadan alır.
- Aynı ilan birden fazla e-postada veya Youthall/Kariyer.net dışındaki kaynaklarda görünürse **tek bildirim** gelir.

## Sorun giderme

| Belirti | Çözüm |
|---|---|
| `Gmail girişi başarısız` | Uygulama şifresini yeniden kopyala (boşluklarla veya boşluksuz yazmak fark etmez). 2 Adımlı Doğrulama kapatılırsa uygulama şifreleri iptal olur |
| `GMAIL_ADDRESS / GMAIL_APP_PASSWORD .env'de yok` | `.env` dosyasını kontrol et; sunucuda `docker compose up -d` ile yeniden başlat |
| E-posta geliyor ama 0 ilan çıkıyor | Sitenin e-posta biçimi beklenenden farklı olabilir. Gmail'de e-postayı aç → **⋮ → "Orijinali göster" → "Orijinali indir"** → `.eml` dosyasını bana ver; ayrıştırıcıyı ona göre güncelleyelim |
| Yönlendirme çalışmıyor | 6a'daki onay e-postasının bot hesabında onaylandığını ve filtrenin "Şuraya yönlendir" seçeneğiyle kaydedildiğini kontrol et |

## Güvenlik

- Uygulama şifresi yalnızca `.env` içinde durur. `.env` git'e eklenmez ve loglara yazılmaz.
- Şifre sızdığını düşünürsen https://myaccount.google.com/apppasswords adresinden sil ve yenisini oluştur.
- Bot hesabını başka hiçbir şey için kullanma.

---

### Neden Gmail API değil?

İlk planda Gmail API + OAuth vardı. IMAP + uygulama şifresi şu nedenlerle seçildi:
- **Daha kısa kurulum:** Google Cloud projesi, OAuth onay ekranı ve token dosyası gerekmiyor.
- **Süre sınırı yok:** "Testing" modundaki bir OAuth uygulamasının yenileme token'ı **7 günde** geçersiz oluyor ve
  bot sessizce durur. IMAP'te böyle bir süre yok.
- **Ek bağımlılık yok:** Python'un standart kütüphanesi yetiyor.
