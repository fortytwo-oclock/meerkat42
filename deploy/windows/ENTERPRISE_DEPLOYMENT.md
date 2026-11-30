# OpenMeerkat Windows Enterprise Deployment Guide (AD GPO & Microsoft Intune)

OpenMeerkat ships two native **per-machine `.msi` installers** plus an official **ADMX/ADML Group Policy template** so IT teams and MSPs can deploy across entire fleets with zero user interaction.

## 1. Choose Your Package(s)

| Installer | Architectures | What It Installs |
| --- | --- | --- |
| **`OpenMeerkat-Agent-{x64,arm64,x86}.msi`** *(Recommended for 24/7 fleet monitoring)* | Intel/AMD 64-bit (`x64`), Snapdragon/Surface (`arm64`), Legacy 32-bit (`x86`) | Installs `meerkat-agent.exe` as an automatic **`LocalSystem` Windows Service (`OpenMeerkatAgent`)** that starts at boot—even before anyone logs in. |
| **`OpenMeerkat-App-{x64,arm64}.msi`** | Intel/AMD 64-bit (`x64`), Snapdragon/Surface (`arm64`) | Installs the OpenMeerkat Desktop GUI app per-machine with Start Menu shortcut and pre-configured policy registry keys. |

---

## 2. Silent Unattended Install (`msiexec` — Intune, SCCM, RMM, PowerShell)

### 24/7 Background Monitoring Agent Service (with Optional Bundled MeshAgent)
```powershell
msiexec /i OpenMeerkat-Agent-x64.msi /qn ^
  HUB_URL="https://app.openmeerkat.com" ^
  ENROLL_TOKEN="YOUR_WORKSPACE_ENROLL_TOKEN" ^
  CLIENT_GROUP="HQ-Workstations" ^
  PUSH_INTERVAL_SEC=10 ^
  MESH_SERVER_URL="https://remote.openmeerkat.com" ^
  MESH_ID_HEX="YOUR_64_HEX_TENANT_MESH_GROUP_ID"
```

> When `MESH_ID_HEX` is provided, the `OpenMeerkatAgent` LocalSystem service automatically installs and enrolls a dedicated side-by-side **OpenMeerkat Remote** (`openmeerkat-mesh`) Windows service under `C:\Program Files\OpenMeerkat\openmeerkat-mesh\` into your tenant's isolated MeshCentral device group on first start. Any pre-existing stock MeshCentral agent (`Mesh Agent`) on the machine is left untouched. Omit `MESH_ID_HEX` if you want monitoring only.

### Desktop GUI App (Locked to Your Hub)
```powershell
msiexec /i OpenMeerkat-App-x64.msi /qn ^
  HUB_URL="https://app.openmeerkat.com" ^
  ENROLL_TOKEN="YOUR_WORKSPACE_ENROLL_TOKEN" ^
  CLIENT_GROUP="HQ-Workstations" ^
  LOCK_SERVER=1
```

> **Self-Hosted Hubs:** Replace `https://app.openmeerkat.com` with your internal Hub URL (e.g. `https://meerkat.corp.internal`). The agent automatically converts `https://` → `wss://.../api/v1/agent/stream`.

---

## 3. Supported `msiexec` Properties

| Property | Target Registry Key | Description |
| --- | --- | --- |
| `HUB_URL` | `HubURL` (`REG_SZ`) | OpenMeerkat Cloud or self-hosted Hub URL |
| `ENROLL_TOKEN` | `EnrollToken` (`REG_SZ`) | Workspace enrollment / agent token for zero-touch attachment |
| `CLIENT_GROUP` | `ClientGroup` (`REG_SZ`) | Default Room / Department / Client Group |
| `OPERATOR_TOKEN` | `OperatorToken` (`REG_SZ`) | Optional operator token for the Desktop App |
| `LOCK_SERVER` | `LockServer` (`REG_DWORD`) | Set `1` to prevent end users from changing or detaching the Hub URL |
| `NODE_ID` | `NodeID` (`REG_SZ`) | Optional custom node ID for the Agent (defaults to Windows Computer Name) |
| `PUSH_INTERVAL_SEC` | `PushIntervalSec` (`REG_DWORD`) | Agent telemetry interval in seconds (default `10`) |
| `MESH_SERVER_URL` | `MeshServerURL` (`REG_SZ`) | Optional MeshCentral server URL (defaults to `https://remote.openmeerkat.com` when `MESH_ID_HEX` is set) |
| `MESH_ID_HEX` | `MeshIDHex` (`REG_SZ`) | Optional 64-hex tenant-isolated MeshCentral device group ID; auto-installs MeshAgent on service startup |

---

## 4. Active Directory Group Policy (GPO) & Microsoft Intune

### Active Directory GPO
1. Copy `admx/OpenMeerkat.admx` to `\\<domain>\SYSVOL\<domain>\Policies\PolicyDefinitions\` and `admx/en-US/OpenMeerkat.adml` to `...\PolicyDefinitions\en-US\`.
2. Open **Group Policy Management Editor** → **Computer Configuration → Policies → Administrative Templates → OpenMeerkat (42 O'Clock Studios)** and configure **Hub Server URL**, **Device Enrollment Token**, **Client Group**, **Lock Hub Server Configuration**, and (optionally) **Tenant-Isolated MeshCentral Device Group ID**.
3. Deploy `OpenMeerkat-Agent-x64.msi` (and optionally `OpenMeerkat-App-x64.msi`) under **Computer Configuration → Policies → Software Settings → Software installation** (Assigned).

### Microsoft Intune
- **Line-of-Business App (MSI):** Upload `OpenMeerkat-Agent-x64.msi` (or `OpenMeerkat-App-x64.msi`) and paste the command-line arguments (`HUB_URL="..." ENROLL_TOKEN="..." CLIENT_GROUP="..." MESH_SERVER_URL="https://remote.openmeerkat.com" MESH_ID_HEX="..."`) directly into **Command-line arguments**.
- **Centralized Policy Updates:** Import `OpenMeerkat.admx` + `OpenMeerkat.adml` under **Devices → Configuration → Import ADMX** to rotate tokens, move devices between Rooms, or enable bundled MeshAgent across your entire fleet without reinstalling.
