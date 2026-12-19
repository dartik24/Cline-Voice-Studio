"""Share playback state between the voice process and the avatar."""
import mmap
import os
import struct
import time

# perf_counter uses the same Windows clock in both Python environments.
# ffplay decodes several frames ahead. Timestamp each level for the UI's clock.
FILTER = (
    "asetnsamples=n=960:p=0,astats=metadata=1:reset=1:measure_perchannel=none:"
    "measure_overall=RMS_level,ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:"
    r"file='pipe\:1':direct=1"
)
_SAMPLE = struct.Struct("dd")
_COUNT = 48
_levels = mmap.mmap(-1, _COUNT * _SAMPLE.size, tagname=r"Local\ClineVoiceStudio-VoiceLevels")
READBACK_NAME = r"Local\ClineVoiceStudio-AvatarReadback"
_stop = mmap.mmap(-1,16,tagname=r"Local\ClineVoiceStudio-McpStop")


def stop_standalone():
    """Interrupt existing standalone MCP calls without affecting app playback."""
    _stop[:] = os.urandom(16)


def standalone_token():
    return _stop[:]


def readback_flag():
    """The avatar holds this mapping for one turn. Windows clears it on last close."""
    return mmap.mmap(-1, 1, tagname=READBACK_NAME)


def follow(stream):
    """Read ffplay metadata on a worker thread. Never store audio or text."""
    meter = Meter()
    for line in stream:
        meter.feed(line)


class Meter:
    def __init__(self):
        self.start = None
        self.frame = self.timestamp = 0

    def feed(self, line):
        try:
            if b"pts_time:" in line:
                pts = float(line.split(b"pts_time:")[1].split()[0])
                if self.start is None:
                    self.start = time.perf_counter() - pts + .06
                self.timestamp = self.start + pts
            elif line.startswith(b"lavfi.astats.Overall.RMS_level="):
                db = float(line.partition(b"=")[2])
                level = max(0., min(1., (db + 43) / 30))
                _SAMPLE.pack_into(_levels, self.frame * _SAMPLE.size, self.timestamp, level)
                self.frame = (self.frame + 1) % _COUNT
                return level > 0
        except (ValueError, IndexError):
            pass
        return False


def level():
    """Return the most recent audible frame, or None outside playback."""
    now = time.perf_counter()
    latest = now - .12
    volume = None
    for timestamp, amplitude in _SAMPLE.iter_unpack(_levels[:]):
        if latest < timestamp <= now:
            latest, volume = timestamp, amplitude
    return volume


def clear():
    _levels[:] = bytes(len(_levels))
