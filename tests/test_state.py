from avengers_watch.models import Show
from avengers_watch.state import State


def test_state_dedupe_and_persist(tmp_path):
    p = tmp_path / "state.json"
    state = State.load(p)
    s1 = Show(source="bms", movie="Avengers: Doomsday", theatre="Prasads Multiplex", screen="PCX", date="2026-12-18", time="10:00 AM", booking_url="u1")
    s2 = Show(source="bms", movie="Avengers: Doomsday", theatre="Prasads Multiplex", screen="PCX", date="2026-12-18", time="01:00 PM", booking_url="u2")

    new = state.diff_new([s1, s2])
    assert len(new) == 2
    state.mark_seen(new)
    state.save(p)

    loaded = State.load(p)
    assert loaded.diff_new([s1, s2]) == []
    assert len(loaded.diff_new([s1, Show(source="bms", movie="Avengers: Doomsday", theatre="Prasads Multiplex", screen="PCX", date="2026-12-18", time="04:00 PM", booking_url="u3")])) == 1
