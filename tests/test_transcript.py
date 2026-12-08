import json
from pathlib import Path

from story_to_social.transcript import load_transcript


def test_srt_with_speaker_labels(tmp_path: Path) -> None:
    p = tmp_path / "t.srt"
    p.write_text(
        "1\n00:00:01,000 --> 00:00:03,000\nDANA: The bus comes every thirty minutes.\n\n"
        "2\n00:00:03,500 --> 00:00:05,000\n>> Is that enough?\n"
    )
    tr = load_transcript(p)
    assert tr["timing"] == "cue"
    assert tr["words"][0]["speaker"] == "DANA"
    assert tr["words"][0]["start"] == 1.0
    assert tr["words"][-1]["text"] == "enough?"
    assert tr["words"][-1]["end"] <= 5.0


def test_vtt_voice_tags(tmp_path: Path) -> None:
    p = tmp_path / "t.vtt"
    p.write_text("WEBVTT\n\n00:01.000 --> 00:04.000\n<v Dana Reyes>We are short eleven drivers.\n")
    tr = load_transcript(p)
    assert tr["speakers"] == ["Dana Reyes"]
    assert [w["text"] for w in tr["words"]][:3] == ["We", "are", "short"]


def test_whisper_json_fills_untimed_numbers(tmp_path: Path) -> None:
    p = tmp_path / "t.json"
    p.write_text(
        json.dumps(
            {
                "segments": [
                    {
                        "start": 0,
                        "end": 2,
                        "words": [
                            {"word": "It", "start": 0.0, "end": 0.2},
                            {"word": "costs"},
                            {"word": "$4.2", "start": None},
                            {"word": "million.", "start": 1.2, "end": 1.8},
                        ],
                    }
                ]
            }
        )
    )
    tr = load_transcript(p)
    assert tr["timing"] == "word"
    assert all(w["start"] is not None for w in tr["words"])
    assert tr["words"][2]["interpolated"]


def test_deepgram_json(tmp_path: Path) -> None:
    p = tmp_path / "dg.json"
    p.write_text(
        json.dumps(
            {
                "results": {
                    "channels": [
                        {
                            "alternatives": [
                                {
                                    "words": [
                                        {
                                            "word": "hello",
                                            "punctuated_word": "Hello.",
                                            "start": 0.1,
                                            "end": 0.4,
                                            "speaker": 0,
                                        }
                                    ]
                                }
                            ]
                        }
                    ]
                }
            }
        )
    )
    tr = load_transcript(p)
    assert tr["words"][0] == {"text": "Hello.", "start": 0.1, "end": 0.4, "speaker": "S0"}


def test_plain_text_needs_alignment(tmp_path: Path) -> None:
    p = tmp_path / "t.txt"
    p.write_text("DANA: We are short.\nREPORTER: Why?\n")
    tr = load_transcript(p)
    assert tr["timing"] == "none"
    assert tr["speakers"] == ["DANA", "REPORTER"]
