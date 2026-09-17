import asyncio
import threading

import pytest

from app.services.capacity import acquire_capacity
from app.services.inference_queue import InferenceQueue
from app import tts_queue


def test_cancelled_admission_releases_partial_slots_and_leaves_no_background_waiter():
    user = threading.BoundedSemaphore(1)
    shared = threading.BoundedSemaphore(1)
    shared.acquire()
    async def scenario():
        waiting = asyncio.create_task(acquire_capacity([(user, 'user full'), (shared, 'shared full')], 1))
        await asyncio.sleep(0)
        assert not user.acquire(blocking=False)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert user.acquire(blocking=False)
        user.release()
        shared.release()
        await asyncio.sleep(0.03)
        assert shared.acquire(blocking=False)
        shared.release()
    asyncio.run(scenario())


def test_two_accounts_can_use_same_character_through_shared_chat_worker():
    queue = InferenceQueue(workers=1, max_pending=4)
    started = threading.Event()
    release = threading.Event()
    def generate(value):
        if value == 'account-a':
            started.set()
            release.wait(2)
        return {'character': 'Yuna', 'owner': value}
    async def scenario():
        first = asyncio.create_task(queue.submit(lambda: generate('account-a'), requester_id='account-a'))
        await asyncio.to_thread(started.wait, 1)
        second = asyncio.create_task(queue.submit(lambda: generate('account-b'), requester_id='account-b'))
        await asyncio.sleep(0.03)
        assert not second.done()
        release.set()
        assert await first == {'character':'Yuna', 'owner':'account-a'}
        assert await second == {'character':'Yuna', 'owner':'account-b'}
    asyncio.run(scenario())


def test_cancelled_wav_request_keeps_capacity_until_worker_really_finishes(monkeypatch):
    started = threading.Event()
    release = threading.Event()
    class Manager:
        def generate_audio(self, **kwargs):
            started.set(); release.wait(2)
            return 'done'
    monkeypatch.setattr(tts_queue, 'get_manager', lambda: Manager())
    monkeypatch.setattr(tts_queue.settings, 'tts_queue_wait_seconds', 0.03)
    async def scenario():
        first = asyncio.create_task(tts_queue.generate_audio(text='hello', requester_id='cancel-wav-test', requester_limit=1))
        await asyncio.to_thread(started.wait, 1)
        first.cancel()
        with pytest.raises(asyncio.CancelledError): await first
        with pytest.raises(RuntimeError, match='this account'):
            await tts_queue.reserve_tts_capacity(requester_id='cancel-wav-test', requester_limit=1, priority=False)
        release.set()
        await asyncio.sleep(0.05)
        slots = await tts_queue.reserve_tts_capacity(requester_id='cancel-wav-test', requester_limit=1, priority=False)
        tts_queue._release_slots(slots)
    asyncio.run(scenario())


def test_two_users_get_separate_pcm_streams_for_yuna(monkeypatch):
    class Manager:
        def iter_pcm(self, **kwargs):
            assert kwargs['companion_id'] == 'Yuna'
            yield kwargs['text'].encode()
            yield b' ending'
    monkeypatch.setattr(tts_queue, 'get_manager', lambda: Manager())
    async def scenario():
        async def read(user):
            return b''.join([part async for part in tts_queue.stream_pcm(
                text=user, companion_id='Yuna', requester_id=user, requester_limit=1)])
        assert await asyncio.gather(read('voice-a'), read('voice-b')) == [b'voice-a ending', b'voice-b ending']
    asyncio.run(scenario())
