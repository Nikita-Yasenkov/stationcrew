# Development

[Back to the README](../README.md)

stationcrew is a Python/FastAPI server with a plain HTML/JS page and no front-end build step. Coding agents: read [AGENTS.md](../AGENTS.md) first.

## Run, test and build

```bash
uv run stationcrew                                # run this folder's code
uv run python tests/parallel.py                   # all tests, in several processes at once
uv build                                          # build the package
```

Use `uv run`, not a bare `python`, which may be older than 3.13. Browser tests are skipped without Chrome or Edge.

To try your changes without touching your real chats, set `STATIONCREW_HOME` to an empty folder and pass a free `--port`.

## Windows helpers

`serve.cmd` and `agents.cmd` run this folder's code without installing it, with the `python` on your PATH. To use another Python, create `local.cmd` next to them:

```bat
set "STATIONCREW_PYTHON=C:\path\to\python.exe"
```

## The npm package

The npm package in `npm/` only starts the Python package of the same version through uv. So:

- Change the version in `stationcrew/__init__.py` and `npm/package.json` together.
- Publish to PyPI first.

Set `STATIONCREW_PACKAGE` to make it run a local build instead of the published one.

Neither package is published yet.
