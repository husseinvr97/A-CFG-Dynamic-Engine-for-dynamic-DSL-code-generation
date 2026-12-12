from concurrent.futures import ThreadPoolExecutor
from pandas import DataFrame
from app.etl.data.base_data_types import IExtractor, FieldPathBase
from app.etl.data.remote.gee.google_earth_api_data_collector import (
    GoogleEarthAPIDataCollector,
)
import re


def _fetch_all(fetch_one, items):
    """Run fetch_one(item) for every item in items (quality scan, item
    12/12: parallelize sequential I/O).

    Each call is an independent, I/O-bound Earth Engine network request
    (collector.collect()/collect_area()'s getRegion(...).getInfo()) with
    no data dependency on any other dataset's fetch - the results are
    only combined afterwards, by the auto-join loops just below each
    call site in extract(). They used to run one at a time in a plain
    for loop, so fetching N datasets took N times as long as fetching
    one, even though nothing required that. A thread pool is appropriate
    here specifically because each call spends almost all of its time
    blocked waiting on the network, not on the GIL - the same reasoning
    ai_assistant/ThreadScrapper.py already applies to its own per-dataset
    Playwright scraping via the same concurrent.futures.ThreadPoolExecutor.

    Returns results in `items` order - not completion order - via
    ThreadPoolExecutor.map()'s own ordering guarantee, so the auto-join
    loops see the exact same per-dataset ordering (and therefore the
    exact same joined output) they always have. A single item skips the
    pool entirely, since there's nothing to overlap.
    """
    if len(items) == 1:
        return [fetch_one(items[0])]
    with ThreadPoolExecutor(max_workers=min(len(items), 8)) as executor:
        return list(executor.map(fetch_one, items))


class GEEDataExtractor(FieldPathBase, IExtractor):
    def __init__(self, path: str):
        FieldPathBase.__init__(self, path)

    def _parse_path(self, path: str):
        path = path.strip()

        # remove optional wrapper {}
        if path.startswith("{") and path.endswith("}"):
            path = path[1:-1]

        # Split by pipe: project|dataset|start|end|lon|lat|scale
        parts = path.split("|")

        if len(parts) < 7:
            raise ValueError(
                f"Expected at least 7 parts "
                f"(project|dataset|start|end|lon|lat|scale), "
                f"got {len(parts)}: {parts}"
            )

        project = parts[0]
        dataset_block = parts[1]
        start = parts[2]
        end = parts[3]
        lon = parts[4]
        lat = parts[5]
        scale = parts[6]

        # Support multiple datasets:
        # [dataset1,dataset2,dataset3]
        if dataset_block.startswith("[") and dataset_block.endswith("]"):
            datasets = [
                d.strip()
                for d in dataset_block[1:-1].split(",")
                if d.strip()
            ]
        else:
            datasets = [dataset_block.strip()]

        return project, datasets, start, end, lon, lat, scale

    def extract(self) -> DataFrame:
        full_path = self.path.strip()

        # ---------------------------------------------------
        # AREA((lon,lat),(lon,lat),...)
        # ---------------------------------------------------
        area_match = re.search(r"AREA\(\((.+)\)\)", full_path)

        if area_match:
            # Extract everything before AREA(...)
            before_area = full_path[: area_match.start()].strip("|")

            (
                project,
                datasets,
                start,
                end,
                _,
                _,
                _,
            ) = self._parse_path(before_area)

            collector = GoogleEarthAPIDataCollector(projectname=project)

            # Parse polygon coordinates
            coord_str = area_match.group(1)

            pairs = re.findall(
                r"([\d.+-]+)\s*,\s*([\d.+-]+)",
                coord_str,
            )

            coords = [
                [float(lon), float(lat)]
                for lon, lat in pairs
            ]

            dfs = _fetch_all(
                lambda dataset: collector.collect_area(
                    dataset=dataset,
                    start_date=start,
                    end_date=end,
                    coordinates=coords,
                ),
                datasets,
            )

            if len(dfs) == 1:
                return dfs[0]

            # Auto join multiple area datasets
            from app.etl.core import join

            result = dfs[0]

            for df in dfs[1:]:
                result = join(
                    result,
                    df,
                    "time",
                    "time",
                    how="outer",
                )

            return result

        # ---------------------------------------------------
        # NORMAL POINT EXTRACTION
        # ---------------------------------------------------
        (
            project,
            datasets,
            start,
            end,
            lon,
            lat,
            scale,
        ) = self._parse_path(full_path)

        collector = GoogleEarthAPIDataCollector(projectname=project)

        # Known-issue fix: collect()'s old signature had no `dataset`
        # parameter at all, so this keyword-argument call always raised a
        # TypeError before ever reaching Earth Engine. `dataset=` (not the
        # old `satellite=`) to match collect_area()'s own parameter name
        # just below, now that both route through the same generic,
        # arbitrary-dataset loader.
        dfs = _fetch_all(
            lambda dataset: collector.collect(
                dataset=dataset,
                start_date=start,
                end_date=end,
                longitude=float(lon),
                latitude=float(lat),
                scale=float(scale),
            ),
            datasets,
        )

        # Single dataset
        if len(dfs) == 1:
            return dfs[0]

        # Auto join multiple datasets
        from app.etl.core import join

        result = dfs[0]

        for df in dfs[1:]:
            result = join(
                result,
                df,
                "time",
                "time",
                how="outer",
            )

        return result