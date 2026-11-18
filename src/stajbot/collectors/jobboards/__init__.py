"""Türk iş/kariyer platformları toplayıcıları (A3).

Değerlendirilen ve KULLANILMAYAN kaynaklar (kontrol: 2026-11-18):
- Youthall: robots.txt izin veriyor, ama Kullanıcı Sözleşmesi 14.4 "bot, kazıyıcı veya benzeri
  otomatik araçlarla veri toplamak" yasak diyor → e-posta alarmı (A5).
- Kariyer.net: otomatik istemcilere 403 dönüyor (şartlar sayfası bile okunamadı) → e-posta
  alarmı (A5).
- Kariyer Kapısı / Ulusal Staj Programı: ilanlar e-Devlet girişi arkasında; dönem API'si
  (uspapi.iskur.gov.tr) 401 → dönem duyuruları haber olarak (A5: RSS / haber).
- Coderspace: ayrı iş ilanı bölümü yok; hackathon, bootcamp ve yetenek programları etkinlik
  olarak A4'te.
"""
