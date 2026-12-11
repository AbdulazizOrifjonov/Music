from __future__ import annotations

import asyncio

from bot.services.limits import UserLimits
from tests.conftest import until


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_jobs_of_one_person_start_right_away_without_waiting():
    """Navbat yo'q (egasining talabi): 1-ish osilib qolsa ham 2- va 3-ish darhol boshlanadi."""
    limits = UserLimits()
    order: list[int] = []
    gates = [asyncio.Event() for _ in range(3)]

    async def job(n: int) -> None:
        turn = limits.join(1)
        async with turn:
            order.append(n)
            await gates[n].wait()

    tasks = [asyncio.ensure_future(job(n)) for n in range(3)]
    await until(lambda: len(order) == 3)
    assert limits.jobs(1) == 3  # uchalasi birga ishlayapti
    gates[2].set()  # 3-ish birinchi tugashi mumkin: 1-ni kutmaydi
    await until(lambda: limits.jobs(1) == 2)
    gates[0].set()
    gates[1].set()
    await asyncio.gather(*tasks)
    assert not limits.is_busy(1)


async def test_too_many_jobs_of_one_person_are_refused():
    limits = UserLimits(max_queued=2)
    first, second = limits.join(1), limits.join(1)
    assert first is not None and second is not None
    assert limits.join(1) is None  # ishlari juda ko'p
    assert limits.join(2) is not None  # boshqa odamga ta'sir qilmaydi
    first.leave()
    first.leave()  # ikkinchi marta — hech narsa
    assert limits.join(1) is not None and limits.jobs(1) == 2


async def test_one_time_jobs_are_not_started_twice():
    limits = UserLimits()
    key = ("track", 42, "a", "AAAAAAAAAA1")
    assert limits.start_once(key)
    assert not limits.start_once(key)  # 7 marta bosilsa ham — bitta ish
    limits.finish_once(key)
    assert limits.start_once(key)

