"""Record native Linux cgroup v2 delegation evidence for CI.

This script is read-only. It never changes cgroup ownership, permissions,
controller state, process membership, or host configuration.
"""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path


def _unescape_mount_field(value: str) -> str:
    return (
        value.replace(r"\040", " ")
        .replace(r"\011", "\t")
        .replace(r"\012", "\n")
        .replace(r"\134", "\\")
    )


def _delegated_root() -> tuple[Path | None, str]:
    try:
        unified = next(
            line.split(":", 2)[2]
            for line in Path("/proc/self/cgroup").read_text(encoding="ascii").splitlines()
            if line.startswith("0::")
        )
        for line in Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines():
            left, separator, right = line.partition(" - ")
            if not separator or not right.split() or right.split()[0] != "cgroup2":
                continue
            fields = left.split()
            if len(fields) < 5:
                continue
            mount_root = Path(_unescape_mount_field(fields[3]))
            mount_point = Path(_unescape_mount_field(fields[4]))
            try:
                relative = Path(unified).relative_to(mount_root)
                candidate = mount_point / relative
                if candidate.is_symlink() or not candidate.is_dir():
                    continue
                required = ("cgroup.procs", "cgroup.events", "cgroup.kill")
                if not all((candidate / name).is_file() for name in required):
                    continue
                if not os.access(candidate, os.W_OK | os.X_OK):
                    continue
                if not all(os.access(candidate / name, os.W_OK) for name in required if name != "cgroup.events"):
                    continue
                return candidate.resolve(strict=True), "AVAILABLE"
            except (OSError, ValueError):
                continue
    except (OSError, StopIteration):
        return None, "UNKNOWN"
    return None, "UNSUPPORTED"


def main() -> int:
    evidence = [
        f"platform={sys.platform}",
        f"system={platform.system()}",
        f"release={platform.release()}",
        f"version={platform.version()}",
        f"machine={platform.machine()}",
        f"kernel={platform.release()}",
        f"uid={os.getuid() if hasattr(os, 'getuid') else 'UNAVAILABLE'}",
    ]
    mountinfo = Path("/proc/self/mountinfo").read_text(encoding="utf-8")
    cgroup_version = (
        "2"
        if any(" - cgroup2 " in f" {line} " for line in mountinfo.splitlines())
        else "1"
        if any(" - cgroup " in f" {line} " for line in mountinfo.splitlines())
        else "UNKNOWN"
    )
    evidence.append(f"cgroup_version={cgroup_version}")
    root, state = _delegated_root()
    evidence.append(f"cgroup_delegation={state}")
    evidence.append(f"delegated_cgroup_root={root if root else 'NOT_EXPOSED'}")
    output = "\n".join(evidence) + "\n"
    print(output, end="")
    evidence_path = Path("linux-process-supervision-evidence.txt")
    evidence_path.write_text(output, encoding="utf-8")
    github_env = os.environ.get("GITHUB_ENV")
    if github_env and root:
        with Path(github_env).open("a", encoding="utf-8") as stream:
            stream.write(f"AWF_LINUX_CGROUP_ROOT={root}\n")
    elif github_env:
        with Path(github_env).open("a", encoding="utf-8") as stream:
            stream.write("AWF_LINUX_CGROUP_ROOT=\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
