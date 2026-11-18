"""Yazılım etkinlikleri toplayıcıları (A4).

Değerlendirilen ve KULLANILMAYAN kaynaklar (kontrol: 2026-11-18):
- Devpost: Kullanım şartları açıkça yasaklıyor ("automated software, devices, scripts robots …
  to access, 'scrape,' 'crawl' or 'spider' the Site").
- Eventbrite: Şartlar metni hiçbir adresten okunamadı (JS ile yükleniyor / 404); herkese açık
  arama API'si yok; Türkiye teknoloji etkinlikleri için değeri düşük → atlandı.
- Meetup: Şartlar 5.4 yalnızca TİCARİ amaçlı otomatik veri çekmeyi yasaklıyor ("gri"); ama sayfalar
  ağır JS ve resmî API Meetup Pro gerektiriyor. Ertelendi; gerekirse sonra.
- Teknofest (yarışma takvimi): yarışmaların çoğu yazılım dışı (roket, İHA…), etkinlik olarak
  gürültü üretir. A5'te "haber" olarak (başvuru dönemi duyurusu) değerlendirilebilir.
"""
