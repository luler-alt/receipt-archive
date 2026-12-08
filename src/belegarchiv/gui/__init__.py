"""Desktop GUI of Belegarchiv (Phase 4, PySide6/Qt, German user interface).

The GUI is a thin layer over the same library functions the CLI uses
(``app.open_archive``, ``Archive.ingest``/``search``/``correct_metadata``…,
``fulltext.prepare_file``, ``timestamps``/``ots``/``seals``); it contains no
archive logic of its own. Modules:

* ``launcher``      entry points (``belegarchiv-gui``, ``python -m belegarchiv.gui``,
                    the frozen ``Belegarchiv.exe`` / ``belegarchiv-cli.exe``)
* ``settings``      per-user settings file ``%APPDATA%\\Belegarchiv\\settings.json``
* ``session``       how worker threads open their own ``Archive`` objects
* ``workers``       background tasks (QThreadPool) with results delivered on the UI thread
* ``single_instance`` hand-over of files to an already running instance (QLocalServer)
* ``formatting``    Swiss/German display formats and labels (no Qt)
* ``data``          table rows, status maps, history of Lieferanten/Kategorien (no Qt)
* ``style``, ``icons``, ``widgets``  look & feel, status icons, small input widgets
* ``preview``       page preview of PDFs and images
* ``firstrun``      first-start dialog (create or open an archive)
* ``mainwindow``    main window (drop zone, search, table, status bar)
* ``adddialog``     "Beleg erfassen" incl. suggestions and the result view
* ``detail``        detail view of one Beleg
* ``dialogs``       correction, Buchungsreferenz, verification report, log viewer, help
* ``selftest``      ``--selftest`` used to check a packaged build
"""
