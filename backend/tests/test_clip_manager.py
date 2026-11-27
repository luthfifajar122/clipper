import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from clip_manager import (
    CLIP_HEIGHT,
    CLIP_VIDEO_FILTER,
    CLIP_WIDTH,
    ClipFileNotFoundError,
    ClipJob,
    ClipManager,
    ClipNotReadyError,
    ClipNotFoundError,
    ClipValidationError,
)
from config import settings
from schemas import ClipRequest


class ClipManagerTests(unittest.TestCase):
    def test_clip_output_is_vertical_1080x1920_h264(self):
        self.assertEqual((CLIP_WIDTH, CLIP_HEIGHT), (1080, 1920))
        self.assertIn(
            "scale=1080:1920:force_original_aspect_ratio=increase",
            CLIP_VIDEO_FILTER,
        )
        self.assertIn("crop=1080:1920", CLIP_VIDEO_FILTER)
        self.assertIn("setsar=1", CLIP_VIDEO_FILTER)

    def _create_manager(self, storage_dir: Path) -> ClipManager:
        return ClipManager(storage_dir=storage_dir, max_workers=1)

    def test_manual_segments(self):
        with TemporaryDirectory() as temporary_directory:
            manager = self._create_manager(Path(temporary_directory))

            try:
                segments = manager._plan_segments(
                    ClipRequest(
                        job_id="source",
                        mode="manual",
                        start_seconds=5,
                        end_seconds=10,
                    ),
                    19.0,
                )
            finally:
                manager.shutdown()

            self.assertEqual(segments, [(5.0, 10.0)])

    def test_manual_allows_clip_longer_than_ten_minutes(self):
        with TemporaryDirectory() as temporary_directory:
            manager = self._create_manager(Path(temporary_directory))

            try:
                segments = manager._plan_segments(
                    ClipRequest(
                        job_id="source",
                        mode="manual",
                        start_seconds=0,
                        end_seconds=1200,
                    ),
                    1800.0,
                )
            finally:
                manager.shutdown()

            self.assertEqual(segments, [(0.0, 1200.0)])

    def test_manual_rejects_invalid_ranges(self):
        with TemporaryDirectory() as temporary_directory:
            manager = self._create_manager(Path(temporary_directory))

            invalid_requests = [
                ClipRequest(job_id="source", mode="manual"),
                ClipRequest(
                    job_id="source",
                    mode="manual",
                    start_seconds=10,
                    end_seconds=5,
                ),
                ClipRequest(
                    job_id="source",
                    mode="manual",
                    start_seconds=0,
                    end_seconds=20,
                ),
                ClipRequest(
                    job_id="source",
                    mode="manual",
                    start_seconds=-1,
                    end_seconds=5,
                ),
            ]

            try:
                for request in invalid_requests:
                    with self.assertRaises(ClipValidationError):
                        manager._plan_segments(request, 19.0)
            finally:
                manager.shutdown()

    def test_auto_split_segments(self):
        with TemporaryDirectory() as temporary_directory:
            manager = self._create_manager(Path(temporary_directory))

            try:
                segments = manager._plan_segments(
                    ClipRequest(
                        job_id="source",
                        mode="auto",
                        split_seconds=5,
                    ),
                    19.0,
                )
            finally:
                manager.shutdown()

            self.assertEqual(
                segments,
                [(0.0, 5.0), (5.0, 10.0), (10.0, 15.0), (15.0, 19.0)],
            )

    def test_auto_split_allows_many_clips(self):
        with TemporaryDirectory() as temporary_directory:
            manager = self._create_manager(Path(temporary_directory))

            try:
                segments = manager._plan_segments(
                    ClipRequest(
                        job_id="source",
                        mode="auto",
                        split_seconds=1,
                    ),
                    600.0,
                )
            finally:
                manager.shutdown()

            self.assertEqual(len(segments), 600)
            self.assertEqual(segments[0], (0.0, 1.0))
            self.assertEqual(segments[-1], (599.0, 600.0))

    def test_start_clips_creates_jobs(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            storage_dir = root / "clips"
            source_path = root / "source.mp4"
            source_path.write_bytes(b"source")
            manager = self._create_manager(storage_dir)
            original_storage_dir = settings.storage_dir
            settings.storage_dir = root

            try:
                with patch.object(manager, "_run_clip", lambda clip_id: None):
                    jobs = manager.start_clips(
                        ClipRequest(
                            job_id="source",
                            mode="auto",
                            split_seconds=5,
                        ),
                        {
                            "source_job_id": "source",
                            "file_path": source_path,
                            "duration": 19.0,
                            "title": "Test Video",
                            "video_id": "test",
                        },
                    )
            finally:
                settings.storage_dir = original_storage_dir
                manager.shutdown()

            self.assertEqual(len(jobs), 4)
            self.assertTrue(
                all(job["status"] == "queued" for job in jobs)
            )

    def test_start_clips_allows_more_than_twenty_clips(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            storage_dir = root / "clips"
            source_path = root / "source.mp4"
            source_path.write_bytes(b"source")
            manager = self._create_manager(storage_dir)
            original_storage_dir = settings.storage_dir
            settings.storage_dir = root

            try:
                with patch.object(manager, "_run_clip", lambda clip_id: None):
                    jobs = manager.start_clips(
                        ClipRequest(
                            job_id="source",
                            mode="auto",
                            split_seconds=1,
                        ),
                        {
                            "source_job_id": "source",
                            "file_path": source_path,
                            "duration": 25.0,
                            "title": "Test Video",
                            "video_id": "test",
                        },
                    )
            finally:
                settings.storage_dir = original_storage_dir
                manager.shutdown()

            self.assertEqual(len(jobs), 25)
            self.assertTrue(
                all(job["status"] == "queued" for job in jobs)
            )

    def test_get_file_rejects_unknown_and_not_ready_jobs(self):
        with TemporaryDirectory() as temporary_directory:
            manager = self._create_manager(Path(temporary_directory))

            try:
                with self.assertRaises(ClipNotFoundError):
                    manager.get_file("unknown")

                job = ClipJob(
                    clip_id="queued-clip",
                    source_job_id="source",
                    mode="manual",
                    start_seconds=0,
                    end_seconds=5,
                    status="queued",
                )

                with manager._lock:
                    manager._jobs[job.clip_id] = job

                with self.assertRaises(ClipNotReadyError):
                    manager.get_file(job.clip_id)
            finally:
                manager.shutdown()

    def test_get_file_rejects_path_outside_storage(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            storage_dir = root / "clips"
            manager = self._create_manager(storage_dir)
            outside_file = root / "outside.mp4"
            outside_file.write_bytes(b"outside")

            job = ClipJob(
                clip_id="completed-clip",
                source_job_id="source",
                mode="manual",
                start_seconds=0,
                end_seconds=5,
                status="completed",
                filename="outside.mp4",
                file_path=outside_file,
            )

            with manager._lock:
                manager._jobs[job.clip_id] = job

            try:
                with self.assertRaises(ClipFileNotFoundError):
                    manager.get_file(job.clip_id)
            finally:
                manager.shutdown()

    def test_delete_completed_clip_removes_file_and_registry_entry(self):
        with TemporaryDirectory() as temporary_directory:
            storage_dir = Path(temporary_directory)
            manager = self._create_manager(storage_dir)
            clip_dir = storage_dir / "completed-clip"
            clip_dir.mkdir()
            file_path = clip_dir / "clip.mp4"
            file_path.write_bytes(b"completed")

            job = ClipJob(
                clip_id="completed-clip",
                source_job_id="source",
                mode="manual",
                start_seconds=0,
                end_seconds=5,
                status="completed",
                filename="clip.mp4",
                file_path=file_path,
            )

            with manager._lock:
                manager._jobs[job.clip_id] = job

            try:
                outcome, payload = manager.delete_clip(job.clip_id)
            finally:
                manager.shutdown()

            self.assertEqual(outcome, "deleted")
            self.assertIsNone(payload)
            self.assertFalse(clip_dir.exists())

            with manager._lock:
                self.assertNotIn(job.clip_id, manager._jobs)

    def test_cleanup_keeps_active_jobs_and_removes_expired_jobs(self):
        with TemporaryDirectory() as temporary_directory:
            storage_dir = Path(temporary_directory)
            manager = self._create_manager(storage_dir)
            old_time = datetime.now(timezone.utc) - timedelta(hours=2)

            active_dir = storage_dir / "active-clip"
            active_dir.mkdir()
            (active_dir / "clip.mp4").write_bytes(b"active")

            completed_dir = storage_dir / "completed-clip"
            completed_dir.mkdir()
            completed_file = completed_dir / "clip.mp4"
            completed_file.write_bytes(b"completed")

            active_job = ClipJob(
                clip_id="active-clip",
                source_job_id="source",
                mode="manual",
                start_seconds=0,
                end_seconds=5,
                status="processing",
                updated_at=old_time,
            )
            completed_job = ClipJob(
                clip_id="completed-clip",
                source_job_id="source",
                mode="manual",
                start_seconds=0,
                end_seconds=5,
                status="completed",
                filename="clip.mp4",
                file_path=completed_file,
                updated_at=old_time,
            )

            with manager._lock:
                manager._jobs["active-clip"] = active_job
                manager._jobs["completed-clip"] = completed_job

            original_retention = settings.retention_hours
            settings.retention_hours = 1

            try:
                manager.cleanup_expired()
            finally:
                settings.retention_hours = original_retention
                manager.shutdown()

            self.assertTrue(active_dir.exists())
            self.assertFalse(completed_dir.exists())

            with manager._lock:
                self.assertIn("active-clip", manager._jobs)
                self.assertNotIn("completed-clip", manager._jobs)


if __name__ == "__main__":
    unittest.main()