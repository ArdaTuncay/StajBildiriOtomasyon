# Oracle Cloud Always Free'ye Kurulum

Bu rehber botu Oracle'ın ücretsiz sanal sunucusunda 7/24 çalıştırmayı adım adım anlatır.
Toplam süre yaklaşık 30–45 dakika. Kurulumdan sonra bilgisayarını kapatsan da bot çalışmaya devam eder.

> Oracle arayüzü zaman zaman değişir. Menü adları buradakinden biraz farklı olabilir.

---

## 0. Önce bil: ücretler ve "boşta kalan sunucu" kuralı

- **Always Free kaynaklar ücretsizdir.** Kayıtta kimlik doğrulaması için kredi kartı istenir ve
  küçük bir provizyon çekilip iade edilebilir. Hesap "Free Tier" olarak kaldığı sürece ücretli kaynak açılamaz,
  dolayısıyla yanlışlıkla fatura çıkmaz.
- **Boşta kalan sunucu geri alınabilir.** Oracle, Always Free hesaplarda 7 gün boyunca CPU, ağ (ve A1'de
  bellek) kullanımı çok düşük kalan sunucuları "boşta" sayıp kapatabileceğini belirtiyor. Bu bot çok az
  kaynak kullandığı için bu kurala takılabilir.
  - Sunucu geri alınırsa bot durur. Veritabanı yedeğin varsa (bkz. 7. adım) yeni sunucuda dakikalar içinde geri kurulur.
  - Kesin çözüm: hesabı **Pay As You Go**'ya yükseltmek. Bu kural o hesaplarda uygulanmıyor ve
    Always Free kaynaklar ücretsiz kalmaya devam ediyor. Ama artık ücretli kaynak açmak *mümkün* olduğu için
    **Billing → Budgets** altında ör. 1 $ bütçe ve e-posta uyarısı tanımla.
  - Önerim: önce Free Tier ile başla. Sunucu bir kez geri alınırsa Pay As You Go'ya geç.

## 1. Hesap aç

1. https://www.oracle.com/cloud/free/ → **Start for free**.
2. **Home Region** seçimi kalıcıdır ve sonradan değiştirilemez. Türkiye'ye yakın olarak *Germany Central
   (Frankfurt)* veya *Netherlands Northwest (Amsterdam)* iyi seçeneklerdir.

## 2. Sunucuyu oluştur

**Compute → Instances → Create instance**

| Ayar | Değer |
|---|---|
| Name | `stajbot` |
| Image | **Canonical Ubuntu 24.04** (Change image ile seç) |
| Shape | **Ampere → VM.Standard.A1.Flex**, 1 OCPU + 6 GB RAM (fazlasıyla yeter) |
| Shape, A1 "Out of capacity" hatası verirse | **AMD → VM.Standard.E2.1.Micro** (1 GB RAM; kurulum betiği swap ekler) |
| Networking | Varsayılan VCN + **public IPv4 adresi ata** |
| SSH keys | **Generate a key pair for me** → *Save private key* (`ssh-key-....key` dosyasını sakla!) |

**Create** de ve durum **Running** olana kadar bekle. Sayfadaki **Public IP address** değerini not al.

> Gelen bağlantı için ek port açmaya gerek yok. Bot Telegram'a kendisi bağlanıyor (long polling).
> Yalnızca varsayılan SSH (22) açık kalır.

## 3. Sunucuya bağlan (Windows PowerShell)

```powershell
# İndirdiğin anahtarı güvenli bir yere taşı ve yalnızca kendine okuma izni ver
mkdir $HOME\.ssh -Force
move $HOME\Downloads\ssh-key-*.key $HOME\.ssh\oracle-stajbot.key
icacls $HOME\.ssh\oracle-stajbot.key /inheritance:r /grant:r "$($env:USERNAME):R"

ssh -i $HOME\.ssh\oracle-stajbot.key ubuntu@<PUBLIC_IP>
```

## 4. Projeyi sunucuya indir (özel repo → deploy key)

Repo özel olduğu için sunucunun GitHub'a salt okunur erişimi olmalı. Sunucuda şunları çalıştır:

```bash
ssh-keygen -t ed25519 -C "stajbot-oracle" -f ~/.ssh/github_deploy -N ""
cat ~/.ssh/github_deploy.pub
```

Çıkan satırı kopyala → GitHub'da repo → **Settings → Deploy keys → Add deploy key**
(Title: `oracle`, *Allow write access* kutusunu **işaretleme**) → Add key.

```bash
cat >> ~/.ssh/config <<'EOF'
Host github.com
  IdentityFile ~/.ssh/github_deploy
  IdentitiesOnly yes
EOF
git clone git@github.com:ArdaTuncay/StajBildiriOtomasyon.git
cd StajBildiriOtomasyon
```

## 5. Docker'ı kur

```bash
bash deploy/oracle-setup.sh
exit                                  # docker grubunun etkinleşmesi için çık ve
ssh -i ... ubuntu@<PUBLIC_IP>         # yeniden bağlan
cd StajBildiriOtomasyon
```

## 6. Ayarları yap ve başlat

```bash
cp .env.example .env
nano .env        # TELEGRAM_BOT_TOKEN=... yaz.  Kaydet: Ctrl+O, Enter · Çık: Ctrl+X
docker compose up -d --build          # ilk derleme birkaç dakika sürer
docker compose logs -f                # "bot hazır: @..." satırını gör (çıkış: Ctrl+C)
```

**Chat ID'ni öğren:** Telegram'da bota `/start` yaz. Bot "🔒 Bu bot özel. Chat ID'n: 123456789" diye yanıt verir.

```bash
nano .env                             # ADMIN_CHAT_ID=123456789
docker compose up -d                  # .env değişince yeniden oluşturur
```

Bot şimdi "🚀 StajBot başladı" mesajı atar. `/start` ile kurulum sihirbazını tamamla.

## 7. Günlük kullanım

| İş | Komut (proje klasöründe) |
|---|---|
| Loglar | `docker compose logs -f --tail 100` |
| Durum | `docker compose ps` · Telegram'da `/durum` |
| Yeni sürümü al | `bash deploy/update.sh` |
| config.yaml değişti | `docker compose restart` |
| Yedek al | `bash deploy/backup.sh` (yedek `backups/` klasörüne) |
| Günlük otomatik yedek | `crontab -e` → `30 4 * * * cd ~/StajBildiriOtomasyon && bash deploy/backup.sh` |
| Tek toplayıcıyı dene | `docker compose run --rm stajbot python -m stajbot --run-once lever` |
| Durdur / başlat | `docker compose stop` · `docker compose start` |

**Yedeği bilgisayarına indir** (PowerShell):
```powershell
scp -i $HOME\.ssh\oracle-stajbot.key "ubuntu@<PUBLIC_IP>:StajBildiriOtomasyon/backups/*.db" .
```

**Yedekten geri yükle** (yeni sunucuda):
```bash
docker compose up -d && docker compose stop
docker compose cp backups/stajbot-XXXX.db stajbot:/app/var/stajbot.db
docker compose start
```

## Sorun giderme

- **`permission denied ... docker.sock`**: Kurulumdan sonra oturumu kapatıp yeniden bağlanmadın.
- **Bot yanıt vermiyor**: `docker compose logs --tail 50`. `TELEGRAM_BOT_TOKEN` hatalıysa `InvalidToken` görürsün.
- **"Conflict: terminated by other getUpdates request"**: Bot aynı anda iki yerde çalışıyor
  (ör. kendi bilgisayarında da açık). Birini kapat.
- **Lever çok yavaş**: Normal, büyük panolar dakikalar sürebiliyor (bkz. DEVAM_RAPORU §4). Zaman aşımı 600 sn.
