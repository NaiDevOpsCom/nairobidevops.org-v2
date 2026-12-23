"""Disk and inode use of the filesystem the application lives on.

Quota exhaustion on shared hosting looks like random failures: writes fail, sessions
vanish, the cache stops storing. Running out of inodes (the number of files) does the
same while the disk still shows free space, so both are measured.

Limit: ``statvfs`` reports the filesystem, not the per-account quota that CloudLinux
enforces. An account can hit its quota while the filesystem is far from full. Treat
these figures as a second signal next to the host's own quota report, not a substitute.

System Design v2.1 section 10 (warning set: disk or inode above 80%).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from config.bootstrap import BASE_DIR

logger = logging.getLogger(__name__)

WARN_PERCENT = 80
DISK_WARNING = f"disk_above_{WARN_PERCENT}_percent"
INODE_WARNING = f"inodes_above_{WARN_PERCENT}_percent"


@dataclass(frozen=True)
class DiskUsage:
    """Percent used, as ``df`` reports it.

    ``inode_percent`` is None where the filesystem does not count inodes.
    """

    disk_percent: float
    inode_percent: float | None


def disk_usage(path: Path | None = None) -> DiskUsage:
    """Measure the filesystem holding ``path`` (default: the application directory)."""
    stats = os.statvfs(path or BASE_DIR)
    used = stats.f_blocks - stats.f_bfree
    usable = used + stats.f_bavail  # what an unprivileged user can ever fill
    disk_percent = 100 * used / usable if usable else 0.0
    inode_percent = 100 * (stats.f_files - stats.f_ffree) / stats.f_files if stats.f_files else None
    return DiskUsage(
        round(disk_percent, 1), None if inode_percent is None else round(inode_percent, 1)
    )


def disk_warnings(path: Path | None = None, *, threshold: float = WARN_PERCENT) -> list[str]:
    """Return the warning codes that apply now.

    Read by the freshness endpoint and by ``rollup_stats``. Never raises: a failed
    measurement is logged and reports nothing.
    """
    try:
        usage = disk_usage(path)
    except OSError:
        logger.exception("disk usage could not be read")
        return []
    warnings: list[str] = []
    if usage.disk_percent > threshold:
        warnings.append(DISK_WARNING)
    if usage.inode_percent is not None and usage.inode_percent > threshold:
        warnings.append(INODE_WARNING)
    return warnings
