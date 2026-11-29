"""
Regional Languages Text-to-Speech Service
Uses gTTS to generate natural MP3 speech in 6 Indian languages.
"""
import asyncio
import hashlib
import io
import logging
from collections import OrderedDict

from gtts import gTTS

log = logging.getLogger(__name__)

# Map app language codes to gTTS language codes
LANG_MAP = {
    "en": "en",
    "hi": "hi",
    "bn": "bn",
    "ta": "ta",
    "te": "te",
    "mr": "mr",
}

# Small in-memory cache: the same question/prompt is read out many times.
_CACHE: "OrderedDict[str, bytes]" = OrderedDict()
_CACHE_MAX = 200


def _synth(text: str, lang: str) -> bytes:
    buf = io.BytesIO()
    gTTS(text=text, lang=lang, slow=False).write_to_fp(buf)
    return buf.getvalue()


def _synth_with_fallback(text: str, lang: str) -> bytes:
    try:
        return _synth(text, lang)
    except Exception as e:
        log.error("TTS generation failed for lang %s: %s", lang, e)
        # Fallback to English TTS if regional fails
        return _synth(text, "en")


async def generate_speech(text: str, language: str = "en") -> bytes:
    """Generates MP3 audio bytes for the given text (runs in a thread so the server stays responsive)."""
    lang = LANG_MAP.get(language, "en")
    key = hashlib.sha256(f"{lang}|{text}".encode("utf-8")).hexdigest()
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]
    data = await asyncio.to_thread(_synth_with_fallback, text, lang)
    _CACHE[key] = data
    if len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)
    return data
