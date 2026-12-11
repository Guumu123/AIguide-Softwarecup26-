"""Edge TTS 语音合成及 Windows 本地降级。

在线时使用 Edge TTS 中文音色；网络或服务异常时调用 Windows System.Speech
生成 WAV，避免语音播报直接失败。
"""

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
    """Edge TTS 引擎，带 Windows 系统语音回退。"""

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
        """调用 PowerShell 使用 Windows 本地中文语音生成 WAV。"""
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
        """生成语音文件：优先 Edge TTS，失败后回退 Windows 本地语音。"""
        file_name = self.generate_cache_file_name(file_name_no_ext, self.file_extension)

        try:
            # 在线合成成功且文件非空时直接返回。
            communicate = edge_tts.Communicate(text, self.voice)
            communicate.save_sync(file_name)
            generated = Path(file_name)
            if not generated.exists() or generated.stat().st_size < 1000:
                if generated.exists():
                    generated.unlink(missing_ok=True)
                raise RuntimeError("edge-tts returned an empty audio file")
        except Exception as e:
            # 在线 TTS 失败不应中断整轮问答，改由本机语音兜底。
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
