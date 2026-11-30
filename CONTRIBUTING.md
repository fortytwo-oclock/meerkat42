# Contributing to Meerkat42 / OpenMeerkat

Thank you for helping build **Meerkat42 / OpenMeerkat**! We welcome bug reports, documentation improvements, plugins, packaging fixes, and code contributions.

## Development Setup

### Prerequisites
- **Go 1.22+** (Edge Agent in `cmd/` and `pkg/`)
- **Python 3.11+** (Hub API in `hub/`)
- **Node.js 20+** (Control Plane Dashboard in `frontend/` and Meerkat Circle Web in `apps/meerkat_circle_web/`)
- **Flutter 3.27+** (optional — cross-platform desktop/mobile apps in `apps/meerkat_app/`)

### Running Tests Locally

```bash
# Go Edge Agent unit tests
go test ./...

# Hub API & migration tests
python3 -m venv .venv && source .venv/bin/activate
pip install -r hub/requirements.txt pytest httpx
pytest hub/tests

# Control Plane Dashboard type-check & build
cd frontend && npm ci && npm run build
```

## Pull Request Guidelines

1. Fork the repository and create a feature or fix branch from `master`.
2. Keep pull requests focused and include unit tests for new behavior or bug fixes.
3. Never commit secrets, `.env` files, signing keys, or production credentials.
4. Run `go test ./...` and `pytest hub/tests` before opening your PR.
5. Describe the problem, your approach, and how you verified it in the PR template.

## Community & Support

- **Bug reports & feature requests:** [GitHub Issues](https://github.com/fortytwo-oclock/meerkat42/issues)
- **Website & documentation:** [openmeerkat.com](https://openmeerkat.com) · [meerkat42.com](https://meerkat42.com)
- **Security disclosures:** See [SECURITY.md](SECURITY.md) instead of opening a public issue.

By contributing, you agree that your contributions will be licensed under the [Apache License 2.0](LICENSE).
