"""WhatsRunning: knows what is happening on your computer. Live CPU, GPU, RAM, VRAM, disks and network,
per-process history, spikes, alerts, startup items and a 24-hour timeline."""

try:  # packaging/build.py writes this file from the version tag
    from ._build_version import VERSION as __version__
except ImportError:
    __version__ = "1.1.0"

REPO = "WhatsRunning"  # github.com/SmileyyPK/<REPO>: update check
APP_NAME = "WhatsRunning"  # file names in Releases
