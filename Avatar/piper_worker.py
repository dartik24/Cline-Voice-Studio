"""Private Studio pipe. Load one local Piper voice and return one PCM segment per request."""
import base64
import io
import json
import sys
import time
import wave

from voice_server import piper_voice


def serve(source, sink):
    def send(**values):
        print(json.dumps(values, separators=(",", ":")), file=sink, flush=True)

    voice = piper_voice()
    if not voice:
        send(ready=False)
        return
    # Piper initializes its inference runtime lazily. Discard one silent warm-up
    # render before accepting requests, without starting an audio player.
    with wave.open(io.BytesIO(), "wb") as audio:
        voice.synthesize_wav("Ready.", audio)
    send(ready=True)
    for line in source:
        request = json.loads(line)
        started = time.perf_counter()
        try:
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as audio:
                voice.synthesize_wav(request["text"], audio)
            buffer.seek(0)
            with wave.open(buffer, "rb") as audio:
                pcm = audio.readframes(audio.getnframes())
                if not pcm or audio.getnchannels()!=1 or audio.getsampwidth()!=2:
                    raise ValueError("Expected mono 16-bit audio")
                rate = audio.getframerate()
            elapsed = round((time.perf_counter()-started)*1000)
            send(id=request["id"], rate=rate, ms=elapsed, pcm=base64.b64encode(pcm).decode("ascii"))
        except Exception:
            send(id=request["id"], error=True)


if __name__ == "__main__":
    serve(sys.stdin, sys.stdout)
