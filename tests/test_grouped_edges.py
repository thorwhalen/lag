"""Grouped metrics: no group vanishes unseen, and a bad SLO is refused before a run."""

import pytest

from lag.probe import _check_slos, _group_key, _reported_metrics


def test_a_group_without_a_usable_number_is_kept():
    out = _reported_metrics(
        '{"s": [{"value": 0.9, "group": {"t": "a"}}, {"value": null, "group": {"t": "b"}},'
        ' {"value": NaN, "group": {"t": "c"}}, {"value": 0.1, "group": {"t": null}}]}'
    )
    assert [(e["group"]["t"], e["value"]) for e in out["s"]] == [
        ("a", 0.9),
        ("b", None),
        ("c", None),
        (None, 0.1),
    ]


def test_the_first_usable_entry_of_a_group_wins():
    out = _reported_metrics(
        '{"s": [{"value": null, "group": {"t": "a"}}, {"value": 2, "group": {"t": "a"}},'
        ' {"value": 3, "group": {"t": "a"}}]}'
    )
    assert [e["value"] for e in out["s"]] == [2]


def test_int_and_float_labels_are_one_group():
    def key(label):
        return _group_key({"context": {"group": {"k": label}}})

    assert key(5) == key(5.0) != key(5.5)


@pytest.mark.parametrize(
    "slo",
    [
        "p",
        {"max": 1},
        {"probe": "p", "mx": 1},
        {"probe": "p", "max": "1s"},
        {"probe": "p", "max": 1, "stat": "p42"},
    ],
)
def test_bad_slo_is_refused(slo):
    with pytest.raises(ValueError):
        _check_slos([slo])


def test_numeric_text_stays_a_bound():
    assert _check_slos([{"probe": "p", "max": "1e3"}])
