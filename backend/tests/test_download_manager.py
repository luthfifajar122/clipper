import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException

from config import settings
from download_manager import (
    DownloadCancelled,
    DownloadJob,
    DownloadManager,
    FileNotFoundForJobError,
    JobNotReadyError,
    JobNotFoundError,
)


class DownloadManagerTests(unittest.TestCase):
    def _create_manager(self, storage_dir: Path) -> DownloadManager:
        return DownloadManager(storage_dir=storage_dir, max_workers=1)

    def test_start_download_rejects_invalid_url(self):
        with TemporaryDirectory() as temporary_directory:
            manager = self._create_manager(Path(temporary_directory))

            try:
                with self.assertRaises(HTTPException):
                    manager.start_download("https://example.com/video")
            finally:
                manager.shutdown()

    def test_validate_info_allows_video_longer_than_ten_minutes(self):
        with TemporaryDirectory() as temporary_directory:
            manager = self._create_manager(Path(temporary_directory))
            job = DownloadJob(
                job_id="long-job",
                url="https://youtu.be/dQw4w9WgXcQ",
                video_id="dQw4w9WgXcQ",
                status="validating",
            )

            try:
                manager._validate_info(
                    job,
                    {
                        "duration": 3600,
                        "title": "Long Video",
                        "id": "dQw4w9WgXcQ",
                    },
                )
            finally:
                manager.shutdown()

            self.assertEqual(job.duration, 3600.0)

    def test_cleanup_keeps_active_jobs_and_removes_expired_jobs(self):
        with TemporaryDirectory() as temporary_directory:
            storage_dir = Path(temporary_directory)
            manager = self._create_manager(storage_dir)
            old_time = datetime.now(timezone.utc) - timedelta(hours=2)

            active_dir = storage_dir / "active-job"
            active_dir.mkdir()
            (active_dir / "video.part").write_bytes(b"active")

            completed_dir = storage_dir / "completed-job"
            completed_dir.mkdir()
            completed_file = completed_dir / "video.mp4"
            completed_file.write_bytes(b"completed")

            active_job = DownloadJob(
                job_id="active-job",
                url="https://youtu.be/dQw4w9WgXcQ",
                video_id="dQw4w9WgXcQ",
                status="downloading",
                updated_at=old_time,
            )
            completed_job = DownloadJob(
                job_id="completed-job",
                url="https://youtu.be/dQw4w9WgXcQ",
                video_id="dQw4w9WgXcQ",
                status="completed",
                filename="video.mp4",
                file_path=completed_file,
                updated_at=old_time,
            )

            with manager._lock:
                manager._jobs["active-job"] = active_job
                manager._jobs["completed-job"] = completed_job
                manager._active_video_ids["dQw4w9WgXcQ"] = "active-job"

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
                self.assertIn("active-job", manager._jobs)
                self.assertNotIn("completed-job", manager._jobs)

    def test_delete_completed_job_removes_file_and_registry_entry(self):
        with TemporaryDirectory() as temporary_directory:
            storage_dir = Path(temporary_directory)
            manager = self._create_manager(storage_dir)
            job_dir = storage_dir / "completed-job"
            job_dir.mkdir()
            file_path = job_dir / "video.mp4"
            file_path.write_bytes(b"completed")

            job = DownloadJob(
                job_id="completed-job",
                url="https://youtu.be/dQw4w9WgXcQ",
                video_id="dQw4w9WgXcQ",
                status="completed",
                filename="video.mp4",
                file_path=file_path,
            )

            with manager._lock:
                manager._jobs[job.job_id] = job

            try:
                outcome, payload = manager.delete_job(job.job_id)
            finally:
                manager.shutdown()

            self.assertEqual(outcome, "deleted")
            self.assertIsNone(payload)
            self.assertFalse(job_dir.exists())

            with manager._lock:
                self.assertNotIn(job.job_id, manager._jobs)

    def test_get_file_rejects_unknown_and_not_ready_jobs(self):
        with TemporaryDirectory() as temporary_directory:
            storage_dir = Path(temporary_directory)
            manager = self._create_manager(storage_dir)

            try:
                with self.assertRaises(JobNotFoundError):
                    manager.get_file("unknown")

                job = DownloadJob(
                    job_id="queued-job",
                    url="https://youtu.be/dQw4w9WgXcQ",
                    video_id="dQw4w9WgXcQ",
                    status="queued",
                )

                with manager._lock:
                    manager._jobs[job.job_id] = job

                with self.assertRaises(JobNotReadyError):
                    manager.get_file(job.job_id)
            finally:
                manager.shutdown()

    def test_get_file_rejects_path_outside_storage(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            storage_dir = root / "storage"
            manager = self._create_manager(storage_dir)
            outside_file = root / "outside.mp4"
            outside_file.write_bytes(b"outside")

            job = DownloadJob(
                job_id="completed-job",
                url="https://youtu.be/dQw4w9WgXcQ",
                video_id="dQw4w9WgXcQ",
                status="completed",
                filename="outside.mp4",
                file_path=outside_file,
            )

            with manager._lock:
                manager._jobs[job.job_id] = job

            try:
                with self.assertRaises(FileNotFoundForJobError):
                    manager.get_file(job.job_id)
            finally:
                manager.shutdown()

    def test_progress_hook_raises_when_cancelled(self):
        with TemporaryDirectory() as temporary_directory:
            manager = self._create_manager(Path(temporary_directory))
            job = DownloadJob(
                job_id="active-job",
                url="https://youtu.be/dQw4w9WgXcQ",
                video_id="dQw4w9WgXcQ",
                status="downloading",
            )
            job.cancel_event.set()

            try:
                with self.assertRaises(DownloadCancelled):
                    manager._progress_hook(
                        job,
                        {
                            "status": "downloading",
                            "downloaded_bytes": 1,
                            "total_bytes": 10,
                        },
                    )
            finally:
                manager.shutdown()

    def test_progress_hook_allows_large_files(self):
        with TemporaryDirectory() as temporary_directory:
            manager = self._create_manager(Path(temporary_directory))
            job = DownloadJob(
                job_id="active-job",
                url="https://youtu.be/dQw4w9WgXcQ",
                video_id="dQw4w9WgXcQ",
                status="downloading",
            )
            large_size = 10**12

            try:
                manager._progress_hook(
                    job,
                    {
                        "status": "downloading",
                        "downloaded_bytes": large_size,
                        "total_bytes": large_size,
                    },
                )
            finally:
                manager.shutdown()

            self.assertEqual(job.status, "downloading")
            self.assertEqual(job.downloaded_bytes, large_size)
            self.assertEqual(job.total_bytes, large_size)
            self.assertEqual(job.error_code, None)


if __name__ == "__main__":
    unittest.main()
