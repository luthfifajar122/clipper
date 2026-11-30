import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from subtitles import (
    Segment,
    SubtitlesTimeout,
    SubtitlesUnavailable,
    transcribe,
    write_srt,
)


class _FakeSegment:
    def __init__(self, start, end, text):
        self.start = start
        self.end = end
        self.text = text


class _FakeModel:
    def __init__(self, segments, record=None):
        self._segments = segments
        self._record = record

    def transcribe(self, *args, **kwargs):
        if self._record is not None:
            self._record.update(kwargs)

        def _iter():
            for segment in self._segments:
                yield segment

        return _iter(), None


class SubtitleTests(unittest.TestCase):
    def test_write_srt_format(self):
        segments = [
            Segment(start=0.0, end=1.5, text="Halo dunia"),
            Segment(start=1.5, end=3.25, text="Baris kedua"),
        ]

        with TemporaryDirectory() as directory:
            path = Path(directory) / "out.srt"
            write_srt(segments, path)
            content = path.read_text(encoding="utf-8")

        self.assertIn("1\n00:00:00,000 --> 00:00:01,500\nHalo dunia", content)
        self.assertIn("2\n00:00:01,500 --> 00:00:03,250\nBaris kedua", content)

    def test_write_srt_rounds_milliseconds(self):
        segments = [Segment(start=0.0, end=1.9999, text="X")]

        with TemporaryDirectory() as directory:
            path = Path(directory) / "out.srt"
            write_srt(segments, path)
            content = path.read_text(encoding="utf-8")

        self.assertIn("00:00:02,000", content)

    def test_generate_raises_when_transcribe_unavailable(self):
        from subtitles import generate

        with patch(
            "subtitles.transcribe",
            side_effect=SubtitlesUnavailable("faster-whisper tidak tersedia"),
        ):
            with self.assertRaises(SubtitlesUnavailable):
                generate("/tmp/in.mp4", "/tmp/out.srt")

    def test_generate_raises_when_no_segments(self):
        from subtitles import generate

        with patch("subtitles.transcribe", return_value=[]):
            with self.assertRaises(SubtitlesUnavailable):
                generate("/tmp/in.mp4", "/tmp/out.srt")

    def test_transcribe_passes_beam_size_and_threads(self):
        record: dict = {}
        model = _FakeModel([_FakeSegment(0.0, 1.0, "hai")], record)

        with patch("subtitles._load_model", return_value=model):
            transcribe("/tmp/in.mp4", timeout=30)

        self.assertEqual(record.get("beam_size"), 1)
        self.assertIn("cpu_threads", record)

    def test_transcribe_timeout(self):
        model = _FakeModel([_FakeSegment(0.0, 1.0, "hai")])

        with patch("subtitles._load_model", return_value=model):
            with self.assertRaises(SubtitlesTimeout):
                transcribe("/tmp/in.mp4", timeout=0)


if __name__ == "__main__":
    unittest.main()