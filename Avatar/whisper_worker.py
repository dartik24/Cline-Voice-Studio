"""Run the cached local Whisper model outside Studio's Qt process."""
import json
import sys

import conversation


def reply(**fields):
    print("WHISPER " + json.dumps(fields), flush=True)


def main():
    try:
        conversation.load_whisper()
    except Exception:
        reply(error="Whisper could not load small.en. Run Setup.cmd to check the installation.")
        return
    reply(ready=True)
    stream = sys.stdin.buffer
    while header := stream.read(4):
        size = int.from_bytes(header,"little")
        # capture() produces at most 90 seconds of mono 16 kHz signed PCM.
        if len(header)!=4 or not 0<size<=90*16000*2 or size%2:
            return
        audio = stream.read(size)
        if len(audio)!=size:
            return
        try:
            reply(text=conversation.decode_pcm(audio))
        except Exception:
            reply(error="Whisper could not transcribe the recording.")
            return
        finally:
            del audio


if __name__=="__main__":
    main()
