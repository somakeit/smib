"""
The indexes SensorLog relies on, and the pipeline that depends on them.

get_latest_log_per_device() reads the whole collection unless Mongo can serve the
$sort/$group pair from an index. That collection grows by roughly one document per device
per minute, is never trimmed, and is read by both /howfresh and every App Home open - so
losing the compound index turns a 3-document index walk into a full collection scan.
Measured on 12,000 documents across 3 devices: 3 documents examined with the index,
12,000 without.

These assertions are deliberately about the declaration rather than the query plan:
verifying the plan needs a live MongoDB, which belongs in the image smoke test, not here.
What they catch is the index being dropped or reordered, and the pipeline drifting out of
step with it - either of which silently restores the collection scan.
"""

import inspect
import re

import pymongo

from plugins.space.smibhid.sensor.models import SensorLog


def get_index(name: str) -> pymongo.IndexModel | None:
    return next(
        (
            index
            for index in SensorLog.Settings.indexes
            if index.document.get("name") == name
        ),
        None,
    )


class TestDeviceTimestampIndex:
    def test_the_compound_index_is_declared(self):
        assert get_index("device_timestamp") is not None

    def test_device_leads_the_key_and_timestamp_descends(self):
        """
        Order matters and is not interchangeable. `device` must lead so Mongo can walk one
        device's entries at a time, and `timestamp` must descend so the newest reading per
        device is the first key it meets - which is what lets $first avoid a scan.
        """
        index = get_index("device_timestamp")

        assert list(index.document["key"].items()) == [
            ("device", pymongo.ASCENDING),
            ("timestamp", pymongo.DESCENDING),
        ]


class TestLatestLogPerDevicePipeline:
    def test_the_first_sort_matches_the_index_key(self):
        """
        A plain `{"timestamp": -1}` sort here cannot use the compound index, so Mongo sorts
        the entire collection in memory before grouping - the regression the index exists to
        prevent. Pin the sort to the index key order so the two cannot drift apart.

        The pipeline is a function local, so this reads the source. Crude, but it fails
        loudly if the sort changes, which an assertion on the returned documents would not:
        both the fast and the slow pipeline return identical results.
        """
        source = inspect.getsource(SensorLog.get_latest_log_per_device.__func__)
        index_key = list(get_index("device_timestamp").document["key"].items())
        first_sort = re.search(r'\{"\$sort": \{(.+?)\}\}', source).group(1)

        for field, direction in index_key:
            assert f'"{field}": pymongo.{"ASCENDING" if direction == 1 else "DESCENDING"}' in first_sort

    def test_group_takes_the_first_entry_per_device(self):
        """
        `$first` is what makes the index walk pay off - it stops at one entry per device.
        A `$last` or a `$push`/slice would read every entry for every device instead.
        """
        source = inspect.getsource(SensorLog.get_latest_log_per_device.__func__)

        assert '"$group": {"_id": "$device", "doc": {"$first": "$$ROOT"}}' in source
