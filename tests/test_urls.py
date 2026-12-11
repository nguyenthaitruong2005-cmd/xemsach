from app.core.urls import fmt_time, parse_input, parse_time, watch_url

VID = "dQw4w9WgXcQ"


def test_watch_and_short_links():
    for url in (f"https://www.youtube.com/watch?v={VID}", f"https://youtu.be/{VID}",
                f"https://www.youtube.com/shorts/{VID}", f"https://m.youtube.com/watch?feature=x&v={VID}",
                f"https://music.youtube.com/watch?v={VID}", f"https://www.youtube.com/live/{VID}", VID):
        assert parse_input(url).video_id == VID, url


def test_playlist_and_time():
    r = parse_input(f"https://www.youtube.com/watch?v={VID}&list=PLabcdefghij123&t=1m30s")
    assert (r.video_id, r.playlist_id, r.start) == (VID, "PLabcdefghij123", 90)
    r = parse_input("https://www.youtube.com/playlist?list=PLabcdefghij123")
    assert r.video_id is None and r.playlist_id == "PLabcdefghij123"
    assert parse_input(f"https://youtu.be/{VID}?t=75").start == 75


def test_query_fallback():
    assert parse_input("nhạc lofi chill").query == "nhạc lofi chill"
    assert parse_input("programming").query == "programming"   # 11 chữ cái ≠ video id
    assert parse_input("   ").query is None


def test_helpers():
    assert parse_time("1h2m3s") == 3723
    assert fmt_time(3723) == "1:02:03" and fmt_time(65) == "1:05"
    assert watch_url(VID, 90).endswith("&t=90s")
