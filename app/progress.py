"""Turns the progress bars that libraries print (tqdm) into callbacks."""


def reporter(on_progress, on_start=lambda: None, minimum=0):
    """A stand-in for tqdm. Bars with a total below minimum are ignored.

    Reports only changes of half a percent or more: downloads update every 8 KB.
    """
    class Bar:
        def __init__(self, iterable=None, total=None, **_):
            self.iterable, self.total, self.n, self.sent = iterable, total or 0, 0, 0.0
            self.active = self.total > minimum
            if self.active:
                on_start()

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def close(self):
            pass

        def update(self, n=1):
            self.n += n
            if self.active:
                share = min(1.0, self.n / self.total)
                if share - self.sent >= 0.005 or share == 1.0 > self.sent:
                    self.sent = share
                    on_progress(share)

    return Bar
