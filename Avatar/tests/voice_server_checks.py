"""Run with the project's .venv interpreter. No network or audible output."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

import voice_server as voice


class VoiceTests(unittest.TestCase):
    def test_persistent_renderer_reuses_voice_and_returns_pcm_without_playback(self):
        import base64
        import io
        import piper_worker
        class FakeVoice:
            def synthesize_wav(self,text,wav):
                wav.setparams((1,2,22050,0,"NONE",""))
                wav.writeframes(b"\x01\x00"*100)
        incoming = io.StringIO('{"id":1,"text":"First"}\n{"id":2,"text":"Second"}\n')
        outgoing = io.StringIO()
        with patch.object(piper_worker,"piper_voice",return_value=FakeVoice()) as load:
            piper_worker.serve(incoming,outgoing)
        load.assert_called_once()
        ready,first,second = map(json.loads,outgoing.getvalue().splitlines())
        self.assertTrue(ready["ready"])
        self.assertEqual([first["id"],second["id"]],[1,2])
        self.assertEqual(len(base64.b64decode(second["pcm"])),200)
        self.assertEqual(first["rate"],22050)
        self.assertNotIn("First",outgoing.getvalue())

    def test_player_uses_requested_speed_without_playing_audio(self):
        with patch.object(voice.subprocess,"Popen") as start, patch.object(voice.speech_meter,"follow"):
            player = start.return_value.__enter__.return_value
            player.returncode = 0
            voice.play("silent.wav",lambda:False)
        args = start.call_args.args[0]
        self.assertEqual(args[args.index("-af")+1].split(",")[0],"atempo=1.2")

    def setUp(self):
        self.enterContext(patch.object(voice.speech_meter, "READBACK_NAME",
                                       f"VoiceTest-{os.getpid()}", create=True))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def render(self, interrupted=lambda: False):
        return voice.synthesize("This is a local speech test.", self.folder, interrupted)

    def assert_voice(self, filename):
        with wave.open(filename, "rb") as wav:
            self.assertGreater(wav.getnframes(), wav.getframerate() // 2)
            self.assertTrue(any(wav.readframes(wav.getnframes())))

    def test_missing_model_on_worker_thread(self):
        with patch.object(voice, "piper_voice", return_value=None), ThreadPoolExecutor(max_workers=1) as executor:
            self.assert_voice(executor.submit(self.render).result(timeout=15))

    @unittest.skipUnless(voice.MODEL.is_file(), "No local model installed")
    def test_piper_renders_real_audio(self):
        with patch.object(voice, "windows_speech") as fallback:
            self.assert_voice(self.render())
            fallback.assert_not_called()

    def test_native_failure_uses_windows(self):
        with patch.object(voice, "piper_voice", side_effect=RuntimeError("unavailable")):
            self.assert_voice(self.render())

    def test_interruption_prevents_fallback(self):
        with patch.object(voice, "windows_speech") as local:
            self.assertIsNone(self.render(interrupted=lambda: True))
            local.assert_not_called()

    def test_cold_start_with_open_app_pipe_and_stop_during_reply(self):
        # Use a fresh interpreter so previous tests cannot warm up native imports.
        # Simulate the player using an independent parent pipe.
        child = """
import os, time, wave
import voice_server as voice
voice.speech_meter.clear = lambda: None
def silent_player(path, interrupted):
    with wave.open(path, 'rb') as wav:
        assert any(wav.readframes(wav.getnframes()))
    print(os.path.basename(path), flush=True)
    for _ in range(500):
        if interrupted():
            return "Speech interrupted."
        time.sleep(.02)
    raise RuntimeError("The player missed the stop request")
voice.play = silent_player
print(voice.speak_from_app(), flush=True)
"""
        with subprocess.Popen([sys.executable, "-B", "-c", child], cwd=Path(voice.__file__).parent,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=dict(os.environ, TEMP=self.folder, TMP=self.folder)) as proc:
            try:
                text = "This is a simulated long answer with multiple sentences. " * 55
                proc.stdin.write(json.dumps(text).encode() + b"\n")
                proc.stdin.flush()
                with ThreadPoolExecutor(max_workers=1) as reader:
                    first = reader.submit(proc.stdout.readline)
                    try:
                        sound = first.result(timeout=15).strip()
                    finally:
                        # Studio closes the input pipe when the user presses Stop audio.
                        proc.stdin.close()
                proc.wait(timeout=10)
                self.assertEqual(proc.returncode, 0, proc.stderr.read())
                self.assertEqual(sound, b"piper.wav" if voice.MODEL.is_file() else b"speech.wav")
                self.assertEqual(proc.stdout.read().strip(), b"Speech interrupted.")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        self.assertFalse(list(Path(self.folder).glob("cline-voice-*")))

    def test_new_speech_cannot_clear_an_earlier_stop(self):
        def simulate(text, interrupted, local):
            if text == "first":
                voice.speech_meter.stop_standalone()
                self.assertTrue(interrupted())
                voice.speak_now("next")
                self.assertTrue(interrupted())
            else:
                self.assertFalse(interrupted())
        with patch.object(voice.speech_meter,"_stop",bytearray(16)), \
                patch.object(voice.speech_meter,"clear"),patch.object(voice,"play_reply",simulate):
            voice.speak_now("first")

    def test_only_avatar_plays_the_completed_reply(self):
        with patch.object(voice, "speak_now") as output:
            with voice.speech_meter.readback_flag() as flag:
                flag[0] = 1
                voice.speak("Created the folder. I will work there.")
                output.assert_not_called()
            voice.speak("Standalone speech.")
            output.assert_called_once_with("Standalone speech.")

    def test_temporary_audio_is_removed_after_playback(self):
        with patch.object(voice, "play") as play:
            voice.speak("Test cleanup.")
            filename = play.call_args.args[0]
            self.assertFalse(Path(filename).parent.exists())

    def test_first_audio_starts_before_rest_is_ready(self):
        from threading import Event
        playing = Event()
        heard = []
        message = "Here is the first sentence. " + "This is a longer sentence. " * 18
        def render(text, folder, interrupted, **options):
            if not text.startswith("Here"):
                self.assertTrue(playing.wait(2), "Held the first audio for a later part")
            return text
        def play(text, interrupted):
            heard.append(text)
            playing.set()
            return "Speech completed successfully."
        with patch.object(voice, "synthesize", render), patch.object(voice, "play", play):
            voice.play_reply(message, lambda: False)
        self.assertGreater(len(heard), 1)
        self.assertLessEqual(len(heard[0]), 100)
        self.assertEqual(" ".join(heard), message.strip())

    def test_cues_use_fast_windows_voice(self):
        with patch.object(voice, "play") as play, patch.object(voice, "piper_voice") as neural:
            voice.play_reply("Agent one needs approval.", lambda: False, local=True)
            play.assert_called_once()
            self.assertTrue(play.call_args.args[0].endswith(".wav"))
        neural.assert_not_called()

    def test_cancellation_blocks_later_parts(self):
        played = []
        def play(text, interrupted):
            played.append(text)
            return "Speech interrupted."
        with patch.object(voice, "synthesize", return_value="sample.mp3"), patch.object(voice, "play", play):
            voice.play_reply("An answer. " * 100, lambda: bool(played))
        self.assertEqual(len(played), 1)
