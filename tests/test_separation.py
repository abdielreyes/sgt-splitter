import numpy as np
import pytest

from app import options, separation


def test_the_rest_goes_to_other_and_nothing_is_lost(monkeypatch):
    rng = np.random.default_rng(0)
    parts = {k: rng.normal(size=(1000, 2)).astype(np.float32) for k in options.ORDER}
    mix = sum(parts.values())
    monkeypatch.setattr(separation, "run_model", lambda *a: dict(parts))
    out = separation.split(mix, options.split_settings(["piano", "vocals"], "best"))
    assert list(out) == ["vocals", "piano", "other"]
    assert np.allclose(sum(out.values()), mix, atol=1e-5)
    assert np.allclose(out["other"], parts["drums"] + parts["bass"] + parts["guitar"] + parts["other"], atol=1e-5)


def test_half_precision_failure_is_repeated_in_full(monkeypatch):
    good = {k: np.ones((10, 2), np.float32) for k in options.ORDER}
    answers = [{k: v * np.nan for k, v in good.items()}, good]
    full = []
    monkeypatch.setattr(separation, "run_model", lambda *a: answers.pop(0))
    monkeypatch.setattr(separation, "load", lambda s, full_precision=False: full.append(full_precision))
    assert np.isfinite(separation.split(np.ones((10, 2)) * 6, options.split_settings(["bass"], "best"))["bass"]).all()
    assert full == [True]


@pytest.mark.parametrize("passes", [1, 2, 3])
def test_variants_can_be_undone(passes):
    x = np.random.default_rng(0).normal(size=(500, 2))
    found = list(separation.variants(x, passes))
    assert len(found) == passes
    for y, undo in found:
        assert np.allclose(undo(y), x)
