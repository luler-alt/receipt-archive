"""Belegarchiv: GeBüV-compliant receipt archive for a one-person Swiss company.

The package stores original receipts (Belege) immutably, describes each one
with a hashed manifest and records every change in a hash-chained audit log
(Geschäftsbücherverordnung SR 221.431, Art. 958f OR). Entry points are the
``Archive`` class in ``belegarchiv.archive`` and the CLI in ``belegarchiv.cli``.
"""

__version__ = "1.1.2"
