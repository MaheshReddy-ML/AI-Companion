"""Cancellation-safe admission for shared inference workers."""
from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterable


async def acquire_capacity(
    requests: Iterable[tuple[threading.BoundedSemaphore | None, str]],
    wait_seconds: float,
) -> list[threading.BoundedSemaphore]:
    held = []
    loop = asyncio.get_running_loop()
    try:
        for semaphore, message in requests:
            if semaphore is None:
                continue
            deadline = loop.time() + wait_seconds
            # No blocking acquire survives cancellation in an executor thread.
            while not semaphore.acquire(blocking=False):
                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise RuntimeError(message)
                await asyncio.sleep(min(0.02, remaining))
            held.append(semaphore)
        return held
    except BaseException:
        for semaphore in reversed(held):
            semaphore.release()
        raise
