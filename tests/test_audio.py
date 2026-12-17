import pytest

from bf6 import audio as A

OBS = [{"n": 1, "label": "Full Mix"}, {"n": 2, "label": "Battlefield"}, {"n": 3, "label": "Discord"},
       {"n": 4, "label": "Mic"}, {"n": 5, "label": "Desktop"}]
JANUARY = [{"n": 1, "label": "Battlefield"}, {"n": 2, "label": "Discord"}, {"n": 3, "label": "Mic"},
           {"n": 4, "label": "Track4"}, {"n": 5, "label": "Track5"}]


@pytest.fixture
def tracks(monkeypatch):
    """Sets the tracks A.tracks() reports for any path."""
    def use(ts):
        monkeypatch.setattr(A, "tracks", lambda path: ts)
    return use


@pytest.mark.parametrize("sel, want", [
    (None, []), ("", []), (3, [3]), ("Battlefield+Mic", ["Battlefield", "Mic"]),
    ("2+ Mic ", [2, "Mic"]), (["Battlefield", 4, " "], ["Battlefield", 4]),
])
def test_parse(sel, want):
    assert A.parse(sel) == want


def test_text():
    assert A.text(["Battlefield", 4]) == "Battlefield+4"
    assert A.text(None) == ""


def test_resolve_by_label_ignores_case_and_order(tracks):
    tracks(OBS)
    assert A.resolve("x", ["mic", "BATTLEFIELD"]) == ([4, 2], [])


def test_resolve_same_labels_in_a_different_layout(tracks):
    tracks(JANUARY)
    assert A.resolve("x", ["Battlefield", "Mic"]) == ([1, 3], [])


def test_resolve_by_number_and_duplicates(tracks):
    tracks(OBS)
    assert A.resolve("x", [2, "Battlefield", 5]) == ([2, 5], [])


def test_resolve_unknown_falls_back_to_first_track(tracks):
    tracks(OBS)
    picked, notes = A.resolve("x", ["Spotify"])
    assert picked == [1]
    assert notes == ["no audio track 'Spotify'", "using the first track"]


def test_resolve_partly_unknown_keeps_the_rest(tracks):
    tracks(OBS)
    assert A.resolve("x", ["Spotify", "Mic"]) == ([4], ["no audio track 'Spotify'"])


def test_resolve_not_set_is_first_track_without_notes(tracks):
    tracks(OBS)
    assert A.resolve("x", None) == ([1], [])


def test_resolve_single_track_is_always_track_one(tracks):
    tracks([{"n": 1, "label": ""}])
    assert A.resolve("x", ["Battlefield", "Mic"]) == ([1], [])


def test_resolve_no_audio(tracks):
    tracks([])
    assert A.resolve("x", ["Battlefield"]) == ([], [])


def test_mix_filter():
    assert A.mix_filter([2]) == "[0:a:1]anull[a]"
    assert A.mix_filter([2, 4], input_no=1, out="m") == "[1:a:1][1:a:3]amix=inputs=2:duration=longest:normalize=0[m]"


@pytest.mark.media
def test_tracks_reads_labels_and_drops_generic_ones(tmp_path):
    from dev.synthetic import make_clip

    clip = tmp_path / "multi.mp4"
    make_clip(clip, 1, ["Battlefield", "SoundHandler", None, "Mic"])
    assert A.tracks(str(clip)) == [{"n": 1, "label": "Battlefield"}, {"n": 2, "label": ""},
                                   {"n": 3, "label": ""}, {"n": 4, "label": "Mic"}]
    assert A.describe(str(clip)) == "1 Battlefield, 2, 3, 4 Mic"
