import hashlib
import json
from unittest import mock

from app.core.sponsorblock import Segment, SegmentSkipper, SponsorBlockClient, parse_response

S1 = Segment("a", "sponsor", 30, 60)
S2 = Segment("b", "intro", 0, 10)
S3 = Segment("c", "filler", 100, 120)
M1 = Segment("m", "music_offtopic", 200, 210, "mute")


def sk(*segs, enabled=("sponsor", "intro", "music_offtopic")):
    return SegmentSkipper(list(segs), set(enabled))


def test_skips_once_and_respects_categories():
    s = sk(S1, S2, S3)
    assert s.check(0.5) == S2
    assert s.check(10.1) is None
    assert s.check(31) == S1
    assert s.check(60.2) is None
    assert s.check(105) is None           # filler chưa bật


def test_undo_prevents_reskip():
    s = sk(S1)
    seg = s.check(31)
    s.undo(seg)
    assert s.check(30.2) is None and s.check(45) is None


def test_seek_back_rearms():
    s = sk(S1)
    assert s.check(31) == S1
    s.check(61)
    assert s.check(5) is None             # tua về trước đoạn
    assert s.check(31) == S1              # tự bỏ qua lại


def test_seek_into_middle_after_skip_does_not_reskip():
    s = sk(S1)
    s.check(31)
    s.check(61)
    assert s.check(45) is None


def test_no_skip_near_end_and_mute():
    s = sk(S1, M1)
    assert s.check(59.8) is None
    assert s.should_mute(205) and not s.should_mute(215)


def test_parse_response_filters_other_videos():
    data = [{"videoID": "x" * 11, "segments": [{"segment": [1, 5], "category": "sponsor", "UUID": "u"}]},
            {"videoID": "y" * 11, "segments": [{"segment": [1, 5], "category": "sponsor", "UUID": "v"}]},
            {"videoID": "x" * 11, "segments": [{"segment": ["bad"], "category": "sponsor"}]}]
    out = parse_response(data, "x" * 11)
    assert [s.uuid for s in out] == ["u"]


def test_client_uses_hash_prefix():
    vid = "dQw4w9WgXcQ"
    captured = {}

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps([{"videoID": vid, "segments": [
            {"segment": [10, 20], "category": "sponsor", "UUID": "z", "actionType": "skip"}]}]).encode()

    def fake_open(req, timeout):
        captured["url"] = req.full_url
        return Resp()

    with mock.patch("urllib.request.urlopen", fake_open):
        segs = SponsorBlockClient().fetch(vid, ["sponsor"])
    assert hashlib.sha256(vid.encode()).hexdigest()[:4] in captured["url"]
    assert vid not in captured["url"]           # không lộ video ID
    assert segs[0].start == 10
