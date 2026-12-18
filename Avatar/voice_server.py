import ctypes
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
import sys
import tempfile
import subprocess
import threading

import pythoncom
import win32com.client
import win32event
from gtts import gTTS, gTTSError
from requests.exceptions import RequestException

import speech_meter
from spoken import speech_text

SPEECH_SPEED = 1.5
LANGUAGE = "en"
SPEECH_EVENT = r"Local\ModelPlayground-StopSpeech"
cancelled = threading.Event()


def network_available():
    """Skip Google immediately when Windows reports no network connection."""
    flags = ctypes.c_ulong()
    return bool(ctypes.windll.wininet.InternetGetConnectedState(ctypes.byref(flags), 0))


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
    """Finish one complete rendition before playback, even if gTTS fails midway."""
    if interrupted():
        return None
    if not local and network_available():
        mp3 = os.path.join(folder, "speech.mp3")
        try:
            tts = gTTS(text=text, lang=LANGUAGE, slow=False, lang_check=False, timeout=(1.5, 3))
            with open(mp3, "wb") as audio:
                for chunk in tts.stream():
                    if interrupted():
                        return None
                    audio.write(chunk)
            if os.path.getsize(mp3):
                return mp3
        except (gTTSError, RequestException, ConnectionError, TimeoutError):
            # The machine may be on a LAN while Google is unreachable.
            pass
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
                # After a network failure use Windows for the rest of this reply.
                local = local or audio.endswith(".wav")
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


def speak_now(text: str, local=False) -> str:
    if not text.strip():
        return "No text provided."

    stop = win32event.CreateEvent(None, True, False, SPEECH_EVENT)
    win32event.ResetEvent(stop)

    def interrupted():
        return cancelled.is_set() or win32event.WaitForSingleObject(stop, 0) == win32event.WAIT_OBJECT_0

    try:
        if interrupted():
            return "Speech interrupted."
        return play_reply(text, interrupted, local)
    finally:
        speech_meter.clear()
        stop.Close()


if __name__ == "__main__":
    if sys.argv[1:] in (["--speak"], ["--cue"]):
        # One JSON line from the avatar. Closing the pipe cancels even during startup.
        message = json.loads(sys.stdin.buffer.readline())

        def watch_parent():
            os.read(sys.stdin.fileno(), 1)
            cancelled.set()

        threading.Thread(target=watch_parent, daemon=True).start()
        speak_now(message, local=sys.argv[1] == "--cue")
    else:
        # Playback subprocesses never need the MCP server and its imports.
        from mcp.server.fastmcp import FastMCP
        mcp = FastMCP("VoiceAssistant")
        mcp.tool()(speak)
        mcp.run(transport="stdio")
