---
description: >-
  Create, export, and verify interactive Marimo dashboards that run Python in the
  browser with Pyodide and WebAssembly. Use for Marimo HTML-WASM exports, static
  hosting, and browser-only runtime failures.
name: marimo-wasm-dashboard
---

<!-- rumdl-disable-file MD044 -->

# Marimo WASM Dashboard

Use this workflow to export a reactive notebook for static hosting.

## Prepare the Notebook

- Use a Marimo `.py` notebook. Define each `mo.ui` widget in a cell and read its
  `.value` in dependent cells so outputs update when the widget changes.
- Put runtime imports inside `@app.cell` or `with app.setup:`. Plain module-level
  imports can work under native Python and disappear when Marimo serializes the
  notebook. Keep the normal `import marimo` and `app = marimo.App()` declarations.
- Verify that each dependency is available for the export's Pyodide version or has a
  compatible wheel. Declare dependencies that Pyodide cannot infer in the notebook's
  PEP 723 script metadata. Native installation alone does not establish WASM support.
- Use bundled data from `public/` with `mo.notebook_location()` or fetch from URLs that
  permit the dashboard origin through CORS. Visitors can read the embedded Python and
  bundled data, including in `--mode run`. Use data intended for the audience and keep
  credentials on a server.

## Export and Preview

Use the project's Python and Marimo versions when specified. Otherwise use `uvx` and
pin the Marimo version once verified. For the `bwrob.dev` example, Python 3.13 worked
with Marimo 0.26.0. Export into a fresh directory for each build.

```bash
uvx --python 3.13 marimo@0.26.0 export html-wasm notebook.py \
  --mode run --output dist/dashboard
python -m http.server 8000 --directory dist/dashboard
```

Open `http://localhost:8000/`. Keep `index.html`, `assets/`, and any other generated
files together. To integrate with Quarto, place the verified directory beneath a
configured project resource path such as `assets/` and link to its `index.html`.

The default export fetches its Python runtime and packages over the network. For a
single HTML attachment, inspect `export html-wasm --help` for `--single-file`. That
option uses CDN assets and omits bundled data and local modules.

## Verify Browser Execution

Open the served export in a clean browser session. Wait for Python to finish loading,
then change a control and verify that a dependent value, table, or plot updates. If
the host serves the site under a URL prefix, test that path as well. Inspect the browser
console and failed network requests when the app stalls. If referenced names are
missing, verify that the imports survived serialization into the embedded notebook.
A successful export only shows that Marimo wrote the bundle.

If hosted runtime or package downloads fail, or the user needs a self-hosted runtime,
inspect the installed CLI for `--offline`. That option requires Python Playwright and
its Chromium browser. An explicit Pyodide mirror must match the installed CLI's
Pyodide version. This combination worked with Marimo 0.26.0 and Pyodide 314.0.0.

```bash
uvx --python 3.13 playwright install chromium --only-shell
uvx --python 3.13 --with playwright marimo@0.26.0 export html-wasm \
  notebook.py --mode run --output dist/dashboard-offline --offline \
  --pyodide-index-url https://cdn.jsdelivr.net/pyodide/v314.0.0/full/
```

Serve the self-hosted bundle over HTTP. The export bundles Python and its
dependencies. Any remote data, images, or widget resources need local copies for
fully offline use.

- [WebAssembly HTML export](https://docs.marimo.io/guides/exporting/webassembly_html/)
- [Self-hosting and package mirrors](https://docs.marimo.io/guides/publishing/self_host_wasm/)
