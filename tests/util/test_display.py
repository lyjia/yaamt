"""Tests for the human-readable display helpers in util.display."""
import pytest

from util.display import human_readable_duration, NOT_AVAILABLE


class TestHumanReadableDuration:

    @pytest.mark.parametrize("seconds, expected", [
        (0, "00:00:00"),
        (0.0, "00:00:00"),
        (42, "00:00:42"),
        (1.256, "00:00:01"),
        (342.75, "00:05:42"),
        (59.999, "00:00:59"),
        (3600, "01:00:00"),
        (3725.5, "01:02:05"),
        (360000, "100:00:00"),
    ])
    def test_formats_clock_readout(self, seconds: float, expected: str) -> None:
        assert human_readable_duration(seconds) == expected

    @pytest.mark.parametrize("seconds", [None, -1, -0.001])
    def test_missing_or_negative_is_not_available(self, seconds: float | None) -> None:
        assert human_readable_duration(seconds) == NOT_AVAILABLE
