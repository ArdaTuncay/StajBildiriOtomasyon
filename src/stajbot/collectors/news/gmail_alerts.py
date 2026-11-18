"""Gmail iş alarmı toplayıcısı (IMAP + uygulama şifresi).

Kaynak notu (kontrol: 2026-11-18)
- Neden: Youthall (sözleşme botları yasaklıyor) ve Kariyer.net (otomatik isteklere 403) doğrudan
  okunamıyor. Bunların ve LinkedIn/Indeed'in iş alarmı e-postaları, bot için açılmış AYRI bir
  Gmail hesabına gelir; bot yalnızca KENDİ gelen kutusunu okur. Sitelere istek atılmaz.
- Yöntem: IMAP (imap.gmail.com:993, SSL) + Google "uygulama şifresi". Kurulum:
  docs/GMAIL_KURULUM.md. Gmail API + OAuth yerine IMAP seçildi:
    * Google Cloud projesi / OAuth onay ekranı gerekmez (5 dakikalık kurulum).
    * OAuth uygulaması "Testing" modunda kalırsa yenileme token'ı 7 günde düşer; IMAP'te
      böyle bir süre yok. Ek bağımlılık da gerekmez (imaplib, email: standart kütüphane).
- Gelen kutusu SALT OKUNUR açılır (BODY.PEEK): e-postalar okundu yapılmaz, etiket eklenmez.
  Her turda son `days` (varsayılan 3) günün e-postaları okunur; aynı ilan tekrar gelirse
  pipeline'ın tekrar elemesi (fingerprint) yakalar. Böylece toplayıcı yan etkisiz kalır.
- Kimlik bilgileri .env: GMAIL_ADDRESS, GMAIL_APP_PASSWORD (asla log'a yazılmaz).
"""

from __future__ import annotations

import asyncio
import email
import imaplib
from collections.abc import Callable
from datetime import date, timedelta
from email import policy
from typing import Any, ClassVar

from stajbot.collectors.base import BaseCollector, register_collector
from stajbot.collectors.jobboards.common import CollectorError
from stajbot.collectors.news.email_parsers import parse_alert_email
from stajbot.config import CollectorSettings, EnvSettings
from stajbot.models import RawItem

IMAP_HOST = "imap.gmail.com"
MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

ImapFactory = Callable[[str], Any]


def imap_since(d: date) -> str:
    """IMAP SINCE biçimi (yerelleştirmeden bağımsız): 15-Nov-2026."""
    return f"{d.day}-{MONTHS_EN[d.month - 1]}-{d.year}"


@register_collector
class GmailAlertsCollector(BaseCollector):
    name = "gmail_alerts"
    default_interval_minutes = 30
    alert_on_empty: ClassVar[bool] = False  # yeni alarm e-postası yoksa 0 normal

    def __init__(
        self,
        http: Any,
        settings: CollectorSettings | None = None,
        *,
        imap_factory: ImapFactory | None = None,
        credentials: tuple[str, str] | None = None,
        today: Callable[[], date] = date.today,
    ) -> None:
        super().__init__(http, settings)
        self._imap_factory = imap_factory or imaplib.IMAP4_SSL
        self._credentials = credentials
        self._today = today

    def credentials(self) -> tuple[str, str]:
        if self._credentials is not None:
            return self._credentials
        env = EnvSettings()
        if not env.gmail_address or env.gmail_app_password is None:
            raise CollectorError(
                "GMAIL_ADDRESS / GMAIL_APP_PASSWORD .env'de yok (docs/GMAIL_KURULUM.md)"
            )
        return env.gmail_address, env.gmail_app_password.get_secret_value()

    async def fetch(self) -> list[RawItem]:
        address, password = self.credentials()
        messages = await asyncio.to_thread(self._read_messages, address, password)
        items: dict[str, RawItem] = {}
        for raw in messages:
            msg = email.message_from_bytes(raw, policy=policy.default)
            for item in parse_alert_email(msg):
                items.setdefault(item.url, item)
        self.log.info("gmail: %d e-posta → %d ilan", len(messages), len(items))
        return list(items.values())

    def _read_messages(self, address: str, password: str) -> list[bytes]:
        days = int(self.options.get("days", 3))
        limit = int(self.options.get("max_messages", 200))
        mailbox = str(self.options.get("mailbox", "INBOX"))
        imap = self._imap_factory(IMAP_HOST)
        try:
            try:
                imap.login(address, password)
            except imaplib.IMAP4.error as exc:
                raise CollectorError(
                    "Gmail girişi başarısız: adres veya uygulama şifresi hatalı / IMAP kapalı"
                ) from exc
            typ, _ = imap.select(mailbox, readonly=True)
            if typ != "OK":
                raise CollectorError(f"Gmail: {mailbox} klasörü açılamadı")
            since = imap_since(self._today() - timedelta(days=days))
            typ, data = imap.search(None, "SINCE", since)
            if typ != "OK":
                raise CollectorError("Gmail: arama başarısız")
            ids = (data[0] or b"").split()[-limit:]
            out: list[bytes] = []
            for num in ids:
                typ, parts = imap.fetch(num, "(BODY.PEEK[])")
                if typ != "OK":
                    continue
                for part in parts:
                    if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], bytes):
                        out.append(part[1])
            return out
        finally:
            try:
                imap.logout()
            except Exception:  # bağlantı zaten kopmuş olabilir
                pass
