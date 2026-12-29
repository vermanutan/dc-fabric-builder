# Manual IP Override Studio

Override auto-assigned IPs from the **L3 Leaf-Spine Fabric** studio.
Set explicit loopback, P2P, MLAG, and management IPs per device.

Works in both **CVaaS** (cloud) and **CVP** (on-prem).

---

## What This Overrides

| Field | Where | Example |
|-------|-------|---------|
| Loopback0 (Router-ID) | Per device | `10.0.0.11/32` |
| Loopback1 (VTEP) | Per leaf | `10.0.1.11/32` |
| P2P link IP | Per interface | `10.0.100.1/31` |
| MLAG peer VLAN IP | Per leaf | `169.254.0.0/31` |
| MLAG iBGP VLAN IP | Per leaf | `169.254.1.0/31` |
| MLAG domain-id | Per MLAG pair | `DC1_LEAF1` |
| BGP ASN | Per device | `65001` |
| Management IP | Per device | `192.168.1.13/24` |
| Management gateway | Per device | `192.168.1.1` |

Leave any field **blank/omitted** → the pool-assigned value from the L3 Fabric studio stays.

---

## CVaaS — Import via API

### Prerequisites

```bash
pip3 install requests pyyaml
```

You need a **service account token** from CVaaS:
Settings → Service Accounts → Create → copy the token.

### Step 1: Edit the inputs YAML

```bash
cp cvaas/manual_ip_override_inputs.yaml my_inputs.yaml
# Edit my_inputs.yaml — change hostnames, IPs, interface names
```

Each device entry uses the tag `query: device:<hostname>` to match.
Each interface uses `query: interface:<intf>@<hostname>`.

### Step 2: Dry run (verify without pushing)

```bash
python3 import_cvaas.py \
  --url https://www.cv-staging.corp.arista.io \
  --token $CVAAS_TOKEN \
  --inputs my_inputs.yaml \
  --dry-run
```

### Step 3: Push to CVaaS

```bash
# Push studio definition + inputs
python3 import_cvaas.py \
  --url https://www.cv-staging.corp.arista.io \
  --token $CVAAS_TOKEN \
  --inputs my_inputs.yaml
```

### Step 4: Set priority

In CVaaS UI: **Studios → Manual IP Override → Settings → Priority**

Set priority **higher** than the L3 Leaf-Spine Fabric studio so overrides take effect.

### Step 5: Review & submit workspace

Go to your workspace in CVaaS, review the generated configlets, and submit.

---

## CVP — Configlet Builder

### Step 1: Create the Configlet Builder

1. CVP → **Provisioning → Configlets → + (Add)**
2. Choose **Configlet Builder**
3. Name: `Manual-IP-Override`
4. Paste the contents of `cvp/manual_ip_override.j2` into the template editor

### Step 2: Define Form Variables

In the configlet builder form editor, add these variables:

| Variable | Type | Description |
|----------|------|-------------|
| `loopback0_ip` | String | Loopback0 IP with mask |
| `loopback1_ip` | String | Loopback1 (VTEP) IP with mask |
| `bgp_asn` | String | BGP AS number |
| `mgmt_ip` | String | Management1 IP with mask |
| `mgmt_gateway` | String | Management default gateway |
| `p2p_intf_1` | String | P2P interface #1 name |
| `p2p_ip_1` | String | P2P interface #1 IP |
| `p2p_desc_1` | String | P2P interface #1 description |
| `p2p_intf_2` | String | P2P interface #2 name |
| `p2p_ip_2` | String | P2P interface #2 IP |
| `p2p_desc_2` | String | P2P interface #2 description |
| `p2p_intf_3` | String | P2P interface #3 (blank = skip) |
| `p2p_ip_3` | String | P2P interface #3 IP |
| `p2p_desc_3` | String | P2P interface #3 description |
| `p2p_intf_4` | String | P2P interface #4 (blank = skip) |
| `p2p_ip_4` | String | P2P interface #4 IP |
| `p2p_desc_4` | String | P2P interface #4 description |
| `mlag_peer_vlan` | String | MLAG peer VLAN ID (default: 4094) |
| `mlag_peer_ip` | String | MLAG peer VLAN IP |
| `mlag_ibgp_vlan` | String | MLAG iBGP VLAN ID (default: 4093) |
| `mlag_ibgp_ip` | String | MLAG iBGP VLAN IP |
| `mlag_domain_id` | String | MLAG domain-id |

### Step 3: Assign to Devices

1. CVP → **Provisioning → Network Provisioning**
2. Select the container or device
3. Attach the `Manual-IP-Override` configlet builder
4. Fill in the per-device values (reference `cvp/example_vars.yaml` for values)
5. **Important**: Place this configlet builder AFTER (higher priority than) the L3 Fabric configlets in the reconcile order

### Step 4: Create Change Control

Review the generated config, create a change control, approve, and execute.

---

## File Reference

```
studio/
├── cvaas/
│   ├── manual_ip_override_inputs.yaml   ← CVaaS inputs (edit this)
│   └── manual_ip_override_template.j2   ← Jinja2 template (don't edit)
├── cvp/
│   ├── manual_ip_override.j2            ← CVP configlet builder (paste into CVP)
│   └── example_vars.yaml               ← Reference for per-device CVP form values
├── import_cvaas.py                      ← CVaaS API import script
└── README.md                            ← This file
```

---

## Troubleshooting

**Override not taking effect?**
→ Check priority: this studio/configlet must be higher than the L3 Fabric studio.

**"Device not found" in CVaaS?**
→ The hostname in `query: device:<hostname>` must exactly match the device's hostname in CVaaS inventory. Check device tags.

**Interface name mismatch?**
→ Interface names in `query: interface:<intf>@<hostname>` must match exactly (e.g., `Ethernet49/1` vs `Ethernet49` — include the `/1` if your switch uses it).

**MLAG peer address wrong?**
→ The template auto-calculates the peer end of the /31. Verify: if your IP is `.0`, the peer is `.1`, and vice versa.
