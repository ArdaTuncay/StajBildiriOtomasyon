import email
import imaplib
from datetime import UTC, date, datetime, timedelta
from email import policy
from pathlib import Path

import pytest
import respx

from stajbot.collectors.http import HttpClient
from stajbot.collectors.jobboards.common import CollectorError, StructureError
from stajbot.collectors.news.email_parsers import RULES, parse_alert_email, rules_for
from stajbot.collectors.news.gmail_alerts import GmailAlertsCollector, imap_since
from stajbot.collectors.news.rss import Feed, RSSCollector, entry_to_raw, load_feeds
from stajbot.config import DATA_DIR, CollectorSettings
from stajbot.models import ItemType
from stajbot.pipeline.run import Pipeline
from stajbot.scheduler import alert_on_empty

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "news"


def _bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _msg(name: str):
    return email.message_from_bytes(_bytes(name), policy=policy.default)


# ----------------------------------------------------------------- feeds.yaml


def test_project_feeds_yaml_is_valid():
    feeds = load_feeds(DATA_DIR / "feeds.yaml")
    assert len(feeds) >= 5  # kabul kriteri
    assert len({f.id for f in feeds}) == len(feeds)
    assert all(f.url.startswith("https://") for f in feeds)
    by_id = {f.id: f for f in feeds}
    assert (
        by_id["kariyerkapisi"].hint is None
    )  # staj ilanı da çıkabilir → sınıflandırıcı karar verir
    assert by_id["tubitak"].hint is ItemType.NEWS
    assert by_id["egirisim"].require  # YAML çapası (&opportunity) çözüldü


def test_load_feeds_rejects_duplicates(tmp_path):
    path = tmp_path / "f.yaml"
    path.write_text("feeds:\n  - {id: a, url: 'https://x'}\n  - {id: a, url: 'https://y'}\n")
    with pytest.raises(ValueError):
        load_feeds(path)


def test_feed_require_filter_is_turkish_insensitive():
    feed = Feed(id="x", url="https://x", name="X", require=("staj*", "burs*"))
    assert feed.accepts("YAZILIM STAJYERİ ALIMI")
    assert feed.accepts("Lisans BURSU başvuruları")
    assert not feed.accepts("Sözleşmeli personel ilanı")
    assert Feed(id="y", url="https://y", name="Y").accepts("her şey")


def test_entry_age_filter():
    feed = Feed(id="x", url="https://x", name="X")
    now = datetime(2026, 11, 18, tzinfo=UTC)
    fresh = {
        "title": "Yeni",
        "link": "https://x/1",
        "published_parsed": (2026, 11, 10, 0, 0, 0, 0, 0, 0),
    }
    old = {
        "title": "Eski",
        "link": "https://x/2",
        "published_parsed": (2026, 9, 1, 0, 0, 0, 0, 0, 0),
    }
    assert entry_to_raw(feed, fresh, now, timedelta(days=30)) is not None
    assert entry_to_raw(feed, old, now, timedelta(days=30)) is None
    assert entry_to_raw(feed, {"title": "x", "link": "ftp://x"}, now, timedelta(days=30)) is None


# ------------------------------------------------------------------------ rss


def _rss_collector(http: HttpClient, max_age_days: int = 36500) -> RSSCollector:
    opts = {"feeds_file": str(FIXTURES / "feeds_test.yaml"), "max_age_days": max_age_days}
    return RSSCollector(http, CollectorSettings(enabled=True, options=opts))


@respx.mock
async def test_rss_collects_filters_and_survives_broken_feed(http: HttpClient):
    respx.get("https://feeds.example.com/robots.txt").respond(404)
    respx.get("https://feeds.example.com/kk.xml").respond(
        200, content=_bytes("feed_kariyerkapisi.xml")
    )
    respx.get("https://feeds.example.com/tubitak.xml").respond(
        200, content=_bytes("feed_tubitak.xml")
    )
    respx.get("https://feeds.example.com/atom.xml").respond(200, content=_bytes("feed_atom.xml"))
    respx.get("https://feeds.example.com/bozuk.xml").respond(500)

    items = await _rss_collector(http).fetch()
    by_title = {i.title: i for i in items}
    assert set(by_title) == {
        "TÜRKİYE İSTATİSTİK KURUMU - Bilgi İşlem Stajyeri Alımı (Yazılım Geliştirme)",
        "KAMU KURUMU - Yazılım Stajyeri (eski ilan)",  # max_age_days çok büyük verildi
        "2247-C Stajyer Araştırmacı Burs Programı (STAR) 2026 Yılı 2. Dönem Çağrıları Açıldı",
        "Yapay Zeka Hackathonu başvuruları açıldı",  # Atom
    }
    # sözleşmeli personel, KOBİ ve kahve filtrelendi; boş başlık atlandı; bozuk akış turu düşürmedi
    kk = by_title["TÜRKİYE İSTATİSTİK KURUMU - Bilgi İşlem Stajyeri Alımı (Yazılım Geliştirme)"]
    assert kk.source == "rss:kariyerkapisi" and kk.hint_type is None
    assert kk.company == "Kariyer Kapısı"
    assert kk.description == "Ankara merkezde yazılım geliştirme alanında stajyer alınacaktır."
    assert kk.posted_at == datetime(2026, 11, 17, 6, 0, tzinfo=UTC)
    star = by_title[
        "2247-C Stajyer Araştırmacı Burs Programı (STAR) 2026 Yılı 2. Dönem Çağrıları Açıldı"
    ]
    assert star.hint_type is ItemType.NEWS


@respx.mock
async def test_rss_age_limit_and_all_failed(http: HttpClient):
    respx.get("https://feeds.example.com/robots.txt").respond(404)
    respx.get("https://feeds.example.com/kk.xml").respond(
        200, content=_bytes("feed_kariyerkapisi.xml")
    )
    for name in ("tubitak", "atom", "bozuk"):
        respx.get(f"https://feeds.example.com/{name}.xml").respond(404)
    titles = {i.title for i in await _rss_collector(http, max_age_days=365 * 3).fetch()}
    assert "KAMU KURUMU - Yazılım Stajyeri (eski ilan)" in titles  # 2025: 3 yıl içinde

    respx.get("https://feeds.example.com/kk.xml").respond(503)
    with pytest.raises(StructureError):
        await _rss_collector(http).fetch()


@respx.mock
async def test_rss_items_classified_by_pipeline(http: HttpClient):
    respx.get("https://feeds.example.com/robots.txt").respond(404)
    respx.get("https://feeds.example.com/kk.xml").respond(
        200, content=_bytes("feed_kariyerkapisi.xml")
    )
    respx.get("https://feeds.example.com/tubitak.xml").respond(
        200, content=_bytes("feed_tubitak.xml")
    )
    respx.get("https://feeds.example.com/atom.xml").respond(200, content=_bytes("feed_atom.xml"))
    respx.get("https://feeds.example.com/bozuk.xml").respond(404)
    pipeline = Pipeline()
    enriched = {
        i.title: i for i in (pipeline.enrich(r) for r in await _rss_collector(http).fetch())
    }
    staj = enriched["TÜRKİYE İSTATİSTİK KURUMU - Bilgi İşlem Stajyeri Alımı (Yazılım Geliştirme)"]
    # Şehir açıklamadan çıkarılmaz (A6 kuralı) ve RSS'te konum alanı yok → şehri bilinmeyen staj
    assert staj.type is ItemType.INTERNSHIP and staj.cities == []
    star = enriched[
        "2247-C Stajyer Araştırmacı Burs Programı (STAR) 2026 Yılı 2. Dönem Çağrıları Açıldı"
    ]
    assert star.type is ItemType.NEWS


def test_news_collectors_do_not_alert_on_empty():
    assert alert_on_empty(RSSCollector(None)) is False  # type: ignore[arg-type]
    assert alert_on_empty(GmailAlertsCollector(None)) is False  # type: ignore[arg-type]


# ------------------------------------------------------------- e-posta ayrıştırma


def test_rules_for_sender():
    assert [r.name for r in rules_for("LinkedIn <jobalerts-noreply@linkedin.com>")] == ["linkedin"]
    assert [r.name for r in rules_for("bildirim@e.kariyer.net")] == ["kariyernet"]
    assert rules_for("Ali <ali@example.com>") == RULES  # tanınmayan → hepsi


def test_parse_linkedin_alert():
    items = parse_alert_email(_msg("linkedin_alert.eml"))
    assert [(i.title, i.company, i.location_text) for i in items] == [
        ("Software Engineer Intern", "Trendyol", "İstanbul, Türkiye (Hibrit)"),
        ("Backend Developer Intern & Go", "Getir", "Ankara, Türkiye"),
    ]  # "View job" aynı ilana bağlandı; arama/ayar linkleri ilan değil
    first = items[0]
    assert (
        first.url == "https://www.linkedin.com/jobs/view/4012345678/"
    )  # takip parametreleri atıldı
    assert first.source == "gmail_alerts:linkedin"
    assert first.posted_at == datetime(2026, 11, 18, 5, 30, tzinfo=UTC)
    assert first.raw["subject"].startswith("“software engineer intern”")


def test_parse_kariyernet_alert_with_tracking_links():
    items = parse_alert_email(_msg("kariyernet_alert.eml"))
    assert [(i.title, i.company, i.location_text, i.url) for i in items] == [
        ("Yazılım Stajyeri", "Örnek Yazılım A.Ş.", "İzmir",
         "https://www.kariyer.net/is-ilani/ornek-yazilim-yazilim-stajyeri-4123456"),
        ("Uzun Dönem Stajyer (Yazılım)", "ACME Teknoloji", "İstanbul (Avrupa)",
         "https://www.kariyer.net/is-ilani/acme-uzun-donem-stajyer-yazilim-4199999"),
    ]  # fmt: skip  # hedefi gizli takip linki ve "Tüm ilanlar" atlandı


def test_parse_youthall_alert():
    items = parse_alert_email(_msg("youthall_alert.eml"))
    by_title = {i.title: i for i in items}
    assert set(by_title) == {"IT Infrastructure Internship", "Software Engineer Intern"}
    swe = by_title["Software Engineer Intern"]
    assert swe.url == "https://www.youthall.com/tr/Insider/software-engineer-intern_2044/"
    assert (swe.company, swe.location_text) == ("Insider", "İstanbul")
    assert by_title["IT Infrastructure Internship"].url.endswith(
        "it-infrastructure-internship_1330/"
    )


def test_parse_forwarded_plain_text():
    items = parse_alert_email(_msg("forwarded_plain.eml"))
    by_url = {i.url: i for i in items}
    yh = by_url["https://www.youthall.com/tr/ACME/frontend-developer-intern_5555/"]
    assert yh.title == "Frontend Developer Intern" and yh.source == "gmail_alerts:youthall"
    li = by_url["https://www.linkedin.com/jobs/view/4011111111/"]
    assert li.title == "Linkedin ilanı: Data Science Intern"


def test_parse_newsletter_without_jobs():
    assert parse_alert_email(_msg("newsletter_no_jobs.eml")) == []


# ------------------------------------------------------------------ gmail (IMAP)


class FakeIMAP:
    """imaplib.IMAP4_SSL yerine; çağrıları kaydeder."""

    def __init__(self, messages: list[bytes], *, fail_login: bool = False) -> None:
        self.messages = messages
        self.fail_login = fail_login
        self.calls: list[tuple] = []

    def __call__(self, host: str) -> "FakeIMAP":
        self.calls.append(("connect", host))
        return self

    def login(self, user, password):
        self.calls.append(("login", user))
        if self.fail_login:
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")
        return "OK", [b"ok"]

    def select(self, mailbox, readonly=False):
        self.calls.append(("select", mailbox, readonly))
        return "OK", [str(len(self.messages)).encode()]

    def search(self, charset, *criteria):
        self.calls.append(("search", *criteria))
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.messages)))]

    def fetch(self, num, spec):
        self.calls.append(("fetch", num, spec))
        return "OK", [(b"1 (BODY[] {123}", self.messages[int(num) - 1]), b")"]

    def logout(self):
        self.calls.append(("logout",))
        return "BYE", []


async def test_gmail_collector_reads_readonly_and_parses():
    msgs = [_bytes(n) for n in ("linkedin_alert.eml", "kariyernet_alert.eml", "youthall_alert.eml",
                                "newsletter_no_jobs.eml", "linkedin_alert.eml")]  # fmt: skip
    fake = FakeIMAP(msgs)
    collector = GmailAlertsCollector(
        None,  # type: ignore[arg-type]
        CollectorSettings(options={"days": 3}),
        imap_factory=fake,
        credentials=("stajbot.ornek@gmail.com", "abcd efgh ijkl mnop"),
        today=lambda: date(2026, 11, 18),
    )
    items = await collector.fetch()
    assert len(items) == 6  # 2 LinkedIn + 2 Kariyer.net + 2 Youthall; tekrar eden e-posta birleşti
    assert ("connect", "imap.gmail.com") in fake.calls
    assert ("select", "INBOX", True) in fake.calls  # salt okunur
    assert ("search", "SINCE", "15-Nov-2026") in fake.calls
    assert all(c[2] == "(BODY.PEEK[])" for c in fake.calls if c[0] == "fetch")  # okundu yapmaz
    assert fake.calls[-1] == ("logout",)


async def test_gmail_bad_credentials_and_missing_env(monkeypatch):
    fake = FakeIMAP([], fail_login=True)
    collector = GmailAlertsCollector(None, imap_factory=fake, credentials=("a@b", "yanlis"))  # type: ignore[arg-type]
    with pytest.raises(CollectorError, match="uygulama şifresi"):
        await collector.fetch()
    assert fake.calls[-1] == ("logout",)  # hata olsa da bağlantı kapatıldı

    monkeypatch.delenv("GMAIL_ADDRESS", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    monkeypatch.chdir(FIXTURES)  # .env bulunmayan klasör
    with pytest.raises(CollectorError, match="GMAIL_ADDRESS"):
        await GmailAlertsCollector(None).fetch()  # type: ignore[arg-type]


def test_imap_since_is_locale_independent():
    assert imap_since(date(2026, 1, 5)) == "5-Jan-2026"
    assert imap_since(date(2026, 11, 15)) == "15-Nov-2026"
