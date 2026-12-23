# LEAPS Research Lab

Interactive historical options-only LEAPS research for SPY and QQQ, with 1,500 precomputed strategy combinations, interactive parameter controls and trade paths. This repository preserves the website source from the ChatGPT Site.

## Run locally

No application build, backend, API key, database or Node.js dependency is needed. Restore the precomputed historical data (a one-time setup step) before serving the dashboard.

```sh
python research/restore_paths.py
python -m http.server 8000 --directory dist
```

Visit http://localhost:8000. Use an HTTP server rather than opening the HTML directly because the dashboard fetches compressed trade paths. A reasonably modern browser with gzip DecompressionStream support is required.

## Files

- `dist/index.html`, `dist/styles.css`, `dist/app.js`: dashboard UI.
- `dist/grid.js`, `dist/qqq-grid.js`: precomputed historical summaries.
- `data/historical-paths.tar.gz`: generated trade-path dataset only.
- `research/restore_paths.py`: restores the data to `dist/paths/`.
- `dist/vendor/`: bundled D3 library and license.
- `research/`: original research scripts and data-source manifests.

The options data source is [options-dataset-hist](https://github.com/anahatsingh-ui/options-dataset-hist). Historical performance is not predictive. The site can run with the supplied results; full grid regeneration requires the original input datasets and external `engine.py` dependency, which were not included in the published site repository.

## Hosting

After restoring the historical data, serve the contents of `dist/` at the desired site root using any static web server.

The dashboard is published at [LEAPS Research Lab](https://benkanouse.github.io/leaps-research-lab/). GitHub Actions runs `research/restore_paths.py` and publishes `dist/` automatically when the site files, dataset archive, restore script, or deployment workflow change on `master`.

Review the third-party market data's redistribution terms and relevant library licenses before redistributing or reusing the supplied datasets.

