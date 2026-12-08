from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from story_to_social.config import load_config

FIXTURES = Path(__file__).parent / "fixtures"
HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


@pytest.fixture
def cfg() -> dict:
    return load_config(sets=["llm.provider=none"])


def words_from(text: str, speaker: str = "S1", start: float = 0.0, step: float = 0.4) -> list[dict]:
    """Evenly timed words for tests: 'a b c' -> [{'text','start','end','speaker'}...]."""
    out = []
    t = start
    for w in text.split():
        out.append({"text": w, "start": round(t, 3), "end": round(t + step * 0.8, 3), "speaker": speaker})
        t += step
    return out


@pytest.fixture(scope="session")
def demo_inputs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg not installed")
    from story_to_social.demo import make_inputs

    return make_inputs(tmp_path_factory.mktemp("inputs"))
