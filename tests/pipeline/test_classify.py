import pytest

from stajbot.models import ItemType
from stajbot.pipeline.classify import default_classifier

C = default_classifier()
INT, E, N, X = ItemType.INTERNSHIP, ItemType.EVENT, ItemType.NEWS, ItemType.IRRELEVANT


@pytest.mark.parametrize(
    ("title", "description", "hint", "expected"),
    [
        # --- staj ilanları
        ("Yazılım Geliştirme Stajyeri (Zorunlu)", None, None, INT),
        ("Software Engineering Intern", None, None, INT),
        ("Backend Developer Intern", None, None, INT),
        ("Stajyer - Frontend", None, None, INT),
        ("Mobil Uygulama Geliştirme Stajyeri", None, None, INT),
        ("Data Science Internship 2027", None, None, INT),
        ("Yapay Zeka Stajyeri", None, None, INT),
        ("Siber Güvenlik Stajı", None, None, INT),
        ("Uzun Dönem IT Stajyeri", None, None, INT),
        ("Part-time QA Stajyeri", None, None, INT),
        ("Gömülü Yazılım Stajyeri", None, None, INT),
        ("C# .NET Stajyer", None, None, INT),
        ("Ar-Ge Stajyeri", None, None, INT),
        ("Bilgisayar Mühendisliği Stajyeri", None, None, INT),
        ("Game Developer Intern (Unity)", None, None, INT),
        ("DevOps Intern", None, None, INT),
        ("Genç Yetenek Programı - Yazılım", None, None, INT),
        # genel staj programı: alan belirtilmemiş ama staj
        ("2027 Yaz Staj Programı", None, None, INT),
        # kaynak staj olduğunu biliyor, başlıkta "staj" yok
        ("Java Developer", None, INT, INT),
        # başlık iş, açıklama staj diyor
        ("Backend Developer", "Bu pozisyon 6 aylık uzun dönem stajyer pozisyonudur.", None, INT),
        # --- alakasız
        ("Satış Stajyeri", None, None, X),
        ("Muhasebe Stajyeri", None, None, X),
        ("İnsan Kaynakları Stajyeri", None, None, X),
        ("Marketing Intern", None, None, X),
        ("Finans Stajyeri", "Excel bilgisi", None, X),
        ("Makine Mühendisliği Stajyeri", None, None, X),
        ("International Sales Representative", None, None, X),
        ("Senior Backend Developer", "5+ yıl deneyim", None, X),
        ("Depo Sorumlusu", None, None, X),
        ("Satış Stajyeri", None, INT, X),
        # negatif + yazılım → staj
        ("Satış Teknolojileri Yazılım Stajyeri", None, None, INT),
        # --- etkinlikler
        ("Python İstanbul Meetup #42", None, E, E),
        ("DevFest Ankara 2026", None, E, E),
        ("Kariyer Günü", None, E, E),
        ("Hackathon: Yapay Zeka ile Sağlık", None, None, E),
        ("Yazılım Kariyer Fuarı", None, None, E),
        ("Pazarlama Zirvesi", None, None, X),
        ("Satış Eğitimi", None, E, X),
        # --- haberler
        ("Ulusal Staj Programı başvuruları açıldı", None, N, N),
        ("Yeni yapay zeka modeli tanıtıldı", None, N, N),
        ("Şirket haberleri", "Yazılım ekibimiz büyüyor", N, N),
        ("Hava durumu", "Yarın yağmur var", N, X),
        ("Staj Seferberliği başvuru dönemi", None, None, N),
    ],
)
def test_classify_type(title, description, hint, expected):
    assert C.classify(title, description, hint).type is expected


def test_flags_and_tags():
    c = C.classify(
        "Python Backend Stajyeri",
        "Zorunlu stajını yapacak, haftada 3 gün çalışabilecek, Django bilen öğrenciler.",
    )
    assert c.type is INT
    assert c.is_software
    assert c.is_mandatory_internship is True
    assert c.is_long_term is True
    assert "python" in c.tags and "django" in c.tags


def test_relevance_ordering():
    specific = C.classify("Yazılım Stajyeri").relevance
    body_only = C.classify("Stajyer", "Python ve SQL bilgisi").relevance
    generic = C.classify("Yaz Staj Programı").relevance
    assert specific > body_only > generic > 0


def test_flags_none_when_absent():
    c = C.classify("Yazılım Stajyeri")
    assert c.is_mandatory_internship is None
    assert c.is_long_term is None
