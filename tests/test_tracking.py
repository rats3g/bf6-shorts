"""Following kill-feed lines from sample to sample (bf6/detect.py trackers)."""
from bf6 import detect as D

# Name-template hits (y, x) per sample from a real 1080p clip (2026-02-06): my line to
# taylorisdope enters at 76.33 s; at 79.0 the feed scrolls up two rows as older lines expire,
# and my line to Waspinator enters below it at 79.33.
REAL = {76.33: [(137, 293)], 76.67: [(137, 293)], 77.0: [(137, 293)], 77.33: [(137, 293)],
        77.67: [(137, 293)], 78.0: [(137, 293)], 78.33: [(137, 293)], 78.67: [(137, 293)],
        79.0: [(107, 293)], 79.33: [(77, 293), (137, 299)], 79.67: [(77, 293), (137, 299)],
        80.0: [(77, 293), (137, 299)], 80.33: [(77, 293), (137, 299)], 80.67: [(77, 293), (137, 299)],
        81.0: [(34, 293), (94, 299)], 81.33: [(17, 293), (77, 299)], 81.67: [(17, 293), (77, 299)],
        82.0: [(17, 293), (77, 299)], **{round(82.33 + i / 3, 2): [(47, 299)] for i in range(10)},
        **{round(85.67 + i / 3, 2): [(17, 299)] for i in range(11)}}


def samples():
    """An older line of mine (63.67-73.0, last seen at y=107), then the real samples."""
    out = {round(63.67 + i / 3, 2): [(137, 293)] for i in range(7)}
    out.update({round(66.0 + i / 3, 2): [(107, 293)] for i in range(22)})
    out.update(REAL)
    return sorted(out.items())


def test_an_old_track_does_not_claim_a_line_that_scrolled_into_its_place():
    # (The swaying tracker tells such lines apart by their look; this is positions only.)
    tr = D.SteadyTracker(1.0)
    for t, hits in samples():
        tr.step(t, [(y, x, 0.98, None, None, None) for y, x in hits])
    spans = sorted((round(k.first_t, 2), round(k.last_t, 2)) for k in tr.result())
    assert spans == [(63.67, 73.0), (76.33, 82.0), (79.33, 89.0)]


def kill(t, victim, until):
    return {"timestamp": t, "victim": victim, "_until": until}


def test_dedupe_drops_one_line_seen_twice():
    ks = D._dedupe([kill(52.83, "colinw_11", 55.0), kill(56.5, "colinw_1l", 62.0)])   # gone 55.0-56.6
    assert [k["timestamp"] for k in ks] == [52.83]


def test_dedupe_keeps_a_second_line_with_the_same_victim():
    # Grenade at 53 s (line gone at 59.7), then the rifle at 60.7 s (seen until 70.3).
    ks = D._dedupe([kill(52.83, "colinw_11", 59.67), kill(60.5, "colinw_11", 70.33)])
    assert [k["timestamp"] for k in ks] == [52.83, 60.5]


def test_dedupe_keeps_lines_on_screen_at_the_same_time():
    # Victim names read roughly: MAleman77_ read as "Acelypert", Acehyperlama as "Acehypert".
    ks = D._dedupe([kill(19.83, "Acelypert", 31.0), kill(21.17, "Acehypert", 29.0)])
    assert len(ks) == 2


def test_dedupe_keeps_different_victims():
    ks = D._dedupe([kill(76.17, "taylorisdope", 82.0), kill(79.17, "Waspinator", 89.0)])
    assert len(ks) == 2


def test_find_hits_keeps_lines_ending_in_my_name_apart_as_deaths():
    import cv2
    import numpy as np
    crop = np.zeros((80, 576, 3), np.uint8)
    for y, x in ((20, 120), (60, 460)):     # killer (left), then victim at the line's end
        cv2.putText(crop, "> rats3g", (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
    tpl = D.tophat(crop[2:26, 118:216], 9)
    victims = []
    hits = D.find_hits(crop, tpl, 1920, 1344, 9, victims)
    assert [(x, round(sc, 2)) for _, x, sc in hits] == [(118, 1.0)]
    assert [(x, round(sc, 2)) for _, x, sc in victims] == [(458, 1.0)]
    assert D.find_hits(crop, tpl, 1920, 1344, 9) == hits


def test_spawns_are_runs_of_black_samples():
    assert D.spawn_times([1.33, 1.67, 24.67, 25.0, 25.33, 80.0], 3) == [1.33, 24.67, 80.0]


def test_respawn_is_the_first_spawn_before_the_next_death():
    deaths = [{"timestamp": 8.83}, {"timestamp": 22.5}, {"timestamp": 29.5}]
    D.add_respawns(deaths, [1.33, 24.67])     # 1.33: spawning after a death before the clip
    # Revived after 8.83 (no spawn before the next death); clip ended after 29.5.
    assert [d["respawn"] for d in deaths] == [None, 24.67, None]


def test_a_death_line_seen_twice_is_one_death():
    def d(t, until):
        return {"timestamp": t, "_until": until}
    one = D._dedupe_deaths([d(22.5, 24.0), d(24.67, 31.0)])                 # hidden for a moment
    two = D._dedupe_deaths([d(22.5, 32.0), d(29.5, 39.0)])                  # both on screen at 30 s
    assert ([x["timestamp"] for x in one], [x["timestamp"] for x in two]) == ([22.5], [22.5, 29.5])
