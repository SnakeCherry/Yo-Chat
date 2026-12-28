import sys
from unittest.mock import patch

import pytest

from freefall.assistant.vision_worker import VisionWorker


def test_reuse_recovery_and_timeout():
    import subprocess
    real = subprocess.Popen
    program = """
import sys, time
for line in sys.stdin:
    if line.startswith('0 '):
        break
    if line.startswith('1 '):
        time.sleep(30)
    print('{"lines":[]}', flush=True)
"""
    def launch(args, **kwargs):
        return real([args[0], "-c", program], **kwargs)

    worker = VisionWorker()
    def read(width):
        return worker.read(sys.executable, b'image', width, 100, .15 if width == 1 else 3)

    try:
        with patch.object(subprocess, "Popen", side_effect=launch) as launches:
            assert read(20) == read(21) == {"lines": []}
            assert launches.call_count == 1
            with pytest.raises(ValueError):
                read(0)
            assert worker.process is None
            assert read(22)["lines"] == []
            with pytest.raises(TimeoutError):
                read(1)
            assert worker.process is None
            assert read(23)["lines"] == []
            assert launches.call_count == 3
    finally:
        worker.close()
