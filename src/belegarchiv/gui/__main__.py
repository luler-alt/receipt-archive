"""Allows ``python -m belegarchiv.gui``; starts the desktop application."""

import sys

from .launcher import main_gui

sys.exit(main_gui())
