# Contributing

## Development setup

Requires Python 3.8+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/4EYES44/Nopecha-extension-python.git
cd Nopecha-extension-python
uv venv
uv pip install -e .
```

To run the scripts in `examples/`, install the driver you use:

```bash
uv pip install selenium
# or
uv pip install playwright && uv run playwright install chromium
# or
uv pip install botasaurus
```

## Running tests

The test suite uses the standard library `unittest` runner:

```bash
uv run python -m unittest discover -s tests -v
```

Run a single test file:

```bash
uv run python -m unittest discover -s tests -p "test_automation_manifest_key.py" -v
```

`uv run --with pytest pytest` runs the same tests.

## Building the package

```bash
uv run --with build python -m build
```

This writes an sdist and wheel to `dist/`. CI runs the same tests and build on every push and pull request.

## Code style

- Keep changes small and focused; match the existing style in `nopecha_extension/patcher.py` and `tests/`.
- Add or update tests in `tests/` for behavior changes.
- Never commit API keys or personal data. Tests must use fake keys and temporary directories, not live network calls.

## Pull requests

- Reference the related issue in the PR body, for example `Closes #15`.
- Describe what changed, why, and how you verified it.
- Update `CHANGELOG.md` for user-visible changes.
- Make sure CI passes.
