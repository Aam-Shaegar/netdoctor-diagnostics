from pathlib import Path

import pytest

from tests.budget import Progress, measure


def test_complete_elapsed_hour_is_independent_of_the_local_ring():
    meter = Progress()
    for _ in range(120):
        meter.accept(b"HTTP/1.1 204 No Content\r")
        meter.accept(b"\nX-ND-Alpha: up\r\n\r\n")
    assert meter.successes == 120 and meter.first is not None
    assert meter.pending == b""


def test_counter_ignores_failed_or_truncated_headers():
    meter = Progress()
    meter.accept(b"HTTP/1.1 503 Service Unavailable\r\n\r\nHTTP/1.1 20")
    assert meter.successes == 0 and meter.first is None
    meter.accept(b"4 No Content\r\n\r\nHTTP/1.1 204 No Content\r\n\r\n")
    assert meter.successes == 2


@pytest.mark.parametrize("seconds", [-1, 0, 29, 86401])
def test_bad_duration_cannot_launch_a_client(seconds):
    with pytest.raises(ValueError, match="Длительность"):
        measure(Path("unused"), seconds, (8711, 8712))


@pytest.mark.parametrize("ports", [(8711, 8711), (1023, 8712), (18711, 8712), (8711, 65536)])
def test_bad_ports_fail_before_launch(ports):
    with pytest.raises(ValueError, match="четыре"):
        measure(Path("unused"), 30, ports)
