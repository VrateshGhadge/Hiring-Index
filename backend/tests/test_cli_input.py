import errno
import os
import select
import subprocess
import sys
from pathlib import Path
from time import monotonic

import pytest

BACKEND = Path(__file__).resolve().parents[1]
COMMAND = [sys.executable, "-m", "app.cli", "Engineer, Texas", "--fake-llm"]


@pytest.mark.skipif(os.name != "posix", reason="POSIX pseudo-terminal regression")
def test_questions_wait_for_fresh_terminal_input():
    import pty

    master, slave = pty.openpty()
    start_read, start_write = os.pipe()
    # Hold the child until the terminal has queued two Enter presses, as during model work.
    launcher = (
        "import os, runpy, sys; "
        "os.read(int(sys.argv.pop(1)), 1); "
        "runpy.run_module('app.cli', run_name='__main__')"
    )
    with subprocess.Popen(
        [sys.executable, "-c", launcher, str(start_read), *COMMAND[3:]],
        cwd=BACKEND,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        pass_fds=(start_read,),
    ) as process:
        os.close(slave)
        os.close(start_read)
        output = bytearray()

        def read_until(expected: bytes) -> None:
            deadline = monotonic() + 8
            while expected not in output:
                remaining = deadline - monotonic()
                if remaining <= 0 or not select.select([master], [], [], remaining)[0]:
                    pytest.fail(f"Timed out waiting for {expected!r}: {output!r}")
                try:
                    chunk = os.read(master, 8192)
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    pytest.fail(f"Terminal closed while waiting for {expected!r}: {output!r}")
                if not chunk:
                    pytest.fail(f"Terminal reached EOF while waiting for {expected!r}: {output!r}")
                output.extend(chunk)

        try:
            os.write(master, b"\n\n")
            os.write(start_write, b"x")
            read_until(b"Option, custom answer, or Enter to skip: ")
            assert b"Where should I look for postings?" not in output
            os.write(master, b"3\n")
            read_until(b"Where should I look for postings?")
            assert b"Anything else?" not in output
            os.write(master, b"3\n")
            read_until(b"Anything else?")
            os.write(master, b"\n")
            read_until(b'"reached_plan": true')
            assert b'"role": "Civil Engineer"' in output
            assert b'"city": "Houston"' in output
            read_until(b"\n}\r\n")
            assert process.wait(timeout=5) == 0
        finally:
            os.close(start_write)
            os.close(master)
            if process.poll() is None:
                process.kill()


def test_piped_answers_are_preserved():
    result = subprocess.run(
        COMMAND,
        cwd=BACKEND,
        input="3\n3\n",
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert '"role": "Civil Engineer"' in result.stdout
    assert '"city": "Houston"' in result.stdout


def test_closed_input_does_not_silently_skip_unanswered_questions():
    result = subprocess.run(
        COMMAND,
        cwd=BACKEND,
        input="3\n",
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 1
    assert "Input closed before clarification finished." in result.stderr
    assert "Anything else?" not in result.stdout
    assert '"reached_plan"' not in result.stdout
