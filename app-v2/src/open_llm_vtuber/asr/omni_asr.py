from __future__ import annotations

import asyncio
import io
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import httpx
import numpy as np
from loguru import logger

from .asr_interface import ASRInterface


class VoiceRecognition(ASRInterface):
    """Transcribe microphone audio through the local Qwen3-Omni gateway."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        timeout_seconds: float = 90.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def _wav_bytes(self, audio: np.ndarray) -> bytes:
        audio = np.clip(audio, -1, 1)
        pcm = (audio * 32767).astype(np.int16)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(self.NUM_CHANNELS)
            wav.setsampwidth(self.SAMPLE_WIDTH)
            wav.setframerate(self.SAMPLE_RATE)
            wav.writeframes(pcm.tobytes())
        return buffer.getvalue()

    async def _omni_transcribe(self, wav_bytes: bytes) -> str:
        timeout = httpx.Timeout(self.timeout_seconds, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/transcribe",
                files={"audio": ("question.wav", wav_bytes, "audio/wav")},
            )
        if response.status_code >= 400:
            raise RuntimeError(
                f"Omni ASR returned HTTP {response.status_code}: "
                f"{response.text[:300]}"
            )
        return (response.json().get("text") or "").strip()

    def _windows_transcribe(self, wav_bytes: bytes) -> str:
        script = Path(__file__).resolve().parents[3] / "scripts" / "asr_windows.ps1"
        if not script.exists():
            raise RuntimeError(f"Windows ASR helper not found: {script}")
        powershell = shutil.which("powershell") or shutil.which("powershell.exe")
        if not powershell:
            raise RuntimeError("PowerShell is not available for Windows ASR")

        with tempfile.TemporaryDirectory(prefix="scenic-asr-") as temp_dir:
            input_path = Path(temp_dir) / "question.wav"
            output_path = Path(temp_dir) / "transcript.txt"
            input_path.write_bytes(wav_bytes)
            completed = subprocess.run(
                [
                    powershell,
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script),
                    "-InputPath",
                    str(input_path),
                    "-OutputPath",
                    str(output_path),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout or "").strip()
                raise RuntimeError(
                    f"Windows ASR failed with exit code {completed.returncode}: {detail[:300]}"
                )
            if not output_path.exists():
                raise RuntimeError("Windows ASR did not produce a transcript file")
            return output_path.read_text(encoding="utf-8-sig").strip()

    async def async_transcribe_np(self, audio: np.ndarray) -> str:
        if audio.size == 0:
            return ""
        wav_bytes = self._wav_bytes(audio)
        try:
            text = await self._omni_transcribe(wav_bytes)
            if text:
                logger.info(f"Omni ASR transcript: {text}")
                return text
            raise RuntimeError("Omni ASR returned an empty transcript")
        except Exception as exc:
            logger.warning(f"Omni ASR unavailable, trying Windows ASR: {exc}")
            text = await asyncio.to_thread(self._windows_transcribe, wav_bytes)
            if not text:
                raise RuntimeError("Local Windows ASR returned an empty transcript") from exc
            logger.info(f"Windows ASR transcript: {text}")
            return text

    def transcribe_np(self, audio: np.ndarray) -> str:
        if audio.size == 0:
            return ""
        wav_bytes = self._wav_bytes(audio)
        try:
            text = self._omni_transcribe_sync(wav_bytes)
            if text:
                return text
            raise RuntimeError("Omni ASR returned an empty transcript")
        except Exception as exc:
            logger.warning(f"Omni ASR unavailable, trying Windows ASR: {exc}")
            text = self._windows_transcribe(wav_bytes)
            if not text:
                raise RuntimeError("Local Windows ASR returned an empty transcript") from exc
            return text

    def _omni_transcribe_sync(self, wav_bytes: bytes) -> str:
        response = httpx.post(
            f"{self.base_url}/api/transcribe",
            files={"audio": ("question.wav", wav_bytes, "audio/wav")},
            timeout=self.timeout_seconds,
        )
        if response.status_code >= 400:
            raise RuntimeError(
                f"Omni ASR returned HTTP {response.status_code}: "
                f"{response.text[:300]}"
            )
        return (response.json().get("text") or "").strip()
