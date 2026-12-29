# DC Fabric Builder

An offline tool for generating complete **Arista EOS configurations** for leaf-spine data center fabrics — with a web GUI, CLI, and API deployment to CVaaS/CVP.

**Zero external dependencies for core features** — runs with Python 3.6+ out of the box.

![Python](https://img.shields.io/badge/Python-3.6+-blue) ![Arista](https://img.shields.io/badge/Arista-EOS-blue) ![License](https://img.shields.io/badge/License-MIT-green)

---

## Features

| Feature | Description |
|---------|-------------|
| **Web GUI** | Browser-based UI with per-protocol sections, model selection, live config preview |
| **CLI Tool** | Interactive wizard or YAML-based config generation |
| **15 Protocol Sections** | Topology, IP Addressing, BGP, OSPF, VXLAN, EVPN, VLANs, VRFs, Anycast Gateway, MLAG, EVPN-MH, Static Routes, Route Leaking, Route Policies, Management |
| **Per-Device Config** | Select Arista switch model, set BGP ASN and interface IPs per device |
| **14 Arista Models** | 7050X3, 7050CX3, 7060X4/X5, 7280R3A, 7500R3, 7800R3A and more — auto-populates interfaces |
| **Route Policies** | Auto-generated prefix-lists (PL-LOOPBACKS-EVPN-OVERLAY), route-maps (RM-CONN-2-BGP, RM-MLAG-PEER-IN) |
| **Deploy to CVaaS** | Push configlets via Resource API with service account token |
| **Deploy to CVP** | Push configlets via REST API with username/password |
| **Deploy via eAPI** | Push directly to switch running-config (lab/dev) |
| **Studio Builder** | YAML-based manual IP studio with per-device explicit IPs |
| **CVP Configlet Builder** | Jinja2 templates ready to paste into CVP |

---

## Quick Start

### Option 1: Web GUI (Recommended)

```bash
cd dc-fabric-builder
python3 app.py
```

Opens `http://localhost:8080` in your browser. Fill in the sections, click **Generate Configs**.

### Option 2: Interactive CLI

```bash
python3 dc_fabric_builder.py
```

Answers prompts step-by-step, generates per-device `.cfg` files in `output/<fabric>/`.

### Option 3: YAML Studio (Manual IPs)

```bash
# Generate a template with auto-calculated defaults
python3 studio_builder.py template --name dc1 --spines 2 --leaf-pairs 2

# Edit the YAML — change any IP you want
# Build configs from it
python3 studio_builder.py build dc1_studio.yaml
```

---

## GUI Walkthrough

### Sections

The GUI sidebar organizes configuration into focused sections:

| Section | What You Configure |
|---------|-------------------|
| **Topology** | Fabric name, spine/leaf count, MLAG vs EVPN-MH vs standalone |
| **Devices** | Per-switch model selection, BGP ASN, loopback/interface IP overrides |
| **IP Addressing** | Loopback0/1 ranges, P2P link base, MTU, interface mapping |
| **BGP** | Underlay protocol (eBGP/OSPF), ASN assignments, BFD |
| **OSPF** | Process ID, area (when OSPF is selected as underlay) |
| **VXLAN** | Tunnel settings — auto-generated from VLANs/VRFs |
| **EVPN** | Overlay model — auto-configured from BGP settings |
| **VLANs** | VLAN IDs, names, L2 VNIs, VRF assignment, gateway IPs |
| **VRFs** | VRF names, L3 VNIs for symmetric IRB |
| **Anycast Gateway** | Virtual-router MAC shared across all leaves |
| **MLAG** | Peer-link interfaces, control VLANs, peer IPs |
| **EVPN Multihoming** | ESI configuration, LACP system-id |
| **Route Policies** | Prefix-lists, RM-CONN-2-BGP, RM-MLAG-PEER-IN (auto-generated, editable) |
| **Static Routes** | Per-VRF static routes |
| **Route Leaking** | Inter-VRF route-target import |
| **Management** | Management VRF, DNS, NTP, STP, credentials |
| **Output** | Per-device configs with copy/download |
| **Deploy** | Push to CVaaS/CVP/eAPI with dry-run |

### Per-Device Configuration

1. Click **Devices** in the sidebar
2. Click **Refresh from Topology**
3. Expand any device → select its **Arista model** (auto-populates interfaces)
4. Set per-device **BGP ASN**, **Loopback IPs**
5. Assign **P2P IPs** on specific interfaces
6. Leave fields blank → pool-calculated defaults apply

### Per-Section Config Preview

Each section has a **Generate** button that shows the EOS config for just that protocol — switch between leaf and spine view to see both sides.

---

## Deploying Configs

### Prerequisites

```bash
pip3 install requests    # required for CVaaS/CVP/eAPI deployment
pip3 install pyyaml      # required for studio_builder.py only
```

### Deploy to CVP (On-Prem)

```bash
# Dry run — verify what will be pushed
python3 deploy.py cvp \
  --url https://your-cvp-server \
  --user cvpadmin --password yourpass \
  --configs output/dc1/ \
  --no-verify-ssl --dry-run

# Push for real — creates configlets + assigns to devices
python3 deploy.py cvp \
  --url https://your-cvp-server \
  --user cvpadmin --password yourpass \
  --configs output/dc1/ \
  --no-verify-ssl

# Then: CVP → Provisioning → Tasks → Change Control → Execute
```

### Deploy to CVaaS (Cloud)

```bash
# Get token: CVaaS → Settings → Service Accounts → + New → copy token
export CVAAS_TOKEN="eyJhbGciOi..."

python3 deploy.py cvaas \
  --url https://www.arista.io \
  --token $CVAAS_TOKEN \
  --configs output/dc1/

# Then: CVaaS → Workspaces → review → Submit → Change Control
```

### Deploy via eAPI (Lab/Dev — Direct to Switch)

```bash
python3 deploy.py eapi \
  --user admin --password admin \
  --configs output/dc1/ \
  --no-verify-ssl
```

### Deploy Options

| Flag | Description |
|------|-------------|
| `--dry-run` | Preview without pushing |
| `--filter spine` | Push only devices matching pattern |
| `--no-verify-ssl` | Skip SSL cert check (self-signed) |
| `--configs <dir>` | Directory with `.cfg` files |

---

## File Structure

```
dc-fabric-builder/
├── app.py                      # Web GUI server (python3 app.py)
├── gui.html                    # Web GUI frontend
├── dc_fabric_builder.py        # Core config generation engine + CLI wizard
├── deploy.py                   # Push configs to CVaaS/CVP/eAPI
├── studio_builder.py           # YAML-based manual IP studio
├── studio_template.yaml        # Example YAML with explicit per-device IPs
├── studio/                     # CVaaS/CVP studio integration
│   ├── cvaas/
│   │   ├── manual_ip_override_inputs.yaml
│   │   └── manual_ip_override_template.j2
│   ├── cvp/
│   │   ├── manual_ip_override.j2
│   │   └── example_vars.yaml
│   ├── import_cvaas.py
│   └── README.md
├── output/                     # Generated configs (per fabric)
│   ├── s1/                     # Site 1 device configs
│   └── s2/                     # Site 2 device configs
└── README.md                   # This file
```

---

## Supported Protocols

| Protocol | What It Generates |
|----------|------------------|
| **BGP (eBGP)** | Per-device ASN, peer groups (SPINE_UNDERLAY, SPINE_OVERLAY, MLAG_PEER), dynamic listen ranges on spines |
| **BGP (iBGP)** | Single ASN, spines as route-reflectors, explicit overlay neighbors |
| **OSPF** | Process config, interface-level area + point-to-point |
| **VXLAN** | Interface Vxlan1, source Loopback1, per-VLAN VNIs, per-VRF L3 VNIs, MLAG system-id |
| **EVPN** | Per-VLAN RD/RT, per-VRF RD/RT, redistribute learned/connected |
| **MLAG** | Peer-link port-channel, VLANs 4093/4094, mlag config block, iBGP peering, shared VTEP |
| **EVPN-MH** | ESI identifiers, LACP system-id, example port-channel config |
| **Route Policies** | PL-LOOPBACKS-EVPN-OVERLAY, RM-CONN-2-BGP, RM-MLAG-PEER-IN |
| **Anycast Gateway** | ip virtual-router mac-address, per-VLAN SVIs with virtual IPs |
| **Management** | Management VRF, DNS, NTP, STP, local credentials |

---

## Supported Arista Switch Models

| Model | Ports | Typical Role |
|-------|-------|-------------|
| 7050X3-48YC12 | 48x25G + 12x100G | Leaf |
| 7050X3-48YC8 | 48x25G + 8x100G | Leaf |
| 7050SX3-48YC12 | 48x25G + 12x100G (deep buffer) | Leaf |
| 7280R3A-48C6 | 48x10G + 6x100G | Leaf |
| 7020R-48C2 | 48x1G + 2x100G | Leaf |
| 720XP-48ZC6 | 48x multi-gig + 6x25G | Leaf |
| 7050CX3-32S | 32x100G | Spine |
| 7060X4-32 | 32x400G | Spine |
| 7060X5-64S | 64x400G | Spine |
| 7260CX3-64 | 64x100G | Spine |
| 7368X4 | 32x400G (deep buffer) | Spine |
| 7500R3-36CQ | Chassis 100G | Spine/Super-Spine |
| 7800R3A-36DM2 | Chassis 400G | Spine/Super-Spine |
| Custom | Manual entry | Any |

---

## Example: Two-Site Fabric

```bash
# Generate Site 1
python3 app.py   # Fill in: name=s1, spines=2, leaf-pairs=3, generate

# Generate Site 2 (change IPs)
# Load s1 design, change name/IPs, generate

# Deploy both to CVP
python3 deploy.py cvp --url https://cvp-server --user admin --password pass --configs output/s1/ --no-verify-ssl
python3 deploy.py cvp --url https://cvp-server --user admin --password pass --configs output/s2/ --no-verify-ssl
```

---

## Requirements

| Component | Requires |
|-----------|----------|
| Core tool + GUI | Python 3.6+ (no pip packages) |
| Deploy (CVaaS/CVP/eAPI) | `pip3 install requests` |
| Studio builder | `pip3 install pyyaml` |

---

## License

MIT License — free to use, modify, and distribute.

---

## Contributing

Pull requests welcome. For major changes, open an issue first to discuss.
