"""Allows ``python -m belegarchiv``; delegates to ``belegarchiv.cli.main``."""

import sys

from .cli import main

sys.exit(main())
