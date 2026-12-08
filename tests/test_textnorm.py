import pytest

from story_to_social.textnorm import content_stems, num_match, numbers_in, split_sentences


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("forty-two thousand nine hundred ninety-five dollars", [42995]),
        ("$42,995", [42995]),
        ("half a million", [500000]),
        ("one and a half million", [1500000]),
        ("between seven and eight", [7, 8]),
        ("minus thirty", [-30]),
        ("-30 degrees", [-30]),
        ("$1.5M", [1500000]),
        ("45K", [45000]),
        ("twenty twenty-seven", [2027]),
        ("nineteen eighty-seven", [1987]),
        ("zero to sixty in five point two", [0, 60, 5.2]),
        ("a hundred and fifty", [150]),
        ("forty percent", [40]),
        ("four point two million", [4200000]),
    ],
)
def test_numbers_in(text: str, want: list[float]) -> None:
    assert numbers_in(text) == [float(x) for x in want]


def test_significant_drops_lone_one() -> None:
    assert numbers_in("one of the best", significant=True) == []


def test_num_match_tolerance() -> None:
    assert num_match(100, 100.4)
    assert not num_match(7000, 7500)


def test_split_sentences_respects_abbreviations() -> None:
    text = "Dr. Reyes spoke on Tuesday. The U.S. grant covers 3.5 years. Service starts in March."
    assert split_sentences(text) == [
        "Dr. Reyes spoke on Tuesday.",
        "The U.S. grant covers 3.5 years.",
        "Service starts in March.",
    ]


def test_content_stems_drop_stopwords_and_match_plurals() -> None:
    assert content_stems("The buses are running") == content_stems("a bus running")
    assert content_stems("the boxes") == content_stems("a box")
