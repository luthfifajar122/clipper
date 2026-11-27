import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException

from validation import (
    extract_youtube_video_id,
    is_path_within,
    sanitize_filename,
    validate_youtube_url,
)


class ValidationTests(unittest.TestCase):
    def test_valid_youtube_urls(self):
        urls = [
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ",
            "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ",
        ]

        for url in urls:
            self.assertEqual(validate_youtube_url(f" {url} "), url)

    def test_invalid_youtube_urls(self):
        urls = [
            "http://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://example.com/watch?v=dQw4w9WgXcQ",
        ]

        for url in urls:
            with self.assertRaises(HTTPException) as context:
                validate_youtube_url(url)

            self.assertEqual(context.exception.status_code, 400)
            self.assertEqual(
                context.exception.detail,
                "Masukkan link YouTube HTTPS yang valid.",
            )

    def test_extract_video_id(self):
        cases = {
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ": "dQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ": "dQw4w9WgXcQ",
            "https://www.youtube.com/shorts/dQw4w9WgXcQ": "dQw4w9WgXcQ",
            "https://www.youtube.com/embed/dQw4w9WgXcQ": "dQw4w9WgXcQ",
            "https://www.youtube.com/live/dQw4w9WgXcQ": "dQw4w9WgXcQ",
        }

        for url, expected in cases.items():
            self.assertEqual(extract_youtube_video_id(url), expected)

    def test_extract_video_id_rejects_invalid_url(self):
        urls = [
            "https://www.youtube.com/watch?v=short",
            "https://www.youtube.com/",
        ]

        for url in urls:
            with self.assertRaises(HTTPException) as context:
                extract_youtube_video_id(url)

            self.assertEqual(context.exception.status_code, 400)
            self.assertEqual(
                context.exception.detail,
                "Link YouTube tidak valid.",
            )

    def test_sanitize_filename_removes_path_traversal(self):
        filename = sanitize_filename("../../etc/passwd", "dQw4w9WgXcQ", ".mp4")

        self.assertEqual(filename, "etc_passwd.mp4")
        self.assertNotIn("/", filename)
        self.assertNotIn("..", filename)

    def test_sanitize_filename_handles_unicode_and_empty_title(self):
        self.assertEqual(
            sanitize_filename("Video Cantik \u2764", "abc123", "webm"),
            "Video Cantik.webm",
        )
        self.assertEqual(
            sanitize_filename(None, "dQw4w9WgXcQ", "mp4"),
            "video-dQw4w9WgXcQ.mp4",
        )

    def test_sanitize_filename_limits_length(self):
        filename = sanitize_filename("a" * 300, "dQw4w9WgXcQ", "mp4")

        self.assertLessEqual(len(filename), 104)
        self.assertTrue(filename.endswith(".mp4"))

    def test_is_path_within(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            inside = root / "job" / "video.mp4"
            outside = root.parent / "outside.mp4"

            self.assertTrue(is_path_within(inside, root))
            self.assertFalse(is_path_within(outside, root))


if __name__ == "__main__":
    unittest.main()
