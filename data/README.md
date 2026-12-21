# Historical trade-path data

historical-paths.tar.gz contains only the 1,500 generated historical trade-path data files (750 SPY and 750 QQQ). It contains no application source code. Each original .json.gz file is preserved byte-for-byte.

Run `python research/restore_paths.py` from the repository root to restore the files to dist/paths/ before serving the dashboard. The archive is included so the dashboard works without downloading and regenerating the original market dataset.
