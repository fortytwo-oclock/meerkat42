# Changelog

All notable changes to **Meerkat42 / OpenMeerkat** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.1.0] - 2026-11-29

### Added
- **SHA-256 Verified Over-the-Air (OTA) Agent Updates:** Atomic self-updater (`pkg/selfupdate`), allowlisted `agent_update` remote command, first-party + GitHub Releases manifest resolver, and fleet/per-node update UI.
- **Tenant-Isolated MeshCentral Remote Console:** Embedded Remote Console (`/remote` & Portal tab) with zero-login AES-256-GCM SSO and optional bundled MeshAgent installation in Windows MSI/GPO and Linux installs.
- **Universal Linux Packaging & Init Support:** Native `.deb`, `.rpm`, Alpine `.apk`, Flatpak (`com.openmeerkat.OpenMeerkat`), Snapcraft manifest, plus automatic `systemd`, `OpenRC`, and `SysVinit` service installation.
- **Windows Enterprise Deployment Kit:** WiX MSI installers (`OpenMeerkat-App-x64.msi`, `OpenMeerkat-Agent-{x64,arm64,x86}.msi`), Group Policy / Intune ADMX templates, and Action1 RMM 1-click agent rollout.
- **Open-Source Plugin Marketplace & Go Runner:** Built-in plugin catalog (`/marketplace`) and signed runner execution.
- **OpenFreeMap + MapLibre GL Fleet Geo Map:** Free commercial vector maps with instant DOM markers and mobile background check-ins.
- **Meerkat Circle:** Standalone 1-payer Friends & Family location sharing app (Hub API, Next.js PWA, Flutter mobile, and Watch companions).
- **Platform Admin Console (`/admin`) & Dual-Mode Clerk Auth:** Cross-tenant management, Stripe promo/trial billing, and browser sign-in handoff for desktop/mobile apps.

## [2.0.0-beta.1] - 2026-11-27

### Added
- Initial **OpenMeerkat v2 Open-Core Public Beta**: Go Edge Agent (10 platform targets), FastAPI Hub with SQLite/PostgreSQL+Redis support, Next.js Control Plane, Streamable HTTP MCP server for AI assistants, encrypted AES-256-GCM Vault backups, and offline Ed25519 Enterprise licensing.
