"""Antispam: bir odamning bir vaqtdagi ishlari soni cheklangan, qidiruv daqiqasiga 20 tagacha.

Navbat yo'q (egasining talabi, 2026-12-10): ish ketayotganda yuborilgan link, fayl yoki bosilgan tugma darhol,
alohida boshlanadi. Bittasi sekin yoki osilib qolsa, qolganlari uni kutmaydi. Bir odamning bir vaqtdagi ishlari
ko'pi bilan MAX_QUEUED ta (bot ko'pchilikka adolatli qolsin).
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import UTC, date, datetime
from types import TracebackType

MAX_QUEUED = 20  # bitta odamning bir vaqtda ishlayotgan ishlari ko'pi bilan shuncha


class Turn:
    """Bitta ish chiptasi. `async with turn:` — darhol kiradi (hech kimni kutmaydi), chiqqanda hisobdan o'chadi."""

    def __init__(self, limits: UserLimits, user_id: int) -> None:
        self._limits, self._user_id = limits, user_id
        self._left = False

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                        tb: TracebackType | None) -> None:
        self.leave()

    def leave(self) -> None:
        """Ish tugadi yoki umuman boshlanmadi. Ikkinchi marta chaqirilsa — hech narsa."""
        if not self._left:
            self._left = True
            self._limits._leave(self._user_id)


class UserLimits:
    def __init__(self, searches_per_minute: int = 20, max_queued: int = MAX_QUEUED,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.searches_per_minute = searches_per_minute
        self.max_queued = max_queued
        self._clock = clock
        self._jobs: dict[int, int] = {}  # odam -> ayni paytda ishlayotgan ishlari soni
        self._searches: dict[int, deque[float]] = defaultdict(deque)
        self._once: set[tuple[object, ...]] = set()  # ayni paytda ishlayotgan bir martalik ishlar

    def allow_search(self, user_id: int) -> bool:
        """Matndan qidirish: yengil ish, lekin cheksiz ham emas. Qabul qilinsa, hisobga yoziladi."""
        now = self._clock()
        hits = self._searches[user_id]
        while hits and now - hits[0] >= 60:
            hits.popleft()
        if len(hits) >= self.searches_per_minute:
            return False
        hits.append(now)
        return True

    def jobs(self, user_id: int) -> int:
        """Shu odamning ayni paytda ishlayotgan ishlari soni."""
        return self._jobs.get(user_id, 0)

    def is_busy(self, user_id: int) -> bool:
        return self.jobs(user_id) > 0

    def start_once(self, key: tuple[object, ...]) -> bool:
        """Shu ish (masalan, bitta qo'shiqni yuborish) hali ishlamayotgan bo'lsa — True va belgilaydi.

        Tugma qayta-qayta bosilsa, yangi ish qo'shilmaydi (avval 7 ta bosish 7 ta bir xil qo'shiq yuborgan).
        """
        if key in self._once:
            return False
        self._once.add(key)
        return True

    def finish_once(self, key: tuple[object, ...]) -> None:
        self._once.discard(key)

    def join(self, user_id: int) -> Turn | None:
        """Ishni hisobga yozadi. Odamning ishlari juda ko'p bo'lsa — None."""
        count = self._jobs.get(user_id, 0)
        if count >= self.max_queued:
            return None
        self._jobs[user_id] = count + 1
        return Turn(self, user_id)

    def _leave(self, user_id: int) -> None:
        count = self._jobs.get(user_id, 0) - 1
        if count > 0:
            self._jobs[user_id] = count
        else:
            self._jobs.pop(user_id, None)


class DailyLimit:
    """Bir kunda ko'pi bilan N ta (masalan, Gemini so'rovlari: bepul tarif limiti tez tugamasin)."""

    def __init__(self, per_day: int, today: Callable[[], date] = lambda: datetime.now(UTC).date()) -> None:
        self.per_day = per_day
        self._today = today
        self._day: date | None = None
        self._counts: dict[int, int] = defaultdict(int)

    def allow(self, user_id: int) -> bool:
        """Ruxsat bo'lsa, hisobga yozadi va True qaytaradi."""
        day = self._today()
        if day != self._day:
            self._day, self._counts = day, defaultdict(int)
        if self._counts[user_id] >= self.per_day:
            return False
        self._counts[user_id] += 1
        return True
