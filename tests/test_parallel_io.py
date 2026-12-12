"""
Regression tests for app.etl.data.remote.remote_data's multi-dataset fetch
(quality scan, item 12/12: parallelize sequential I/O).

GEEDataExtractor.extract() fetches each requested dataset
(`[dataset1,dataset2,...]`) via collector.collect()/collect_area() - one
independent Earth Engine network call per dataset, combined only
afterwards by an auto-join loop. These calls used to run one at a time in
a plain `for dataset in datasets:` loop, so N datasets took N times as
long to fetch as one, even though nothing about them depends on another
dataset's fetch completing first.

_fetch_all() (remote_data.py) now runs them concurrently via a
ThreadPoolExecutor, appropriate here because each call spends almost all
of its time blocked on the network (ee's getRegion(...).getInfo() round
trip), not on the GIL.

These tests patch GoogleEarthAPIDataCollector.collect()/collect_area()
directly with deliberately slow fakes - that's the exact seam
GEEDataExtractor.extract() calls through, and patching it (rather than
`ee` itself, which tests/test_gee_extraction.py already covers in depth
for the single-call behavior) is what lets a wall-clock timing assertion
actually prove concurrent execution instead of merely not crashing.
GoogleEarthAPIDataCollector.__init__ still needs `ee.Authenticate()`/
`ee.Initialize()` stubbed out so constructing one needs no live Google
Cloud auth, matching tests/test_gee_extraction.py's own fake_ee fixture.

Run with:  pytest tests/test_parallel_io.py
"""

import threading
import time
from unittest import mock

import pandas as pd
import pytest

from app.etl.data.remote.remote_data import GEEDataExtractor, _fetch_all
from app.etl.data.remote.gee.google_earth_api_data_collector import (
    GoogleEarthAPIDataCollector,
)

SLEEP_SECONDS = 0.25


@pytest.fixture
def no_real_gee_auth():
    """GoogleEarthAPIDataCollector.__init__ calls ee.Authenticate()/
    ee.Initialize() - stub those out (same approach as
    tests/test_gee_extraction.py's fake_ee fixture) so constructing one
    needs no live Google Cloud auth or network access. collect()/
    collect_area() themselves are monkeypatched per-test below, so nothing
    else here ever touches `ee`."""
    fake_ee = mock.MagicMock()
    fake_ee.Authenticate = lambda: None
    fake_ee.Initialize = lambda project=None: None
    with mock.patch(
        "app.etl.data.remote.gee.google_earth_api_data_collector.ee", fake_ee
    ):
        yield


def _make_sleepy_collect(sleep_seconds=SLEEP_SECONDS):
    """A fake collect()/collect_area() that blocks for a fixed duration and
    records its own start/end times (monotonic clock, thread-safe via the
    GIL's atomic list.append) - timestamps genuine concurrent execution
    overlaps, not just call counts."""
    calls = []

    def fake(self, *, dataset, **kwargs):
        start = time.monotonic()
        time.sleep(sleep_seconds)
        end = time.monotonic()
        calls.append((dataset, start, end))
        return pd.DataFrame({"time": [1700000000000 + hash(dataset) % 1000], dataset: [1.0]})

    return fake, calls


def _max_overlap_count(calls):
    """How many of `calls`' [start, end) windows were open at the same
    instant, at most - >1 means at least two ran concurrently."""
    events = []
    for _, start, end in calls:
        events.append((start, 1))
        events.append((end, -1))
    events.sort()
    running = 0
    peak = 0
    for _, delta in events:
        running += delta
        peak = max(peak, running)
    return peak


class TestFetchAllDirectly:
    def test_runs_independent_items_concurrently(self):
        def slow_double(x):
            time.sleep(SLEEP_SECONDS)
            return x * 2

        start = time.monotonic()
        results = _fetch_all(slow_double, [1, 2, 3, 4])
        duration = time.monotonic() - start

        assert results == [2, 4, 6, 8]
        # Sequential would take >= 4 * SLEEP_SECONDS; concurrent should
        # comfortably finish in well under half that.
        assert duration < 2 * SLEEP_SECONDS

    def test_preserves_input_order_regardless_of_completion_order(self):
        # Item 0 sleeps longest, so if this were completion-ordered the
        # result list would come back reversed; executor.map()'s ordering
        # guarantee means it still comes back as [0, 1, 2].
        sleep_times = {0: 0.3, 1: 0.1, 2: 0.0}

        def fetch(i):
            time.sleep(sleep_times[i])
            return i

        assert _fetch_all(fetch, [0, 1, 2]) == [0, 1, 2]

    def test_single_item_skips_the_pool_but_still_works(self):
        assert _fetch_all(lambda x: x + 1, [41]) == [42]

    def test_an_exception_from_one_item_still_propagates(self):
        def fetch(i):
            if i == 2:
                raise ValueError(f"boom on {i}")
            return i

        with pytest.raises(ValueError, match="boom on 2"):
            _fetch_all(fetch, [1, 2, 3])


class TestGEEDataExtractorMultiDatasetFetchIsConcurrent:
    def test_point_query_fetches_multiple_datasets_concurrently(
        self, no_real_gee_auth, monkeypatch
    ):
        fake_collect, calls = _make_sleepy_collect()
        monkeypatch.setattr(GoogleEarthAPIDataCollector, "collect", fake_collect)

        path = (
            "{myproj|[MODIS/061/MOD11A1,USGS/SRTMGL1_003,COPERNICUS/S2]"
            "|2024-01-01|2024-01-31|31.2|29.9|1000}"
        )
        start = time.monotonic()
        df = GEEDataExtractor(path).extract()
        duration = time.monotonic() - start

        assert isinstance(df, pd.DataFrame)
        assert len(calls) == 3
        # Sequential would take >= 3 * SLEEP_SECONDS (~0.75s); concurrent
        # finishes in well under double one call's duration.
        assert duration < 2 * SLEEP_SECONDS
        assert _max_overlap_count(calls) > 1

    def test_area_query_fetches_multiple_datasets_concurrently(
        self, no_real_gee_auth, monkeypatch
    ):
        fake_collect_area, calls = _make_sleepy_collect()
        monkeypatch.setattr(
            GoogleEarthAPIDataCollector, "collect_area", fake_collect_area
        )

        path = (
            "{myproj|[MODIS/061/MOD11A1,USGS/SRTMGL1_003]"
            "|2024-01-01|2024-01-31|_|_|_|"
            "AREA((31.0,29.5),(31.5,29.5),(31.5,30.0),(31.0,30.0))}"
        )
        start = time.monotonic()
        df = GEEDataExtractor(path).extract()
        duration = time.monotonic() - start

        assert isinstance(df, pd.DataFrame)
        assert len(calls) == 2
        assert duration < 2 * SLEEP_SECONDS
        assert _max_overlap_count(calls) > 1

    def test_single_dataset_point_query_is_unaffected(
        self, no_real_gee_auth, monkeypatch
    ):
        fake_collect, calls = _make_sleepy_collect(sleep_seconds=0.05)
        monkeypatch.setattr(GoogleEarthAPIDataCollector, "collect", fake_collect)

        path = "{myproj|MODIS/061/MOD11A1|2024-01-01|2024-01-31|31.2|29.9|1000}"
        df = GEEDataExtractor(path).extract()

        assert isinstance(df, pd.DataFrame)
        assert len(calls) == 1
