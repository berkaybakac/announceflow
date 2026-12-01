"""Exercise the receiver wrapper-process lifecycle without sending audio."""
import errno
import os
import re
import shutil
import signal
import socket
import subprocess
from functools import partial

import pytest

from stream_manager import StreamManager


def _missing_prerequisite(reason: str) -> None:
    if os.environ.get("ANNOUNCEFLOW_REQUIRE_RECEIVER_TESTS") == "1":
        pytest.fail(reason, pytrace=False)
    pytest.skip(reason)


def _get_free_udp_port() -> int:
    """Check bind permission and find adjacent audio and health ports."""
    try:
        for _ in range(10):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as audio:
                audio.bind(("0.0.0.0", 0))
                port = audio.getsockname()[1]
                if port == 65535:
                    continue
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as health:
                    try:
                        health.bind(("0.0.0.0", port + 1))
                    except OSError as exc:
                        if exc.errno != errno.EADDRINUSE:
                            raise
                    else:
                        return port
    except PermissionError:
        _missing_prerequisite("Receiver integration requires permission to bind IPv4 UDP ports")
    pytest.fail("Could not allocate adjacent UDP audio and health ports", pytrace=False)


@pytest.fixture
def receiver_port(monkeypatch):
    port = _get_free_udp_port()
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        _missing_prerequisite("Receiver integration requires ffmpeg on PATH")

    protocols = subprocess.check_output([ffmpeg, "-hide_banner", "-protocols"], text=True, timeout=10)
    if "udp" not in protocols.partition("Output:")[0].split():
        _missing_prerequisite("Receiver integration requires FFmpeg UDP input support")

    devices = subprocess.check_output([ffmpeg, "-hide_banner", "-devices"], text=True, timeout=10)
    if not re.search(r"^\s*[D. ]E\s+alsa\s", devices, re.MULTILINE):
        _missing_prerequisite("Receiver integration requires FFmpeg ALSA output support")

    # The ALSA null PCM is available on headless Linux without a sound card.
    probe = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", "44100",
         "-ac", "1", "-i", "pipe:0", "-f", "alsa", "null"],
        input=b"\0" * 882, capture_output=True, timeout=10,
    )
    assert probe.returncode == 0, probe.stderr.decode(errors="replace")
    monkeypatch.setenv("ANNOUNCEFLOW_ALSA_DEVICE", "null")
    return port


class TestStreamManagerIntegration:
    def test_start_stop_lifecycle(self, receiver_port):
        mgr = StreamManager(port=receiver_port)
        try:
            assert not mgr.is_alive()

            assert mgr.start_receiver() is True
            assert mgr.is_alive() is True

            # Idempotent start
            assert mgr.start_receiver() is True

            assert mgr.stop_receiver() is True
            assert not mgr.is_alive()

            # Idempotent stop
            assert mgr.stop_receiver() is True
        finally:
            mgr.stop_receiver()

    def test_is_alive_detects_dead_process(self, receiver_port, monkeypatch):
        mgr = StreamManager(port=receiver_port)
        # Kill the wrapper and its FFmpeg child together to avoid orphaning FFmpeg.
        monkeypatch.setattr(subprocess, "Popen", partial(subprocess.Popen, start_new_session=True))
        try:
            assert mgr.start_receiver() is True
            assert mgr.is_alive()

            process = mgr._process
            assert process is not None
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)

            assert not mgr.is_alive()
        finally:
            mgr.stop_receiver()
