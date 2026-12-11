import pytest

from app.config import Settings
from app.core.storage import QUEUE_PLAYLIST, Storage, StorageError


@pytest.fixture
def db(tmp_path):
    s = Storage(tmp_path / "t.db")
    yield s
    s.close()


def test_history_and_resume(db):
    db.touch_history("aaaaaaaaaaa")
    db.upsert_video("aaaaaaaaaaa", "Tiêu đề", duration=300)
    db.save_position("aaaaaaaaaaa", 120, 300)
    assert db.video("aaaaaaaaaaa").last_pos == 120
    db.save_position("aaaaaaaaaaa", 295, 300)          # gần hết → về 0
    assert db.video("aaaaaaaaaaa").last_pos == 0
    assert db.history()[0].title == "Tiêu đề"


def test_playlists(db):
    pid = db.ensure_playlist("Nhạc")
    assert db.add_to_playlist(pid, [("aaaaaaaaaaa", "A"), ("bbbbbbbbbbb", "B"), ("aaaaaaaaaaa", "")]) == 2
    db.move_item(pid, "bbbbbbbbbbb", -1)
    assert [v.id for v in db.playlist_items(pid)] == ["bbbbbbbbbbb", "aaaaaaaaaaa"]
    queue = dict((n, i) for i, n in db.playlists())[QUEUE_PLAYLIST]
    with pytest.raises(StorageError):
        db.delete_playlist(queue)


def test_bookmarks_settings_cache(db):
    db.add_bookmark("ccccccccccc", 42.5, "  điểm hay ")
    assert db.bookmarks("ccccccccccc")[0].note == "điểm hay"
    s = Settings(speed=2.0, sb_categories=["sponsor"])
    db.save_settings(s.to_dict())
    loaded = Settings.from_dict(db.load_settings())
    assert loaded.speed == 2.0 and loaded.sb_categories == ["sponsor"]
    db.sb_cache_put("ccccccccccc", [{"uuid": "u"}])
    assert db.sb_cache_get("ccccccccccc") == [{"uuid": "u"}]


def test_settings_sanitizes():
    s = Settings.from_dict({"speed": 9, "volume": -5, "quality": 123, "unknown": 1})
    assert (s.speed, s.volume, s.quality) == (3.0, 0, 1080)
