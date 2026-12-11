from __future__ import annotations

import re
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ROLLOUT = PROJECT_ROOT / "deploy" / "vm" / "rollout.sh"


def _run_start_stack(tmp_path: Path, *, up_status: int = 0) -> subprocess.CompletedProcess[str]:
    """Run `start_stack` of the script with `docker` replaced by a function that prints its
    arguments: the whole script needs root and a VM."""
    match = re.search(r"^start_stack\(\) \{\n.*?^\}", ROLLOUT.read_text("utf-8"), re.M | re.S)
    assert match is not None
    script = f"""
set -euo pipefail
app_directory="{tmp_path}"
set_app_image() {{ :; }}
docker() {{ echo "docker $*"; [[ "$2" != "up" ]] || return {up_status}; }}
{match.group(0)}
if start_stack image; then echo started; else echo failed; fi
"""
    return subprocess.run(["bash", "-c", script], text=True, capture_output=True, check=True)


def test_nginx_restarts_after_the_app_container_is_replaced(tmp_path: Path) -> None:
    assert _run_start_stack(tmp_path).stdout.splitlines() == [
        "docker compose up -d --remove-orphans",
        "docker compose restart nginx",
        "started",
    ]


def test_a_stack_that_does_not_start_is_a_failure(tmp_path: Path) -> None:
    assert _run_start_stack(tmp_path, up_status=1).stdout.splitlines() == [
        "docker compose up -d --remove-orphans",
        "failed",
    ]
