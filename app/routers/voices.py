from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse, Response
from pydantic import BaseModel
from app.voice_manager import get_manager
from app.rate_limit import rate_limit
from app.security import require_entitlement
from app.access import has_entitlement, usage_limits_for_user
from app.config import settings
from app.tts_queue import generate_audio, reserve_tts_capacity, stream_pcm

router = APIRouter()
manager = get_manager()


class SpeakRequest(BaseModel):
    text: str
    companion_id: str | None = None
    character_id: str | None = None
    voice_id: str | None = None
    stream: bool = False
    brain: dict | None = None
    speech: dict | None = None


@router.get("/list")
def list_voices(_: dict = Depends(require_entitlement("voice"))):
    if not settings.enable_tts:
        raise HTTPException(status_code=503, detail="Speech is disabled for this deployment.")
    return JSONResponse(content={"voices": manager.list_voices()})


@router.get("/status")
def voice_status(current_user: dict = Depends(require_entitlement("voice"))):
    """Expose the local runtime contract without loading a multi-GB model."""
    return {
        "enabled": settings.enable_tts,
        "engine": settings.tts_engine,
        "sampleRate": settings.tts_sample_rate,
        "streaming": True,
        "streamMediaType": f"audio/L16;rate={settings.tts_sample_rate};channels=1",
        "queueMaxPending": settings.tts_queue_max_pending,
        "workers": settings.tts_worker_count,
        "accountConcurrentRequests": usage_limits_for_user(current_user)["ttsConcurrentRequests"],
    }


@router.post("/speak", dependencies=[Depends(rate_limit(20, 300, "voice-speak"))])
async def speak(req: SpeakRequest, request: Request, current_user: dict = Depends(require_entitlement("voice"))):
    if not settings.enable_tts:
        raise HTTPException(status_code=503, detail="Speech is disabled for this deployment.")
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="text is required")
    access_limits = usage_limits_for_user(current_user)
    if len(text) > access_limits["ttsCharacters"]:
        raise HTTPException(status_code=403, detail=f"Your current plan supports speech up to {access_limits['ttsCharacters']:,} characters per request.")

    companion_id = req.character_id or req.companion_id
    assignment = manager.get_voice_assignment(companion_id=companion_id, voice_id=req.voice_id)
    if not manager.has_speakable_text(
        text, voice_id=assignment["voice_id"], companion_id=companion_id,
        speech=req.speech, brain=req.brain,
    ):
        return Response(status_code=204, headers={"Cache-Control": "private, no-store", "X-TTS-Skipped": "no-speakable-text"})
    headers = {
        "Cache-Control": "private, no-store",
        "X-Voice-Companion": companion_id or "",
        "X-TTS-Voice-Id": assignment["voice_id"],
        "X-Qwen-Speaker": assignment["qwen_speaker"],
        "X-TTS-Engine": settings.tts_engine,
    }

    if req.stream:
        try:
            reserved_slots = await reserve_tts_capacity(
                requester_id=str(current_user["_id"]),
                requester_limit=access_limits["ttsConcurrentRequests"],
                priority=has_entitlement(current_user, "priority_generation"),
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        audio_stream = stream_pcm(
            text=text, voice_id=assignment["voice_id"], companion_id=companion_id,
            speech=req.speech, brain=req.brain,
            requester_id=str(current_user["_id"]),
            requester_limit=access_limits["ttsConcurrentRequests"],
            priority=has_entitlement(current_user, "priority_generation"),
            reserved_slots=reserved_slots,
        )
        try:
            first_chunk = await anext(audio_stream)
        except (RuntimeError, StopAsyncIteration) as exc:
            await audio_stream.aclose()
            raise HTTPException(
                status_code=503, detail="Voice generation could not start. Please retry shortly.",
                headers={"Retry-After": "2"},
            ) from exc
        except BaseException:
            await audio_stream.aclose()
            raise

        async def stream_response():
            try:
                yield first_chunk
                async for chunk in audio_stream:
                    if await request.is_disconnected():
                        break
                    yield chunk
            finally:
                await audio_stream.aclose()
        headers["X-TTS-Protocol"] = "pcm-s16le"
        return StreamingResponse(
            stream_response(),
            media_type=f"audio/L16;rate={settings.tts_sample_rate};channels=1",
            headers=headers,
        )

    try:
        path = await generate_audio(
            text=text,
            voice_id=assignment["voice_id"],
            companion_id=companion_id,
            speech=req.speech,
            brain=req.brain,
            requester_id=str(current_user["_id"]),
            requester_limit=access_limits["ttsConcurrentRequests"],
            priority=has_entitlement(current_user, "priority_generation"),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return FileResponse(path, media_type="audio/wav", filename=path.name, headers=headers)
