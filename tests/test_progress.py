from app.progress import reporter


def test_reports_share_without_flooding():
    seen, starts = [], []
    with reporter(seen.append, lambda: starts.append(1), minimum=1000)(total=100_000) as bar:
        for _ in range(100_000):
            bar.update(1)
    assert seen[-1] == 1.0 and 100 < len(seen) <= 201 and starts == [1]


def test_small_downloads_are_ignored():
    seen = []
    reporter(seen.append, lambda: seen.append("start"), minimum=1000)(total=500).update(500)
    assert seen == []
