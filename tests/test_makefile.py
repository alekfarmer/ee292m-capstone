"""The Makefile's image step, run for real with a stand-in ``docker`` on the path.

Every container target first runs ``make image``. When Docker itself is not
running, that step used to say no image was published, start a 15-25 minute
build, and then blame the manifests and their locks (found 2026-11-10).
"""

import os
from pathlib import Path

import pytest

from app.paths import REPO_ROOT
from app.tools import run_tool

# Answers like the real CLI with no daemon, and records every call it gets.
STOPPED_DOCKER = """#!/bin/sh
echo "$*" >> "$DOCKER_CALLS"
echo "Cannot connect to the Docker daemon at unix:///var/run/docker.sock." >&2
exit 1
"""


@pytest.fixture
def stopped_docker(tmp_path: Path) -> tuple[dict[str, str], Path]:
    """An environment whose ``docker`` behaves as if the daemon were stopped."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "docker"
    stub.write_text(STOPPED_DOCKER)
    stub.chmod(0o755)
    calls = tmp_path / "calls"
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "DOCKER_CALLS": str(calls)}
    return env, calls


@pytest.mark.parametrize("target", ["image", "pull", "build"])
def test_a_stopped_docker_is_named_and_nothing_is_built(
    stopped_docker: tuple[dict[str, str], Path], target: str
) -> None:
    env, calls = stopped_docker
    # The tag is given, so the test needs no git (the image has none).
    proc = run_tool(
        ["make", "--no-print-directory", "-C", REPO_ROOT, target, "IMAGE_TAG=0123456789ab"],
        env=env,
        check=False,
    )
    output = proc.stdout + proc.stderr
    assert proc.returncode != 0, output
    assert "Docker is not running" in output, output
    assert "building it instead" not in output, output
    assert "manifest and its lock" not in output, output
    made = calls.read_text().splitlines() if calls.exists() else []
    assert made == ["info"], f"docker was asked for more than whether it runs: {made}"


# A make program whose path holds a space, as on Windows when make lives under
# "C:/Program Files/..." (lrusso3, 2026-11-20, had to pass MAKE=make).
SPACED_MAKEFILE = """inner:
\t@echo inner ran
outer:
\t@{call} --no-print-directory -f "$(firstword $(MAKEFILE_LIST))" inner
"""


def _make_in_a_spaced_folder(tmp_path: Path) -> Path:
    """A copy of make reached through a folder named with a space."""
    folder = tmp_path / "Program Files"
    folder.mkdir()
    spaced = folder / "make"
    real = run_tool(["sh", "-c", "command -v make"]).stdout.strip()
    spaced.symlink_to(real)
    return spaced


@pytest.mark.parametrize(("call", "works"), [("$(MAKE)", False), ('"$(MAKE)"', True)])
def test_only_a_quoted_make_survives_a_space_in_its_path(
    tmp_path: Path, call: str, works: bool
) -> None:
    makefile = tmp_path / "Makefile"
    makefile.write_text(SPACED_MAKEFILE.format(call=call))
    spaced_make = str(_make_in_a_spaced_folder(tmp_path))
    proc = run_tool(
        [spaced_make, "--no-print-directory", "-f", str(makefile), "outer"], check=False
    )
    output = proc.stdout + proc.stderr
    assert ("inner ran" in output) is works, output


def test_every_recursive_make_in_the_makefile_is_quoted() -> None:
    text = (Path(REPO_ROOT) / "Makefile").read_text()
    calls = text.count("$(MAKE)")
    quoted = text.count('"$(MAKE)"')
    assert calls > 0, "the Makefile no longer calls make from make; drop this test"
    assert quoted == calls, f"{calls - quoted} of {calls} $(MAKE) calls are not quoted"
