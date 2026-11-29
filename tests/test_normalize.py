import pytest

from core.normalize import artist_keys, fold, normalize_title, original_title


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Hotel California", "hotel california"),
        ("Don't Stop Believin'", "dont stop believin"),
        ("Yo No Sé Qué Me Pasó", "yo no se que me paso"),
        ("Rock & Roll", "rock and roll"),
        # Same recording: stripped
        ("Stay (feat. Justin Bieber)", "stay"),
        ("Stay [ft. Justin Bieber]", "stay"),
        ("Stay feat. Justin Bieber", "stay"),
        ("Bohemian Rhapsody (Remastered 2011)", "bohemian rhapsody"),
        ("Bohemian Rhapsody - 2011 Remaster", "bohemian rhapsody"),
        ("Bohemian Rhapsody (Digitally Remastered)", "bohemian rhapsody"),
        ("Hey Jude (2015 Remastered Version)", "hey jude"),
        ("Song (Radio Edit)", "song"),
        ("Song - Radio Edit", "song"),
        ("Song (Single Version)", "song"),
        ("Song (Mono)", "song"),
        ('End Of The Road (From "Boomerang")', "end of the road"),
        # Different version: kept
        ("Song (Live)", "song live"),
        ("Song (Acoustic)", "song acoustic"),
        ("Song (Instrumental)", "song instrumental"),
        ("Song (Remix)", "song remix"),
        ("Love Story (Taylor's Version)", "love story taylors version"),
        ("Song (Part 1)", "song part 1"),
    ],
)
def test_normalize_title(title, expected):
    assert normalize_title(title) == expected


@pytest.mark.parametrize(
    "credit, expected",
    [
        ("Simon & Garfunkel", ["simon and garfunkel", "simon"]),
        ("Mark Ronson Featuring Bruno Mars", ["mark ronson featuring bruno mars", "mark ronson"]),
        ("Mark Ronson feat. Bruno Mars", ["mark ronson featuring bruno mars", "mark ronson"]),
        ("Mark Ronson ft. Bruno Mars", ["mark ronson featuring bruno mars", "mark ronson"]),
        (
            "Macklemore & Ryan Lewis Featuring Wanz",
            ["macklemore and ryan lewis featuring wanz", "macklemore and ryan lewis", "macklemore"],
        ),
        ("The Beatles", ["beatles"]),
        ("Lil Nas X", ["lil nas x"]),
        ("Elton John With Ray Cooper", ["elton john with ray cooper", "elton john"]),
        ("The Kid LAROI & Justin Bieber", ["kid laroi and justin bieber", "kid laroi"]),
        ("Beyoncé", ["beyonce"]),
        ("", []),
    ],
)
def test_artist_keys(credit, expected):
    assert artist_keys(credit) == expected


def test_fold_apostrophes_and_punctuation():
    assert fold("Rock 'n' Roll!") == "rock n roll"
    assert fold("  A.B.C.  ") == "a b c"


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Old Town Road (Remix)", "old town road"),
        ("Titanium (David Guetta Remix)", "titanium"),
        ("Song [Club Mix]", "song"),
        ("Song - Extended Mix", "song"),
        ("Song (Dub)", "song"),
        ("Song (Remixed)", "song"),
        ("Song (RMX)", "song"),
        # Not remixes
        ("Mixed Emotions", None),
        ("Song (Live)", None),
        ("Song", None),
    ],
)
def test_original_title(title, expected):
    assert original_title(title) == expected
