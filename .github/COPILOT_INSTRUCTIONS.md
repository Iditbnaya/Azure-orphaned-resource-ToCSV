# Copilot Instructions

Guidelines for AI assistants working on this repository.

## Project Overview

Azure Function (Python v2) that scans all Azure subscriptions for orphaned resources via Resource Graph, looks up current-month costs via Cost Management API, and uploads a CSV report to Azure Blob Storage daily at midnight UTC.

### Project Structure

```
src/
  function_app.py        # Timer trigger entry point
  orphaned_scanner.py    # Core scanning logic (Resource Graph + Cost Management)
  blob_writer.py         # Blob upload helper via Managed Identity
requirements.txt
host.json
```

## Before Committing

Always run these checks before committing any code changes:

```bash
# Format code
black src/

# Lint code
ruff check src/

# Type checking
mypy src/ --ignore-missing-imports
```

All checks must pass before pushing. These same checks run in CI on pull requests.

## Branch Strategy

1. **Never push directly to main** - Always create a new branch for changes
2. **Branch naming**: Use descriptive names like `feature/add-nic-query` or `fix/cost-lookup-timeout`
3. **Create PRs**: After pushing a feature branch, create a pull request to merge into main

## Commit Messages

- No emojis in commit messages
- No em-dashes (use regular hyphens)
- Use clear, descriptive messages
- Format: `Short summary (50 chars or less)`

Example:
```
Add Virtual Network Gateway orphan detection

- Add KQL query for gateways with no IP configurations
- Include gateway type and SKU in results
```

## Code Style

- Follow PEP 8 guidelines
- Add type hints for all function parameters and return values
- Include docstrings for public functions
- Use `black` for formatting (default line length 88)

## Documentation

When adding new features or resource types:
1. Update `README.md` with the change description
