"""Small helper to run external commands with logging.

External programs (pystamps, StaMPS csh scripts) are started through
``run_command`` so that every call is logged the same way and a failing command
always stops the pipeline with a clear error. Output goes to a log file and,
with ``echo=True``, also live to the terminal.

SNAP's gpt is not started here: sarpyx starts it (see ``snap_processing.py``).
"""

import logging
import resource
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


class CommandFailedError(RuntimeError):
    """Raised when an external command exits with a non-zero status."""


def _address_space_limiter(limit_bytes):
    """Return a function that limits the address space of the process it runs in (for ``preexec_fn``)."""
    def limit():
        resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, limit_bytes))
    return limit


def run_command(command, log_file, cwd=None, env=None, echo=False, memory_limit_bytes=None):
    """Run one external command and append its output to a log file.

    Parameters
    ----------
    command : list[str]
        Command as argument list.
    log_file : Path
        File that receives stdout and stderr of the command (appended).
    cwd : Path, optional
        Working directory for the command.
    env : dict, optional
        Full environment for the command. Defaults to the current environment.
    echo : bool
        Also print the command output live to the terminal.
    memory_limit_bytes : int, optional
        Limit for the address space (virtual memory) of the command and of each
        process it starts. An allocation beyond it fails inside the command, so the
        command stops with an error instead of exhausting the machine's memory.

    Raises
    ------
    CommandFailedError
        If the command returns a non-zero exit code. The message points to the log.
    """
    log_file = Path(log_file)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    printable = " ".join(str(part) for part in command)
    logger.info("Running: %s", printable)

    with open(log_file, "a") as log:
        log.write(f"\n$ {printable}\n")
        log.flush()
        process = subprocess.Popen(
            [str(part) for part in command],
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            preexec_fn=_address_space_limiter(memory_limit_bytes) if memory_limit_bytes else None,
        )
        for line in process.stdout:
            log.write(line)
            if echo:
                sys.stdout.write(line)
                sys.stdout.flush()
        return_code = process.wait()

    if return_code != 0:
        raise CommandFailedError(
            f"Command failed with exit code {return_code}: {printable}\n"
            f"See log file: {log_file}"
        )
