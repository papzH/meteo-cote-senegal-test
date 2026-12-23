import pytest
from senegal_weather import audio


def test_names_are_written_for_the_ear():
    said = audio.spoken("L'ANACIM, Mbour et Cap Skirring.")
    assert "ANACIM" not in said and "Mbour" not in said and "Skiringue" in said


@pytest.mark.skipif(not (audio.VOICE / "tokens.txt").exists(), reason="voice not installed")
def test_real_voice_makes_an_mp3():
    pytest.importorskip("sherpa_onnx")
    pytest.importorskip("lameenc")
    data, seconds = audio.Speaker().mp3(["Vagues jusqu'à 2 mètres 60, à Kayar."])
    assert data[:1] == b"\xff" and 2 < seconds < 8 and len(data) > 8000
