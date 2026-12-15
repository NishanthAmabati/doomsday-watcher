from avengers_watch.matcher import is_bookable_status, match_shows, movie_matches, screen_matches, theatre_matches
from avengers_watch.models import Show


def test_movie_matches_alias_guarded():
    assert movie_matches("Avengers: Doomsday")
    assert movie_matches("Marvel Studios Avengers Doomsday")
    assert movie_matches("avengers-doomsday")
    assert not movie_matches("Avengers: Secret Wars")
    assert not movie_matches("Doomsday")  # guarded


def test_theatre_and_screen():
    assert theatre_matches("Prasads Multiplex, Hyderabad")
    assert not theatre_matches("AMB Cinemas")
    assert screen_matches("PCX")
    assert screen_matches("Prasads PCX Large Screen")
    assert not screen_matches("IMAX")


def test_match_shows_filters_and_keeps_unknown_status():
    shows = [
        Show(source="bms", movie="Avengers: Doomsday", theatre="Prasads Multiplex", city="Hyderabad", screen="PCX", date="2026-12-18", time="10:00 AM", status="Available", booking_url="https://x/1"),
        Show(source="bms", movie="Avengers: Doomsday", theatre="Prasads Multiplex", city="Hyderabad", screen="IMAX", date="2026-12-18", time="10:00 AM", status="Available", booking_url="https://x/2"),
        Show(source="bms", movie="Avengers: Secret Wars", theatre="Prasads Multiplex", city="Hyderabad", screen="PCX", date="2026-12-18", time="10:00 AM", status="Available", booking_url="https://x/3"),
        Show(source="prasads", movie="Avengers: Doomsday", theatre="Prasads Multiplex", city="Hyderabad", screen="PCX", date="2026-12-19", time="01:00 PM", status="", booking_url="https://x/4"),
    ]
    out = match_shows(shows)
    assert [s.booking_url for s in out] == ["https://x/1", "https://x/4"]


def test_status_blocks_sold_out():
    assert is_bookable_status("Available")
    assert is_bookable_status("")
    assert not is_bookable_status("Sold Out")
