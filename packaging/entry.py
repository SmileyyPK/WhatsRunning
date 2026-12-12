"""Start point of the downloadable app (PyInstaller)."""
import os
import sys

if os.environ.get("SMOKE_TEST"):  # CI: does the packaged app have its modules, assets, fonts and certificates?
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    import sqlite3
    import tempfile
    import time

    import certifi
    from PySide6.QtNetwork import QLocalServer  # noqa: F401
    from PySide6.QtWidgets import QApplication

    from whatsrunning import __version__, theme
    from whatsrunning.collect import gpu, procs, startup, system
    from whatsrunning.engine.history import History
    from whatsrunning.monitor import Snapshot
    from whatsrunning.settings import Settings
    from whatsrunning.ui.state import LiveState
    from whatsrunning.ui.window import MainWindow

    if not os.path.exists(certifi.where()):
        sys.exit("certifi certificates missing")
    app = QApplication([])
    theme.apply(app)
    if theme.FONT_SANS != "Space Grotesk":
        sys.exit("site fonts missing")
    sampler, processes = system.SystemSampler(), procs.ProcessSampler()
    processes.sample()
    time.sleep(0.5)
    sample = sampler.sample()
    found = processes.sample(sample.gpu)
    if len(found) < 5 or sample.ram_total <= 0:
        sys.exit(f"sampling failed: {len(found)} processes")
    items = startup.scan()
    history = History(os.path.join(tempfile.mkdtemp(), "smoke.sqlite3"))
    live = LiveState(Settings())
    icon = os.path.join(os.path.dirname(theme.__file__), "assets", "icon.png")
    if not os.path.exists(icon):
        sys.exit("icon missing")
    if not os.path.exists(theme.CHEVRON):
        sys.exit("combo box arrow missing")
    window = MainWindow(live, history, icon, lambda: None, lambda: None)
    live.add(Snapshot(sample, found))
    window.show_section("processes")
    print("WhatsRunning", __version__, len(found), "processes,", len(items), "startup items, GPU:",
          type(gpu.create()).__name__, sample.gpu_util, "sqlite", sqlite3.sqlite_version, "OK")
    sys.exit(0)

from whatsrunning.__main__ import main  # noqa: E402

sys.exit(main())
