# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

"""Offline English text to speech with Piper, for the /IOTCONNECT `say` command.

Used by the media service when no Doubao voice is configured. The voice model isn't in the repository;
installer/build.py downloads it into models/tts/ of the install ZIP's App.
Synthesis runs on at most TTS_THREADS cores at a lower priority, so the 50 Hz motion policy keeps its core.
"""
import io
import os
import threading
import wave

from app_paths import ROOT

MODEL = ROOT / 'models/tts/en_US-ljspeech-medium.onnx'
CONFIG = MODEL.with_name(MODEL.name + '.json')
TTS_THREADS = 2
NICE = 10

_voice = None
_lock = threading.Lock()


def available(model=MODEL):
    if not (model.is_file() and model.with_name(model.name + '.json').is_file()):
        return False
    try:
        import piper_tts  # noqa: F401
    except ImportError:
        return False
    return True


def _load(model):
    import onnxruntime
    from piper_tts.voice import PiperVoice
    voice = PiperVoice.load(model, use_cuda=False)
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = TTS_THREADS
    voice.session = onnxruntime.InferenceSession(str(model), sess_options=options,
                                                 providers=['CPUExecutionProvider'])
    return voice


def synthesize(text, model=MODEL):
    """Returns 16-bit mono WAV bytes. Call from a worker thread; the first call loads the voice (a few seconds)."""
    global _voice
    try:
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), NICE)
    except (AttributeError, OSError):
        pass
    with _lock:
        if _voice is None:
            _voice = _load(model)
        buffer = io.BytesIO()
        with wave.open(buffer, 'wb') as wav:
            _voice.synthesize_wav(text, wav)
    return buffer.getvalue()
