"""Split speech on natural pauses without importing a synthesis backend."""
import re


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


SPEECH_SPEED = 1.2
