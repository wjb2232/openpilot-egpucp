import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import refresh


class MapRefreshTests(unittest.TestCase):
    def test_trigger_movement_freshness_and_retry(self):
        now = 1_000_000
        position = [116, 39]
        nearby = {"stamp_ms": now, "position": [116.001, 39]}
        moved = {"stamp_ms": now, "position": [116.003, 39]}
        anchor = {"sha256": "match", "position": position, "laneCheckedAtMs": now}
        self.assertEqual(refresh.due(nearby, anchor, 0, "match", now), "location remains within the cached area")
        self.assertIsNone(refresh.due(nearby, {**anchor, "laneCheckedAtMs": now - refresh.LANE_RECHECK_MS},
                                     0, "match", now))
        self.assertIsNone(refresh.due(moved, anchor, 0, "match", now))
        self.assertIsNone(refresh.due(nearby, anchor, 0, "different", now))
        self.assertEqual(refresh.due(moved, anchor, now - 1, "match", now), "waiting before retry")
        self.assertEqual(refresh.due(moved, anchor, 0, "match", now + 2001), "no fresh GNSS fix")

    def test_empty_failed_and_stale_capture_do_not_replace_asset(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture, query, asset, anchor = (root / name for name in ("roads", "query", "asset", "anchor"))
            asset.write_bytes(b"last validated map")
            fix = {"stamp_ms": 100, "position": [116, 39]}
            query.write_text("116000000 39000000 120")
            for data in ("", "1\t116000000\t39000000\t0\t0\n", "1\t116000000\t39000000\t99000\t0\n"):
                capture.write_text(data)
                with self.assertRaises(ValueError):
                    refresh.publish(capture, query, asset, anchor, fix, 100, 145)
                self.assertEqual(asset.read_bytes(), b"last validated map")
                self.assertFalse(anchor.exists())
            capture.write_text("1\t116000000\t39000000\t100\t200\n")
            with self.assertRaises(ValueError):
                refresh.publish(capture, query, asset, anchor, fix, 130, 145)
            self.assertEqual(asset.read_bytes(), b"last validated map")
            refresh.publish(capture, query, asset, anchor, fix, 100, 145)
            raw = asset.read_bytes()
            self.assertNotIn(b"116", raw)
            self.assertEqual(json.loads(raw)["fetchedAtMs"], 145)
            self.assertEqual(json.loads(raw)["roads"], [[[0.0, 0.0], [8.65, 22.26]]])
            self.assertEqual(json.loads(anchor.read_bytes())["sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(anchor.stat().st_mode & 0o777, 0o600)

    def test_lane_cache_requires_alignment_and_survives_empty_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            frame, asset = (Path(directory) / name for name in ("frame.json", "lanes.json"))
            origin = [116, 39]
            roads = [[[0, 0], [0, 11.13], [0, 22.26]]]
            references = [[[116, 39], [116, 39.0001], [116, 39.0002]]]
            lane = [[116.00002, 39], [116.00002, 39.0002]]
            frame.write_text(json.dumps({"roads": references, "lanes": [lane, lane[::-1]]}))
            refresh.publish_lanes(frame, asset, roads, origin, origin, 123)
            saved = asset.read_bytes()
            self.assertEqual(json.loads(saved), {"coordinateSpace": "gcj02", "fetchedAtMs": 123, "lanes": [lane]})
            frame.write_text(json.dumps({"roads": [[[116.003, lat] for _, lat in references[0]]],
                                         "lanes": [lane]}))
            refresh.publish_lanes(frame, asset, roads, origin, origin, 124)
            frame.unlink()
            refresh.publish_lanes(frame, asset, roads, origin, origin, 125)
            self.assertEqual(asset.read_bytes(), saved)


if __name__ == "__main__":
    unittest.main()
