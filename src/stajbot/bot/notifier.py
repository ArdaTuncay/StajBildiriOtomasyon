"""Bekleyen gönderimleri Telegram'a ileten kuyruk.

    notifier = Notifier(app.bot, db, settings)
    await notifier.send_pending()            # anlık mod kullanıcıları (toplayıcı turundan sonra)
    await notifier.send_digests()            # saatte bir: günlük / haftalık özetler
    await notifier.send_deadline_reminders() # günde bir: kaydedilenlerin son başvuru hatırlatması
    await notifier.send_admin_alert("...")   # sağlık takibi (A7)

Gönderimler sırasında veritabanı oturumu açık tutulmaz; her durum güncellemesi kısa bir
oturumda yazılır (SQLite yazma kilidi bot komutlarını bekletmesin).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardMarkup, LinkPreviewOptions
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter, TelegramError

from stajbot.bot.formatting import (
    days_left,
    esc,
    format_digest_by_type,
    format_item,
    format_reminder,
)
from stajbot.bot.keyboards import item_keyboard
from stajbot.config import Settings
from stajbot.db import Database, repo
from stajbot.models import Delivery, DeliveryStatus, Feedback, Item, NotifyMode, UserPrefs, utcnow
from stajbot.pipeline.run import is_expired

log = logging.getLogger(__name__)

INSTANT_DIGEST_THRESHOLD = 10  # anlık modda bundan fazla birikirse tek özet mesajı
REMINDER_DAYS = (3, 1)
PENDING_FETCH_LIMIT = 1000
MAX_RETRY_AFTER_SECONDS = 60.0

Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]


def in_quiet_hours(start: int | None, end: int | None, hour: int) -> bool:
    """Sessiz saat aralığı [start, end); gece yarısını geçen aralıkları da destekler."""
    if start is None or end is None or start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


class RateLimiter:
    """Aynı sohbete en az `per_chat_interval` sn arayla, toplamda saniyede ≤ `global_rate` mesaj."""

    def __init__(
        self,
        per_chat_interval: float = 1.0,
        global_rate: int = 25,
        *,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.per_chat_interval = per_chat_interval
        self.global_rate = global_rate
        self._clock = clock
        self._sleep = sleep
        self._last: dict[int, float] = {}
        self._window: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def wait(self, chat_id: int) -> None:
        async with self._lock:
            while True:
                now = self._clock()
                while self._window and self._window[0] <= now - 1.0:
                    self._window.popleft()
                delay = 0.0
                last = self._last.get(chat_id)
                if last is not None:
                    delay = last + self.per_chat_interval - now
                if len(self._window) >= self.global_rate:
                    delay = max(delay, self._window[0] + 1.0 - now)
                if delay <= 0:
                    break
                await self._sleep(delay)
            self._last[chat_id] = now
            self._window.append(now)


class SendStatus(StrEnum):
    SENT = "sent"
    BLOCKED = "blocked"  # kullanıcı botu engelledi / sohbet yok
    FAILED = "failed"  # kalıcı hata (BadRequest vb.)
    RETRY_LATER = "retry_later"  # ağ hatası: kayıt pending kalır


@dataclass(frozen=True)
class SendResult:
    status: SendStatus
    message_id: int | None = None
    error: str | None = None


def _retry_seconds(exc: RetryAfter) -> float:
    value: Any = exc.retry_after
    if isinstance(value, timedelta):
        return value.total_seconds()
    return float(value)


class Notifier:
    def __init__(
        self,
        bot: Any,
        db: Database,
        settings: Settings,
        *,
        limiter: RateLimiter | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.bot = bot
        self.db = db
        self.settings = settings
        self.tz = ZoneInfo(settings.app.timezone)
        self.limiter = limiter or RateLimiter(sleep=sleep)
        self._sleep = sleep

    # ------------------------------------------------------------- gönderim

    async def send(
        self, chat_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None
    ) -> SendResult:
        """Tek mesaj gönderir; RetryAfter'da bir kez bekleyip tekrar dener."""
        for attempt in range(2):
            await self.limiter.wait(chat_id)
            try:
                msg = await self.bot.send_message(
                    chat_id=chat_id,
                    text=text,
                    parse_mode=ParseMode.HTML,
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                    reply_markup=reply_markup,
                )
                return SendResult(SendStatus.SENT, message_id=msg.message_id)
            except RetryAfter as exc:
                wait = min(_retry_seconds(exc), MAX_RETRY_AFTER_SECONDS)
                log.warning("Telegram hız sınırı (chat=%s): %.0f sn bekleniyor", chat_id, wait)
                if attempt == 0:
                    await self._sleep(wait)
                    continue
                return SendResult(SendStatus.RETRY_LATER, error=str(exc))
            except Forbidden as exc:
                log.info("Kullanıcı botu engellemiş (chat=%s): %s", chat_id, exc)
                return SendResult(SendStatus.BLOCKED, error=str(exc))
            except BadRequest as exc:  # NetworkError'ın alt sınıfı → önce yakalanmalı
                if "chat not found" in str(exc).lower():
                    return SendResult(SendStatus.BLOCKED, error=str(exc))
                log.warning("Mesaj reddedildi (chat=%s): %s", chat_id, exc)
                return SendResult(SendStatus.FAILED, error=str(exc))
            except NetworkError as exc:  # TimedOut dahil
                log.warning("Ağ hatası (chat=%s): %s", chat_id, exc)
                return SendResult(SendStatus.RETRY_LATER, error=str(exc))
            except TelegramError as exc:
                log.warning("Telegram hatası (chat=%s): %s", chat_id, exc)
                return SendResult(SendStatus.FAILED, error=str(exc))
        return SendResult(SendStatus.RETRY_LATER)  # pragma: no cover

    async def send_admin_alert(self, text: str) -> bool:
        """Düz metin uyarı. Metin kaçışlanır: hata mesajları URL ('&') ve '<' içerebilir;
        kaçışlanmazsa Telegram "can't parse entities" ile reddeder ve uyarı kaybolur."""
        admin = self.settings.env.admin_chat_id
        if admin is None:
            log.warning("ADMIN_CHAT_ID yok, uyarı gönderilemedi: %s", text)
            return False
        result = await self.send(admin, f"⚠️ {esc(text)}")
        return result.status is SendStatus.SENT

    # ---------------------------------------------------------- anlık mod

    async def send_pending(self, now: datetime | None = None) -> int:
        """Anlık mod kullanıcılarının bekleyen gönderimlerini yollar; gönderilen item sayısı."""
        now = now or utcnow()
        hour = now.astimezone(self.tz).hour
        groups, users = await self._load_pending()
        sent = 0
        for chat_id, pairs in groups.items():
            user = users.get(chat_id)
            pairs = await self._drop_unsendable(user, pairs, now)
            if not pairs or user is None or user.mode is not NotifyMode.INSTANT:
                continue
            if in_quiet_hours(user.quiet_start, user.quiet_end, hour):
                continue
            if len(pairs) > INSTANT_DIGEST_THRESHOLD:
                sent += await self._send_digest(chat_id, pairs, now, title="Yeni bildirimler")
            else:
                sent += await self._send_individually(chat_id, pairs, now)
        return sent

    async def _send_individually(
        self, chat_id: int, pairs: Sequence[tuple[Delivery, Item]], now: datetime
    ) -> int:
        sent = 0
        for delivery, item in pairs:
            result = await self.send(chat_id, format_item(item, now, self.tz), item_keyboard(item))
            if not await self._apply_result(chat_id, [delivery], result):
                break
            sent += result.status is SendStatus.SENT
        return sent

    # ------------------------------------------------------------- özetler

    async def send_digests(self, now: datetime | None = None) -> int:
        """Saatte bir çağrılır. Saati gelen günlük/haftalık kullanıcılara özet yollar."""
        now = now or utcnow()
        local = now.astimezone(self.tz)
        groups, users = await self._load_pending()
        sent = 0
        for chat_id, pairs in groups.items():
            user = users.get(chat_id)
            pairs = await self._drop_unsendable(user, pairs, now)
            if not pairs or user is None or local.hour != user.digest_hour:
                continue
            if user.mode is NotifyMode.DAILY:
                title = "Günlük özet"
            elif user.mode is NotifyMode.WEEKLY and local.weekday() == 0:
                title = "Haftalık özet"
            else:
                continue
            sent += await self._send_digest(chat_id, pairs, now, title=title)
        return sent

    async def _send_digest(
        self,
        chat_id: int,
        pairs: Sequence[tuple[Delivery, Item]],
        now: datetime,
        *,
        title: str,
    ) -> int:
        items = sorted((i for _, i in pairs), key=lambda i: -i.score)
        messages = format_digest_by_type(items, now, self.tz, title=title)
        deliveries = [d for d, _ in pairs]
        first_id: int | None = None
        for text in messages:
            result = await self.send(chat_id, text)
            if result.status is not SendStatus.SENT:
                if first_id is None:  # hiçbir parça gitmediyse sonuca göre işaretle
                    await self._apply_result(chat_id, deliveries, result)
                    return 0
                break
            first_id = first_id or result.message_id
        await self._apply_result(
            chat_id, deliveries, SendResult(SendStatus.SENT, message_id=first_id)
        )
        return len(deliveries)

    # ----------------------------------------------------------- hatırlatma

    async def send_deadline_reminders(self, now: datetime | None = None) -> int:
        """Günde bir çağrılır. Kaydedilen ilanlardan 3 veya 1 gün kalanlar için hatırlatır."""
        now = now or utcnow()
        async with self.db.session() as s:
            users = await repo.list_active_users(s)
            saved = {u.chat_id: await repo.items_with_feedback(s, u.chat_id, Feedback.SAVED)
                     for u in users}  # fmt: skip
        sent = 0
        for user in users:
            for item in saved[user.chat_id]:
                if item.deadline is None:
                    continue
                if days_left(item.deadline, now, self.tz) not in REMINDER_DAYS:
                    continue
                result = await self.send(
                    user.chat_id,
                    format_reminder(item, now, self.tz),
                    item_keyboard(item, Feedback.SAVED),
                )
                if result.status is SendStatus.BLOCKED:
                    await self._deactivate(user.chat_id, [])
                    break
                sent += result.status is SendStatus.SENT
        return sent

    # ------------------------------------------------------------ yardımcı

    async def _load_pending(
        self,
    ) -> tuple[dict[int, list[tuple[Delivery, Item]]], dict[int, UserPrefs]]:
        async with self.db.session() as s:
            pending = await repo.pending_deliveries(s, limit=PENDING_FETCH_LIMIT)
            groups: dict[int, list[tuple[Delivery, Item]]] = defaultdict(list)
            for delivery, item in pending:
                groups[delivery.chat_id].append((delivery, item))
            users: dict[int, UserPrefs] = {}
            for chat_id in groups:
                user = await repo.get_user(s, chat_id)
                if user is not None:
                    users[chat_id] = user
        return dict(groups), users

    async def _drop_unsendable(
        self,
        user: UserPrefs | None,
        pairs: list[tuple[Delivery, Item]],
        now: datetime,
    ) -> list[tuple[Delivery, Item]]:
        """Pasif kullanıcıların ve süresi geçmiş item'ların kayıtlarını SKIPPED yapar."""
        if user is None or not user.is_active:
            skip, keep = pairs, []
            reason = "kullanıcı pasif"
        else:
            skip = [p for p in pairs if is_expired(p[1], now)]
            keep = [p for p in pairs if not is_expired(p[1], now)]
            reason = "süresi geçti"
        if skip:
            async with self.db.session() as s:
                for delivery, _ in skip:
                    await repo.update_delivery_status(
                        s, delivery.id, DeliveryStatus.SKIPPED, error=reason
                    )
        return keep

    async def _apply_result(
        self, chat_id: int, deliveries: Sequence[Delivery], result: SendResult
    ) -> bool:
        """Sonucu kayıtlara yazar. Bu kullanıcıya göndermeye devam edilebilirse True."""
        if result.status is SendStatus.RETRY_LATER:
            return False
        if result.status is SendStatus.BLOCKED:
            await self._deactivate(chat_id, deliveries)
            return False
        status = DeliveryStatus.SENT if result.status is SendStatus.SENT else DeliveryStatus.FAILED
        async with self.db.session() as s:
            for d in deliveries:
                await repo.update_delivery_status(
                    s, d.id, status, message_id=result.message_id, error=result.error
                )
        return True

    async def _deactivate(self, chat_id: int, deliveries: Sequence[Delivery]) -> None:
        async with self.db.session() as s:
            await repo.set_user_active(s, chat_id, False)
            remaining = await repo.pending_deliveries(s, chat_id=chat_id, limit=PENDING_FETCH_LIMIT)
            ids = {d.id for d in deliveries} | {d.id for d, _ in remaining}
            for delivery_id in ids:
                await repo.update_delivery_status(
                    s, delivery_id, DeliveryStatus.SKIPPED, error="kullanıcı botu engelledi"
                )
        log.info("chat=%s pasif yapıldı (bot engellendi)", chat_id)
