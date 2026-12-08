"""PyInstaller entry script shared by both executables of the packaged build.

The build contains two programs in one folder (they share all libraries):

* ``Belegarchiv.exe``     - windowed: the desktop application (``launcher.main_gui``);
* ``belegarchiv-cli.exe`` - console: the command line (``launcher.main_console``:
  ``cli.main`` plus ``--selftest`` with console output).

Which one runs is decided by the name of the executable, so a single
analysis/bundle serves both.
"""

import sys
from pathlib import Path


def main() -> int:
    if Path(sys.executable).stem.lower().endswith("-cli"):
        from belegarchiv.gui.launcher import main_console

        return main_console()
    from belegarchiv.gui.launcher import main_gui

    return main_gui()


if __name__ == "__main__":
    sys.exit(main())
