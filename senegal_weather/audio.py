"""Voice messages: French text to MP3, offline, with the open 'siwis' voice (CC BY 4.0)."""
from __future__ import annotations

import hashlib
import io
import re
import shutil
import tarfile
import urllib.request
from pathlib import Path

VOICE = Path(__file__).resolve().parents[1] / "voice"
URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
       "vits-piper-fr_FR-siwis-medium.tar.bz2")
SHA256 = "375909aa30842b3a4efa10b1beb1d761af792960ae6873b4d53889f96c66195b"
PAUSE_S = 0.45
# Written for the ear: how the voice should read names it would otherwise spell or garble.
SAY = {"ANACIM": "Anacime", "Mbour": "Mmbour", "Mboro": "Mmboro", "Kayar": "Kaïar", "Cap Skirring": "Cap Skiringue",
       "Saly": "Sali", "Djiffer": "Djifère"}


class VoiceError(Exception):
    """No voice message can be made. The pages work without it."""


def install() -> None:
    """Download the voice once (about 65 MB) and check it is the expected file."""
    if (VOICE / "tokens.txt").exists():
        return
    with urllib.request.urlopen(URL, timeout=120) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise VoiceError("the downloaded voice is not the expected file")
    partial = VOICE.with_name("voice.partial")
    shutil.rmtree(partial, ignore_errors=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:bz2") as archive:
        archive.extractall(partial, filter="data")
    next(partial.iterdir()).rename(VOICE)
    partial.rmdir()


def spoken(sentence: str) -> str:
    for written, said in SAY.items():
        sentence = re.sub(rf"\b{re.escape(written)}\b", said, sentence)
    return sentence


class Speaker:
    def __init__(self):
        try:
            import lameenc
            import sherpa_onnx
        except ImportError as exc:
            raise VoiceError("run: pip install -r requirements-web.txt") from exc
        if not (VOICE / "tokens.txt").exists():
            raise VoiceError("voice not installed, run: python build_site.py --install-voice")
        self.lameenc = lameenc
        model = sherpa_onnx.OfflineTtsVitsModelConfig(
            model=str(next(VOICE.glob("*.onnx"))), tokens=str(VOICE / "tokens.txt"), data_dir=str(VOICE / "espeak-ng-data"),
            length_scale=1.08)  # a little slower than normal speech
        self.tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(vits=model, num_threads=2)))

    def mp3(self, sentences: list[str]) -> tuple[bytes, float]:
        """Return (MP3 data, length in seconds)."""
        samples, rate = [], self.tts.sample_rate
        for sentence in sentences:
            audio = self.tts.generate(spoken(sentence))
            if len(audio.samples) == 0:
                raise VoiceError(f"nothing spoken for: {sentence}")  # never publish a message with a hole in it
            samples += audio.samples
            samples += [0.0] * int(rate * PAUSE_S)
        gain = 0.89 / max(max(samples), -min(samples), 1e-6)
        import array
        pcm = array.array("h", (int(max(-1.0, min(1.0, s * gain)) * 32767) for s in samples))
        encoder = self.lameenc.Encoder()
        encoder.set_bit_rate(48)
        encoder.set_in_sample_rate(rate)
        encoder.set_channels(1)
        encoder.set_quality(3)
        encoder.silence()
        return bytes(encoder.encode(pcm.tobytes())) + bytes(encoder.flush()), len(samples) / rate
