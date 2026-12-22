import pytest

from app.youtube import video_id

ID = "jNQXAC9IVRw"


@pytest.mark.parametrize("url", [
    f"https://www.youtube.com/watch?v={ID}", f"https://www.youtube.com/watch?list=PL1&v={ID}&t=3s",
    f"https://youtu.be/{ID}?si=abc", f"youtu.be/{ID}", f"https://music.youtube.com/watch?v={ID}",
    f"https://m.youtube.com/shorts/{ID}", f"  https://youtube.com/live/{ID} ",
])
def test_accepts(url):
    assert video_id(url) == ID


@pytest.mark.parametrize("url", [
    "", "hello", "https://example.com/watch?v=" + ID, "https://youtube.com.evil.com/watch?v=" + ID,
    "file:///c:/x", "https://www.youtube.com/playlist?list=PL1", "https://youtu.be/short", "http://[bad",
])
def test_rejects(url):
    assert video_id(url) is None


def test_bot_check_is_explained(monkeypatch, tmp_path):
    from app import youtube
    reason = "Sign in to confirm you\u2019re not a bot. Use --cookies"
    monkeypatch.setattr(youtube, "COOKIES", tmp_path / "cookies.txt")
    assert "blocking anonymous" in youtube.explain(reason)
    youtube.COOKIES.write_text("x")
    assert "Export it again" in youtube.explain(reason)
    assert youtube.explain("Private video").endswith("Private video")


def test_bad_cookie_file_is_explained(monkeypatch, tmp_path):
    from app import youtube
    monkeypatch.setattr(youtube, "COOKIES", tmp_path / "cookies.txt")
    youtube.COOKIES.write_text("not a cookie file")
    with pytest.raises(youtube.LinkError, match="Netscape"):
        youtube.download(ID, tmp_path, lambda p: None)
