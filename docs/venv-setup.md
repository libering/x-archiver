# Project-local virtual environment setup

X-Archiver runs on Python 3.11+ (developed and verified on Python 3.13) inside a
project-local virtual environment (R12.1). Run these commands from the project
root.

## Windows (PowerShell)

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

## macOS / Linux (bash)

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

The `-e ".[dev]"` install pulls the runtime dependencies (`httpx`, `twscrape`)
plus the development tools (`pytest`, `ruff`) declared in `pyproject.toml`.

## Verifying the toolchain

```bash
ruff check .
pytest
```

Both commands are part of the final verification gate (R12.6).
