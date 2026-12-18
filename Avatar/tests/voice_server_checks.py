"""Run with the project's .venv interpreter. No network or audible output."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch
import wave

import voice_server as voice


class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(voice.speech_meter, "READBACK_NAME",
                                       f"VoiceTest-{os.getpid()}", create=True))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.online = self.enterContext(patch.object(voice, "network_available", return_value=True))
        self.google = self.enterContext(patch.object(voice, "gTTS"))
        self.stream = self.google.return_value.stream

    def render(self, interrupted=lambda: False):
        return voice.synthesize("This is a local speech test.", self.folder, interrupted)

    def assert_voice(self, filename):
        with wave.open(filename, "rb") as wav:
            self.assertGreater(wav.getnframes(), wav.getframerate() // 2)
            self.assertTrue(any(wav.readframes(wav.getnframes())))

    def test_skip_google_offline_on_worker_thread(self):
        self.online.return_value = False
        with ThreadPoolExecutor(max_workers=1) as executor:
            self.assert_voice(executor.submit(self.render).result(timeout=15))
        self.google.assert_not_called()

    def test_timeout_and_online_recovery(self):
        self.stream.side_effect = [voice.gTTSError("timed out"), [b"first", b"second"]]
        self.assert_voice(self.render())
        self.assertEqual(Path(self.render()).read_bytes(), b"firstsecond")

    def test_partial_network_failure_restarts_full_reply_locally(self):
        def partial():
            yield b"partial"
            raise ConnectionError("disconnected")
        self.stream.side_effect = partial
        self.assert_voice(self.render())

    def test_empty_audio_uses_local_speech(self):
        self.stream.return_value = []
        self.assert_voice(self.render())

    def test_interrupted_download_does_not_start_local_voice(self):
        self.stream.side_effect = TimeoutError()
        with patch.object(voice, "windows_speech") as local:
            self.assertIsNone(self.render(interrupted=lambda: True))
            local.assert_not_called()

    def test_only_avatar_plays_the_completed_reply(self):
        with patch.object(voice, "speak_now") as output:
            with voice.speech_meter.readback_flag() as flag:
                flag[0] = 1
                voice.speak("Created the folder. I will work there.")
                output.assert_not_called()
            voice.speak("Standalone speech.")
            output.assert_called_once_with("Standalone speech.")

    def test_temporary_audio_is_removed_after_playback(self):
        self.online.return_value = False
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

    def test_cues_never_use_google(self):
        with patch.object(voice, "play") as play:
            voice.play_reply("Agent one needs approval.", lambda: False, local=True)
            play.assert_called_once()
            self.assertTrue(play.call_args.args[0].endswith(".wav"))
        self.google.assert_not_called()

    def test_cancellation_blocks_later_parts(self):
        played = []
        def play(text, interrupted):
            played.append(text)
            return "Speech interrupted."
        with patch.object(voice, "synthesize", return_value="sample.mp3"), patch.object(voice, "play", play):
            voice.play_reply("An answer. " * 100, lambda: bool(played))
        self.assertEqual(len(played), 1)
