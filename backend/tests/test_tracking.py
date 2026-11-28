import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from clip_manager import CLIP_VIDEO_FILTER, ClipJob, ClipManager
from tracking.crop_plan import (
    CropKeyframe,
    CropPlan,
    build_crop_offset,
    build_video_filter,
    compute_layout,
    to_sendcmd,
)
from tracking.planner import (
    FaceBox,
    FaceSample,
    SpeechSegment,
    plan_crop,
)


class CropPlanTests(unittest.TestCase):
    def test_compute_layout_landscape(self):
        new_width, new_height, max_x, max_y = compute_layout(1920, 1080)

        self.assertEqual(new_height, 1920)
        self.assertGreaterEqual(new_width, 1080)
        self.assertEqual(max_y, 0)
        self.assertGreater(max_x, 0)

    def test_compute_layout_portrait_narrow(self):
        new_width, new_height, max_x, max_y = compute_layout(720, 1280)

        self.assertEqual(new_width, 1080)
        self.assertEqual(max_x, 0)
        self.assertGreaterEqual(max_y, 0)

    def test_build_crop_offset_centers_face(self):
        keyframe = CropKeyframe(time=0.0, cx=960, cy=540)
        offset_x, offset_y = build_crop_offset(keyframe, 1920, 1080)

        new_width, _, max_x, _ = compute_layout(1920, 1080)
        expected = (new_width - 1080) // 2

        self.assertAlmostEqual(offset_x, expected, delta=2)
        self.assertEqual(offset_y, 0)

    def test_build_crop_offset_clamps_edges(self):
        left = CropKeyframe(time=0.0, cx=0, cy=540)
        right = CropKeyframe(time=0.0, cx=100000, cy=540)

        left_x, _ = build_crop_offset(left, 1920, 1080)
        right_x, _ = build_crop_offset(right, 1920, 1080)
        _, _, max_x, _ = compute_layout(1920, 1080)

        self.assertEqual(left_x, 0)
        self.assertEqual(right_x, max_x)

    def test_to_sendcmd_writes_commands(self):
        plan = CropPlan(
            source_width=1920,
            source_height=1080,
            keyframes=[
                CropKeyframe(time=0.0, cx=400, cy=540),
                CropKeyframe(time=1.0, cx=1500, cy=540),
            ],
        )

        with TemporaryDirectory() as directory:
            path = Path(directory) / "cmds.txt"
            to_sendcmd(plan, path)

            content = path.read_text(encoding="utf-8")

        self.assertIn("crop x", content)
        self.assertIn("crop y", content)

    def test_build_video_filter_uses_scale_and_crop(self):
        plan = CropPlan(
            source_width=1920,
            source_height=1080,
            keyframes=[CropKeyframe(time=0.0, cx=960, cy=540)],
        )
        new_width, new_height, _, _ = compute_layout(1920, 1080)
        chain = build_video_filter(plan, Path("/tmp/cmds.txt"))

        self.assertIn(f"scale={new_width}:{new_height}", chain)
        self.assertIn("sendcmd=f=/tmp/cmds.txt", chain)
        self.assertIn("crop=1080:1920", chain)


class PlannerTests(unittest.TestCase):
    def _sample(self, time, faces):
        return FaceSample(time=time, faces=faces)

    def test_empty_samples_falls_back(self):
        plan = plan_crop([], [], 1920, 1080, 10.0)

        self.assertTrue(plan.fallback)
        self.assertFalse(plan.tracking)

    def test_single_face_is_tracked(self):
        samples = [
            self._sample(0.0, [FaceBox(cx=400, cy=540, width=100, height=100)]),
            self._sample(1.0, [FaceBox(cx=420, cy=540, width=100, height=100)]),
        ]
        plan = plan_crop(samples, [], 1920, 1080, 2.0)

        self.assertFalse(plan.fallback)
        self.assertTrue(plan.tracking)
        self.assertTrue(any(key.time == 0.0 for key in plan.keyframes))

    def test_active_speaker_switches_with_dwell(self):
        samples = []
        for index in range(10):
            time = index * 0.2
            if index < 5:
                left_mouth = 0.8 if index % 2 == 0 else 0.1
                right_mouth = 0.1
            else:
                left_mouth = 0.1
                right_mouth = 0.8 if index % 2 == 0 else 0.1
            samples.append(
                self._sample(
                    time,
                    [
                        FaceBox(cx=400, cy=540, width=100, height=100, mouth=left_mouth),
                        FaceBox(cx=1500, cy=540, width=100, height=100, mouth=right_mouth),
                    ],
                )
            )

        plan = plan_crop(
            samples,
            [SpeechSegment(start=0.0, end=5.0)],
            1920,
            1080,
            2.0,
            sample_fps=5.0,
            dwell_seconds=0.0,
        )

        xs = [key.cx for key in plan.keyframes]
        self.assertGreater(max(xs), 1000)
        self.assertLess(min(xs), 600)

    def test_duo_framing_centers_between_two_faces(self):
        samples = [
            self._sample(
                0.0,
                [
                    FaceBox(cx=700, cy=540, width=100, height=100, mouth=0.9),
                    FaceBox(cx=1100, cy=540, width=100, height=100, mouth=0.1),
                ],
            ),
            self._sample(
                1.0,
                [
                    FaceBox(cx=700, cy=540, width=100, height=100, mouth=0.9),
                    FaceBox(cx=1100, cy=540, width=100, height=100, mouth=0.1),
                ],
            ),
        ]

        plan = plan_crop(samples, [], 1920, 1080, 2.0)

        first_x = plan.keyframes[0].cx
        self.assertAlmostEqual(first_x, 900, delta=60)

    def test_smoothing_limits_movement(self):
        samples = [
            self._sample(0.0, [FaceBox(cx=200, cy=540, width=100, height=100)]),
            self._sample(0.2, [FaceBox(cx=1800, cy=540, width=100, height=100)]),
        ]

        plan = plan_crop(
            samples, [], 1920, 1080, 1.0, sample_fps=5.0, max_speed=500.0
        )

        xs = [key.cx for key in plan.keyframes]
        for previous, current in zip(xs, xs[1:]):
            self.assertLessEqual(abs(current - previous), 500.0 * 0.2 + 1.0)


class ClipManagerTrackingTests(unittest.TestCase):
    def _manager(self, directory: Path) -> ClipManager:
        return ClipManager(storage_dir=directory, max_workers=1)

    def test_prepare_filter_falls_back_when_tracking_disabled(self):
        with TemporaryDirectory() as directory:
            manager = self._manager(Path(directory))

            try:
                job = ClipJob(
                    clip_id="a",
                    source_job_id="s",
                    mode="manual",
                    start_seconds=0,
                    end_seconds=5,
                    tracking=False,
                )
                chain = manager._prepare_video_filter(job, Path(directory))
            finally:
                manager.shutdown()

            self.assertEqual(chain, CLIP_VIDEO_FILTER)

    def test_prepare_filter_falls_back_on_tracking_error(self):
        with TemporaryDirectory() as directory:
            manager = self._manager(Path(directory))

            try:
                job = ClipJob(
                    clip_id="b",
                    source_job_id="s",
                    mode="manual",
                    start_seconds=0,
                    end_seconds=5,
                    source_file_path=Path("/tmp/source.mp4"),
                    tracking=True,
                )

                with patch(
                    "clip_manager.analyze_speaker_tracking",
                    side_effect=RuntimeError("boom"),
                ):
                    chain = manager._prepare_video_filter(job, Path(directory))
            finally:
                manager.shutdown()

            self.assertEqual(chain, CLIP_VIDEO_FILTER)
            self.assertTrue(job.tracking_fallback)

    def test_prepare_filter_uses_dynamic_when_plan_available(self):
        with TemporaryDirectory() as directory:
            manager = self._manager(Path(directory))

            try:
                job = ClipJob(
                    clip_id="c",
                    source_job_id="s",
                    mode="manual",
                    start_seconds=0,
                    end_seconds=5,
                    source_file_path=Path("/tmp/source.mp4"),
                    tracking=True,
                )

                plan = CropPlan(
                    source_width=1920,
                    source_height=1080,
                    keyframes=[CropKeyframe(time=0.0, cx=960, cy=540)],
                    tracking=True,
                    fallback=False,
                )

                with patch(
                    "clip_manager.analyze_speaker_tracking",
                    return_value=plan,
                ):
                    chain = manager._prepare_video_filter(job, Path(directory))
            finally:
                manager.shutdown()

            self.assertIn("sendcmd", chain)
            self.assertIn("crop=1080:1920", chain)
            self.assertFalse(job.tracking_fallback)


class FramingTests(unittest.TestCase):
    def _manager(self, directory: Path) -> ClipManager:
        return ClipManager(storage_dir=directory, max_workers=1)

    def test_framing_segments_like_manual(self):
        from schemas import ClipRequest

        with TemporaryDirectory() as directory:
            manager = self._manager(Path(directory))

            try:
                segments = manager._plan_segments(
                    ClipRequest(
                        job_id="s",
                        mode="framing",
                        start_seconds=2,
                        end_seconds=8,
                    ),
                    20.0,
                )
            finally:
                manager.shutdown()

            self.assertEqual(segments, [(2.0, 8.0)])

    def test_framing_crop_offsets_normalized(self):
        with TemporaryDirectory() as directory:
            manager = self._manager(Path(directory))

            try:
                job = ClipJob(
                    clip_id="f",
                    source_job_id="s",
                    mode="framing",
                    start_seconds=0,
                    end_seconds=5,
                    source_file_path=Path("/tmp/source.mp4"),
                    crop_cx=0.2,
                    crop_cy=0.5,
                )

                with patch.object(
                    ClipManager, "_probe_dimensions", return_value=(1920, 1080)
                ):
                    chain = manager._prepare_video_filter(job, Path(directory))
            finally:
                manager.shutdown()

            self.assertIn("sendcmd", chain)
            self.assertFalse(job.tracking_fallback)
            sendcmd = Path(directory) / "crop_sendcmd.txt"
            self.assertTrue(sendcmd.exists())

    def test_framing_falls_back_when_probe_fails(self):
        with TemporaryDirectory() as directory:
            manager = self._manager(Path(directory))

            try:
                job = ClipJob(
                    clip_id="f2",
                    source_job_id="s",
                    mode="framing",
                    start_seconds=0,
                    end_seconds=5,
                    source_file_path=Path("/tmp/source.mp4"),
                    crop_cx=0.5,
                    crop_cy=0.5,
                )

                with patch.object(
                    ClipManager,
                    "_probe_dimensions",
                    side_effect=RuntimeError("no ffprobe"),
                ):
                    chain = manager._prepare_video_filter(job, Path(directory))
            finally:
                manager.shutdown()

            self.assertEqual(chain, CLIP_VIDEO_FILTER)
            self.assertTrue(job.tracking_fallback)

    def test_invalid_crop_position_rejected(self):
        from config import settings
        from schemas import ClipRequest

        with TemporaryDirectory() as directory:
            root = Path(directory)
            source_path = root / "source.mp4"
            source_path.write_bytes(b"source")
            manager = self._manager(root / "clips")
            original = settings.storage_dir
            settings.storage_dir = root

            try:
                with self.assertRaises(Exception):
                    manager.start_clips(
                        ClipRequest(
                            job_id="s",
                            mode="framing",
                            start_seconds=0,
                            end_seconds=5,
                            crop_cx=1.5,
                        ),
                        {
                            "source_job_id": "s",
                            "file_path": source_path,
                            "duration": 20.0,
                            "title": "t",
                            "video_id": "v",
                        },
                    )
            finally:
                settings.storage_dir = original
                manager.shutdown()


class EditModeTests(unittest.TestCase):
    def _manager(self, directory: Path) -> ClipManager:
        return ClipManager(storage_dir=directory, max_workers=1)

    def _request(self, segments):
        from schemas import ClipRequest, EditSegment

        return ClipRequest(
            job_id="s",
            mode="edit",
            segments=[EditSegment(**segment) for segment in segments],
        )

    def test_edit_overall_range(self):
        with TemporaryDirectory() as directory:
            manager = self._manager(Path(directory))

            try:
                segments = manager._plan_segments(
                    self._request(
                        [
                            {"start_seconds": 10, "end_seconds": 20},
                            {"start_seconds": 30, "end_seconds": 45},
                        ]
                    ),
                    60.0,
                )
            finally:
                manager.shutdown()

            self.assertEqual(segments, [(10.0, 45.0)])

    def test_edit_preserves_order_and_validates(self):
        with TemporaryDirectory() as directory:
            manager = self._manager(Path(directory))

            try:
                validated = manager._validate_edit_segments(
                    self._request(
                        [
                            {"start_seconds": 5, "end_seconds": 10, "crop_cx": 0.2},
                            {"start_seconds": 20, "end_seconds": 25, "crop_cx": 0.8},
                        ]
                    ),
                    60.0,
                )
            finally:
                manager.shutdown()

            self.assertEqual(len(validated), 2)
            self.assertAlmostEqual(validated[0].crop_cx, 0.2)
            self.assertAlmostEqual(validated[1].crop_cx, 0.8)

    def test_edit_rejects_overlap(self):
        from clip_manager import ClipValidationError

        with TemporaryDirectory() as directory:
            manager = self._manager(Path(directory))

            try:
                with self.assertRaises(ClipValidationError):
                    manager._validate_edit_segments(
                        self._request(
                            [
                                {"start_seconds": 0, "end_seconds": 10},
                                {"start_seconds": 5, "end_seconds": 15},
                            ]
                        ),
                        60.0,
                    )
            finally:
                manager.shutdown()

    def test_edit_rejects_empty(self):
        from clip_manager import ClipValidationError

        with TemporaryDirectory() as directory:
            manager = self._manager(Path(directory))

            try:
                with self.assertRaises(ClipValidationError):
                    manager._validate_edit_segments(
                        self._request([]), 60.0
                    )
            finally:
                manager.shutdown()

    def test_edit_crop_offset_clamped(self):
        from schemas import EditSegment

        new_width, new_height, max_x, max_y = compute_layout(1920, 1080)
        segment = EditSegment(
            start_seconds=0, end_seconds=5, crop_cx=0.0, crop_cy=0.0
        )
        offset_x, offset_y = ClipManager._segment_crop_offset(
            segment, 1920, 1080, new_width, new_height, max_x, max_y
        )
        self.assertEqual(offset_x, 0)
        self.assertEqual(offset_y, 0)

        segment_right = EditSegment(
            start_seconds=0, end_seconds=5, crop_cx=1.0, crop_cy=1.0
        )
        offset_x, offset_y = ClipManager._segment_crop_offset(
            segment_right, 1920, 1080, new_width, new_height, max_x, max_y
        )
        self.assertEqual(offset_x, max_x)


if __name__ == "__main__":
    unittest.main()