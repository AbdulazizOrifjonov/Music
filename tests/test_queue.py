from __future__ import annotations

import asyncio

import pytest

from bot.services.queue import JobQueue


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def test_runs_up_to_size_at_once():
    queue = JobQueue(2)
    async with queue.slot() as w1, queue.slot() as w2:
        assert (w1, w2) == (False, False)
        assert queue.active == 2
    assert queue.active == 0


async def test_waiters_go_in_order_and_see_positions():
    queue = JobQueue(1)
    order: list[str] = []
    positions: dict[str, list[int]] = {"a": [], "b": [], "c": []}
    gate = asyncio.Event()

    def recorder(name):
        async def cb(pos):
            positions[name].append(pos)
        return cb

    async def job(name, hold=False):
        async with queue.slot(recorder(name)) as waited:
            order.append(f"{name}:{waited}")
            if hold:
                await gate.wait()

    first = asyncio.create_task(job("a", hold=True))
    await settle()
    others = [asyncio.create_task(job("b")), asyncio.create_task(job("c"))]
    await settle()
    assert queue.waiting == 2
    assert positions == {"a": [], "b": [1], "c": [2]}

    gate.set()
    await asyncio.gather(first, *others)
    await settle()
    assert order == ["a:False", "b:True", "c:True"]
    assert positions["c"] == [2, 1]  # navbat oldinga siljidi
    assert queue.active == 0 and queue.waiting == 0


async def test_cancelled_waiter_leaves_queue():
    queue = JobQueue(1)
    positions: list[int] = []

    async def cb(pos):
        positions.append(pos)

    async with queue.slot():
        waiting = asyncio.create_task(queue.slot().__aenter__())
        await settle()
        third = asyncio.create_task(queue.slot(cb).__aenter__())
        await settle()
        assert positions == [2]
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        await settle()
        assert queue.waiting == 1 and positions == [2, 1]
    await third  # joy uchinchisiga o'tdi
    assert queue.active == 1


async def test_slot_released_on_error():
    queue = JobQueue(1)
    with pytest.raises(RuntimeError):
        async with queue.slot():
            raise RuntimeError("xato")
    assert queue.active == 0
    async with queue.slot() as waited:
        assert waited is False


async def test_failing_position_callback_does_not_break_queue():
    queue = JobQueue(1)

    async def broken(pos):
        raise RuntimeError("telegram xatosi")

    async def job():
        async with queue.slot(broken):
            return "ok"

    async with queue.slot():
        task = asyncio.create_task(job())
        await settle()
    assert await task == "ok"
