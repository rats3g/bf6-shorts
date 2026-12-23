from bf6.detect import settle_hud_text


def kills(*confs):
    """One kill per entry: None for an icon line, else the weapon-text read's confidence."""
    return [{"wtext": None if c is None else {"weapon": "W", "text": "W", "conf": c}, "_lines": (i,)}
            for i, c in enumerate(confs)]


def unknown(i, sure_text):
    assert sure_text
    return {"weapon": "unknown", "text": "?", "conf": 0.3}


def test_most_lines_text_makes_the_unreadable_ones_text():
    ks = kills(1.0, 0.95, None)
    settle_hud_text(ks, unknown)
    assert [k["wtext"]["text"] for k in ks] == ["W", "W", "?"]


def test_text_majority_needs_one_confident_read():
    ks = kills(0.5, 0.5, None)
    settle_hud_text(ks, unknown)
    assert ks[2]["wtext"] is None


def test_a_few_weak_text_reads_among_icon_lines_are_icons():
    ks = kills(0.75, None, None, 0.12, None)      # e.g. "C4" from "ae 4", and "ae"
    settle_hud_text(ks, unknown)
    assert all(k["wtext"] is None for k in ks)


def test_a_confident_text_read_stays_even_in_a_minority():
    ks = kills(0.95, None, None)
    settle_hud_text(ks, unknown)
    assert ks[0]["wtext"]["conf"] == 0.95


def test_icon_clips_are_left_alone():
    ks = kills(None, None)
    settle_hud_text(ks, unknown)
    assert all(k["wtext"] is None for k in ks)


def test_a_clip_with_only_a_new_weapon_is_a_text_clip():
    # "AK-203" read the same each time: low confidence (it isn't a known name), but surely text.
    ks = kills(0.5, 0.5, None)
    ks[0]["wtext"]["clear"] = True
    settle_hud_text(ks, unknown)
    assert ks[2]["wtext"]["text"] == "?"
