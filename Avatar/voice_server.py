from functools import lru_cache
from pathlib import Path
import wave
import json
import msvcrt
import os
import re
from concurrent.futures import ThreadPoolExecutor
import sys
import tempfile
import subprocess
import threading

import pythoncom
import pywintypes
import win32com.client
import win32event
import win32pipe

import speech_meter
from spoken import speech_text

SPEECH_SPEED = 1.2
MODEL = Path(__file__).resolve().parents[1] / "models/piper/en_US-lessac-medium.onnx"
SPEECH_EVENT = r"Local\ModelPlayground-StopSpeech"


@lru_cache(maxsize=1)
def piper_voice():
    if not MODEL.is_file() or not MODEL.with_suffix(".onnx.json").is_file():
        return None
    from piper_tts import PiperVoice
    return PiperVoice.load(MODEL, use_cuda=False)


def windows_speech(text, filename, interrupted):
    """Render plain text to WAV locally, including on an MCP worker thread."""
    pythoncom.CoInitialize()
    try:
        voice = win32com.client.Dispatch("SAPI.SpVoice")
        stream = win32com.client.Dispatch("SAPI.SpFileStream")
        stream.Open(filename, 3)  # SSFMCreateForWrite
        try:
            voice.AudioOutputStream = stream
            voice.Speak(text, 1 | 16)  # Asynchronous, never interpret text as XML.
            while not voice.WaitUntilDone(50):
                if interrupted():
                    voice.Speak("", 2)  # Purge pending speech.
                    return
        finally:
            stream.Close()
    finally:
        voice = stream = None  # Release COM references on this thread first.
        pythoncom.CoUninitialize()


def synthesize(text, folder, interrupted, local=False):
    """Render replies locally. Short cues bypass neural model startup."""
    if interrupted():
        return None
    if not local:
        audio = os.path.join(folder, "piper.wav")
        try:
            voice = piper_voice()
            if voice and not interrupted():
                with wave.open(audio, "wb") as wav:
                    voice.synthesize_wav(text, wav)
                with wave.open(audio, "rb") as wav:
                    if wav.getnframes():
                        return audio
        except Exception as exc:
            # Native runtime errors vary by ONNX version. Never log the reply.
            print(f"Piper unavailable ({type(exc).__name__}), using Windows speech.", file=sys.stderr)
    if interrupted():
        return None
    wav = os.path.join(folder, "speech.wav")
    windows_speech(text, wav, interrupted)
    return wav


def play(temp_file, interrupted):
    with subprocess.Popen(
        ["ffplay", "-nodisp", "-autoexit", "-loglevel", "error",
         "-af", f"atempo={SPEECH_SPEED},{speech_meter.FILTER}", temp_file],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW
    ) as player:
        meter = threading.Thread(target=speech_meter.follow, args=(player.stdout,), daemon=True)
        meter.start()
        while player.poll() is None:
            if interrupted():
                player.terminate()
                meter.join()
                return "Speech interrupted."
            try:
                player.wait(timeout=.05)
            except subprocess.TimeoutExpired:
                continue
        meter.join()
        if player.returncode:
            raise RuntimeError("ffplay failed to play speech.")
    return "Speech completed successfully."


def speech_parts(text):
    """Start with a short phrase, then prepare longer parts during playback."""
    text = text.strip()
    limit = 100
    while len(text) > limit:
        cuts = [m.start() for m in re.finditer(r"\s+", text[:limit+1])]
        if not cuts:
            space = re.search(r"\s+", text)
            if not space:
                break
            end = space.start()
        else:
            end = next((i for i in reversed(cuts) if i >= 22 and text[i-1] in ".!?,;:"), cuts[-1])
        yield text[:end]
        text = text[end:].lstrip()
        limit = 320
    if text:
        yield text


def play_reply(text, interrupted, local=False):
    """Prepare one part ahead. Alternate files so the player never reads a partial file."""
    parts = iter([text] if local else speech_parts(text))
    with tempfile.TemporaryDirectory(prefix="cline-voice-") as root:
        slots = [os.path.join(root, str(i)) for i in range(2)]
        for slot in slots:
            os.mkdir(slot)
        with ThreadPoolExecutor(max_workers=1) as renderer:
            pending = renderer.submit(synthesize, next(parts), slots[0], interrupted, local=local)
            slot = 0
            while pending is not None:
                audio = pending.result()
                if not audio or interrupted():
                    return "Speech interrupted."
                # Stick to Windows for the rest of a reply after a fallback.
                local = local or os.path.basename(audio) == "speech.wav"
                slot = 1 - slot
                following = next(parts, None)
                pending = (renderer.submit(synthesize, following, slots[slot], interrupted, local=local)
                           if following else None)
                result = play(audio, interrupted)
                if interrupted() or result == "Speech interrupted.":
                    return "Speech interrupted."
            return result


def speak(text: str) -> str:
    """Speak on explicit request outside avatar turns. The avatar reads its own replies."""
    with speech_meter.readback_flag() as flag:
        if flag[0]:
            return "The avatar will read your final written reply automatically."
    return speak_now(speech_text(text))


def speak_now(text: str, local=False, parent_pipe=None) -> str:
    if not text.strip():
        return "No text provided."

    stop = win32event.CreateEvent(None, True, False, SPEECH_EVENT)
    win32event.ResetEvent(stop)

    def interrupted():
        if win32event.WaitForSingleObject(stop, 0) == win32event.WAIT_OBJECT_0:
            return True
        if parent_pipe is not None:
            # A blocking os.read on stdin can stall NumPy's native DLL import
            # during Piper startup. Poll the Windows pipe without taking that lock.
            try:
                win32pipe.PeekNamedPipe(parent_pipe, 0)
            except pywintypes.error as exc:
                if exc.winerror in (109, 232, 233):  # Broken, closing or disconnected pipe.
                    return True
                raise
        return False

    try:
        if interrupted():
            return "Speech interrupted."
        return play_reply(text, interrupted, local)
    finally:
        speech_meter.clear()
        stop.Close()


def speak_from_app(local=False):
    # One JSON line. The app holds the write end open until it wants to cancel.
    message = json.loads(sys.stdin.buffer.readline())
    return speak_now(message, local=local, parent_pipe=msvcrt.get_osfhandle(sys.stdin.fileno()))


if __name__ == "__main__":
    if sys.argv[1:] in (["--speak"], ["--cue"]):
        speak_from_app(local=sys.argv[1] == "--cue")
    else:
        # Playback subprocesses never need the MCP server and its imports.
        from mcp.server.fastmcp import FastMCP
        mcp = FastMCP("VoiceAssistant")
        mcp.tool()(speak)
        mcp.run(transport="stdio")
