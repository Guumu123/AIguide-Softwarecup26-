import sys
import os
import base64
import subprocess
import threading
from pathlib import Path

import edge_tts
from loguru import logger
from .tts_interface import TTSInterface

current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)


# Check out doc at https://github.com/rany2/edge-tts
# Use `edge-tts --list-voices` to list all available voices


WINDOWS_POWERSHELL = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
TTS_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "tts_windows.ps1"


class TTSEngine(TTSInterface):
    def __init__(self, voice="en-US-AvaMultilingualNeural"):
        self.voice = voice

        self.temp_audio_file = "temp"
        self.file_extension = "mp3"
        self.new_audio_dir = "cache"
        self._fallback_lock = threading.Lock()

        if not os.path.exists(self.new_audio_dir):
            os.makedirs(self.new_audio_dir)

    def _generate_with_windows_voice(
        self, text: str, file_name_no_ext: str | None
    ) -> str | None:
        file_name = self.generate_cache_file_name(file_name_no_ext, "wav")
        with self._fallback_lock:
            payload = base64.b64encode(text.encode("utf-16-le")).decode("ascii")
            translation = subprocess.run(
                [
                    str(WINDOWS_POWERSHELL),
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(TTS_SCRIPT),
                    "-Payload",
                    payload,
                    "-Output",
                    str(Path(file_name).resolve()),
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )
            if translation.returncode != 0:
                raise RuntimeError(translation.stderr.strip()[-500:])
            if not Path(file_name).exists() or Path(file_name).stat().st_size < 1000:
                raise RuntimeError("Windows speech synthesis returned an empty file")
        return file_name

    def generate_audio(self, text, file_name_no_ext=None):
        """
        Generate speech audio file using TTS.
        text: str
            the text to speak
        file_name_no_ext: str
            name of the file without extension


        Returns:
        str: the path to the generated audio file

        """
        file_name = self.generate_cache_file_name(file_name_no_ext, self.file_extension)

        try:
            communicate = edge_tts.Communicate(text, self.voice)
            communicate.save_sync(file_name)
            generated = Path(file_name)
            if not generated.exists() or generated.stat().st_size < 1000:
                if generated.exists():
                    generated.unlink(missing_ok=True)
                raise RuntimeError("edge-tts returned an empty audio file")
        except Exception as e:
            logger.critical(f"\nError: edge-tts unable to generate audio: {e}")
            logger.warning("Falling back to the local Windows voice.")
            try:
                return self._generate_with_windows_voice(text, file_name_no_ext)
            except Exception as fallback_error:
                logger.critical(f"Local TTS fallback failed: {fallback_error}")
                return None

        logger.debug(f"edge-tts generated audio: {file_name}")
        return file_name


# en-US-AvaMultilingualNeural
# en-US-EmmaMultilingualNeural
# en-US-JennyNeural
