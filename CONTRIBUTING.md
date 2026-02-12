# Contributing

Thank you for your interest in contributing to OrphanedToCsv.

## Getting Started

1. Clone the repository
2. Create a virtual environment and install dependencies:

```bash
python -m venv .venv
.venv\Scripts\activate  # Windows
pip install -r requirements.txt
pip install black ruff mypy
```

## Development Workflow

1. Create a feature branch from `main`:

```bash
git checkout -b feature/your-feature-name
```

2. Make your changes
3. Run all checks before committing:

```bash
black .
ruff check .
mypy . --ignore-missing-imports
```

4. Commit with a clear message (no emojis, no em-dashes):

```
Add support for orphaned NICs

- Add KQL query filtering unattached NICs
- Include NIC properties in CSV output
```

5. Push your branch and open a pull request against `main`

## Adding a New Orphaned Resource Type

1. Add a new KQL query to the `QUERIES` dictionary in `orphaned_scanner.py`
2. Use a descriptive key (e.g. `"Orphaned NIC"`)
3. The query must project at least `id`, `name`, `type`, `location`, `resourceGroup`, and `subscriptionId`
4. Update `README.md` with the new resource type
5. Run the lint checks listed above

## Code Style

- Python 3.11+
- Format with `black` (default line length 88)
- Lint with `ruff`
- Type check with `mypy`
- Add type hints for all function parameters and return values
- Add docstrings for public functions

## Branch Naming

- `feature/description` for new features
- `fix/description` for bug fixes

## Pull Requests

- All CI checks (black, ruff, mypy) must pass
- Keep PRs focused on a single change
- Never push directly to `main`
