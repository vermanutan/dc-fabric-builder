# DC Fabric Builder — Complete User Guide

A step-by-step guide explaining **every section, every field, and every feature** of the DC Fabric Builder tool. Written for network engineers who may be new to leaf-spine fabrics, EVPN/VXLAN, or this tool.

---

## Table of Contents

1. [What This Tool Does](#1-what-this-tool-does)
2. [Getting Started](#2-getting-started)
3. [Section: Topology](#3-topology)
4. [Section: Devices](#4-devices)
5. [Section: IP Addressing](#5-ip-addressing)
6. [Section: BGP](#6-bgp)
7. [Section: OSPF](#7-ospf)
8. [Section: VXLAN](#8-vxlan)
9. [Section: EVPN](#9-evpn)
10. [Section: VLANs](#10-vlans)
11. [Section: VRFs](#11-vrfs)
12. [Section: Anycast Gateway](#12-anycast-gateway)
13. [Section: MLAG](#13-mlag)
14. [Section: EVPN Multihoming](#14-evpn-multihoming)
15. [Section: Route Policies](#15-route-policies)
16. [Section: Static Routes](#16-static-routes)
17. [Section: Route Leaking](#17-route-leaking)
18. [Section: Management](#18-management)
19. [Section: Generated Configs (Output)](#19-generated-configs)
20. [Section: Deploy](#20-deploy)
21. [Per-Section Config Preview](#21-per-section-config-preview)
22. [Appendix: CLI Tools](#22-cli-tools)
23. [Common Scenarios](#23-common-scenarios)
24. [Troubleshooting](#24-troubleshooting)
25. [Glossary](#25-glossary)

---

## 1. What This Tool Does

This tool generates **complete Arista EOS switch configurations** for leaf-spine data center fabrics. Instead of manually typing hundreds of lines of config for each switch, you fill in a form and the tool produces production-ready configs for every device.

**Think of it like this:**
- You tell the tool: "I have 2 spines, 4 leaves, using eBGP, VXLAN, with these VLANs..."
- The tool produces: complete `.cfg` files for each switch — ready to paste or push via API

**How to use it:**

```bash
python3 app.py
```

A web GUI opens in your browser. Fill in the form, click Generate. That's it.

> CLI and YAML-based tools are also available for automation — see [Appendix: CLI Tools](#22-cli-tools) at the bottom of this guide.

---

## 2. Getting Started

### Launch the GUI

```bash
cd dc-fabric-builder
python3 app.py
```

Your browser opens to `http://localhost:8080`. You see:
- **Left sidebar** — sections for each protocol/feature
- **Top-right** — Load Design, Save Design, Generate Configs buttons
- **Main area** — the active section's form fields

### Basic Workflow

1. Fill in **Topology** (how many switches)
2. Fill in **BGP** (routing protocol settings)
3. Add **VLANs** and **VRFs** (your tenant services)
4. Click **Generate Configs ▶**
5. Review in **Output** section
6. **Deploy** to CVP/CVaaS or download the files

---

## 3. Topology

**What it is:** The physical layout of your data center network.

**Why it matters:** This defines how many switches you have and how they're connected. Everything else builds on this.

### Fields

| Field | What It Means | Example | When To Change |
|-------|--------------|---------|----------------|
| **Fabric Name** | A short name for your DC. Used in hostnames (e.g., `dc1-spine1`) | `dc1` | Always — name it after your data center |
| **Number of Spines** | How many spine (backbone) switches. Usually 2 or 4 | `2` | 2 for most DCs, 4 for very large ones |
| **Leaf Redundancy** | How leaf switches provide redundancy to servers | MLAG | See below |
| **Leaf MLAG Pairs** | How many pairs of leaves (each pair = 2 physical switches acting as one) | `3` | Count your server racks — usually 1 pair per rack |
| **Number of Leaves** | Total leaf switches (shown when NOT using MLAG) | `4` | Only if redundancy = None or EVPN-MH |

### Redundancy Models Explained

**MLAG (Most Common):**
- Two leaf switches are bonded together as one logical switch
- Servers connect to BOTH leaves — if one fails, the other keeps working
- The two leaves share one VTEP IP for VXLAN
- Use case: Traditional DC, proven, widely deployed

**EVPN Multihoming:**
- Any group of leaves can share a server connection (not just pairs)
- No dedicated peer-link between leaves — EVPN handles everything
- More flexible but newer technology
- Use case: Modern DC, flexible server connectivity

**None:**
- Each leaf is standalone — no redundancy at the leaf layer
- Servers connect to only one leaf
- Use case: Lab, dev environments, or when servers handle redundancy themselves

### Real-World Example

> "I have a DC called Chennai-AZ1 with 2 spine switches. I have 2 racks of servers (2 MLAG leaf pairs) and 1 pair of border leaves connecting to the WAN."
>
> Settings: Name=`chennai-az1`, Spines=`2`, Redundancy=`MLAG`, Leaf Pairs=`3`

---

## 4. Devices

**What it is:** Per-device customization — select the exact Arista switch model, override BGP ASN, set specific interface IPs.

**Why it matters:** The other sections use "pool-based" settings (one range for all devices). This section lets you override any value for a specific switch.

### How To Use

1. Click **Refresh from Topology** — creates a card for each device
2. **Expand** a device (click the arrow)
3. Select the **Switch Model** — this auto-populates the interface table with real Ethernet names
4. Set a **custom BGP ASN** if needed (leave blank = uses the pool value from BGP section)
5. Set **Loopback0/Loopback1 IPs** if needed
6. In the interface table, type **IP addresses** for specific uplink interfaces

### Switch Model Selection

When you pick a model (e.g., `7050X3-48YC12`), the tool knows:
- Ethernet1-48 are 25G access ports (server-facing)
- Ethernet49-60 are 100G uplink ports (spine-facing)

It shows only the uplink/fabric interfaces in the table since those are the ones that need P2P IPs. Access ports are hidden because they don't get routed IPs.

If your switch model isn't listed, select **Custom** and click **+ Add Interface** to type interface names manually.

### Real-World Example

> "My spine switches are 7050CX3-32S (32x100G) but leaf1 is a 7280R3A-48C6 (48x10G + 6x100G) because that rack has older 10G servers."
>
> Expand s1-spine1 → select `7050CX3-32S`
> Expand s1-leaf1 → select `7280R3A-48C6`

---

## 5. IP Addressing

**What it is:** The IP address ranges used for the fabric's internal plumbing — the "wiring" between switches.

**Why it matters:** Every switch needs a unique identity (Loopback0), a VXLAN tunnel endpoint (Loopback1), and point-to-point links to its neighbors. This section defines the pools those IPs come from.

### Fields

| Field | What It Means | Example | Analogy |
|-------|--------------|---------|---------|
| **Loopback0 Base** | Starting IP for Router-IDs. Each switch gets a unique /32 from this range | `10.1.0.0` | Like a phone number for each switch |
| **Loopback1 Base** | Starting IP for VTEP endpoints. Each leaf gets a /32 (MLAG pairs share one) | `10.1.1.0` | The address other switches send VXLAN tunnels to |
| **P2P Link Base** | Pool of /31 subnets for spine-leaf connections | `10.1.100.0` | The "cable" IP — each end of a cable gets one IP |
| **MTU** | Maximum frame size on fabric interfaces | `9214` | Needs to be jumbo (9214) because VXLAN adds 50 bytes of overhead |
| **Leaf Uplink Start** | First Ethernet number on the leaf that connects to spines | `49` | On a 48-port switch, uplinks start at Ethernet49 |
| **Spine Downlink Start** | First Ethernet number on the spine that connects to leaves | `1` | Spine Ethernet1 goes to leaf1, Ethernet2 to leaf2, etc. |

### How IPs Are Assigned (Auto)

```
Loopback0:  Spines get .1, .2, .3...  Leaves get .11, .12, .13...
Loopback1:  Leaves get .11, .12...     MLAG pairs share the same IP
P2P Links:  Carved as /31 pairs:
            spine1-leaf1: .0/.1, spine1-leaf2: .2/.3, spine1-leaf3: .4/.5...
            spine2-leaf1: .8/.9, spine2-leaf2: .10/.11...
```

### When To Override

If you need a **specific IP on a specific interface** (not the auto-calculated one), go to the **Devices** section and set it there. The pool values here are just defaults.

### Real-World Example

> "My DC uses 172.16.x.x for fabric addressing. Control-plane pod uses 172.16.32.0, workload pod uses 172.16.36.0."
>
> Loopback0 Base: `172.16.32.0`
> Loopback1 Base: `172.16.33.0`
> P2P Link Base: `172.16.35.0`

---

## 6. BGP

**What it is:** The routing protocol that connects your spine and leaf switches. BGP is the brain of the fabric — it tells each switch how to reach every other switch.

**Why it matters:** Without BGP, switches can't find each other. It handles both the physical path (underlay) and the VXLAN/EVPN control plane (overlay).

### Fields

| Field | What It Means | Example |
|-------|--------------|---------|
| **Underlay Protocol** | eBGP (recommended) or OSPF. Determines how switches learn paths to each other | eBGP |
| **Spine ASN** | The BGP AS number shared by all spine switches | `65100` |
| **Leaf Starting ASN** | First ASN for leaves. Each MLAG pair gets its own ASN: 65101, 65102, 65103... | `65101` |
| **BFD** | Bidirectional Forwarding Detection — detects link failures in ~50ms instead of ~90 seconds | Checked |

### eBGP vs OSPF — When To Use Which

| | eBGP (Recommended) | OSPF |
|---|---|---|
| **How it works** | Each leaf pair has its own AS number. Spines pass routes between them | All switches share one AS number. OSPF handles underlay, iBGP handles overlay |
| **Scalability** | Excellent — no route-reflectors needed | Good for small fabrics, needs route-reflectors on spines |
| **Complexity** | Slightly more ASN planning | Simpler concept but more moving parts (OSPF + iBGP) |
| **Industry trend** | Standard for modern DC fabrics | Legacy, still used in some environments |
| **Use when** | Building a new DC | Migrating from an existing OSPF network |

### What Gets Generated

**On spines:** BGP with `peer-filter` for leaf ASN range, `bgp listen range` for dynamic neighbors, address-family IPv4 + EVPN

**On leaves:** BGP with explicit neighbors (spine P2P IPs for underlay, spine Loopback0s for overlay), MLAG iBGP peer if applicable

### Real-World Example

> "We have 2 spines in AS 65100, and 3 leaf pairs starting from AS 65101."
>
> When you generate, leaf pair 1 gets ASN 65101, pair 2 gets 65102, pair 3 gets 65103.
> The spines accept all leaf ASNs (65101-65103) via a peer-filter.

---

## 7. OSPF

**What it is:** An alternative underlay routing protocol to eBGP. OSPF advertises switch loopbacks and P2P links so all switches can reach each other.

**Why it matters:** If you chose OSPF as your underlay (in the BGP section), this section configures it. If you chose eBGP, this section shows "Not Active."

### Fields

| Field | What It Means | Example |
|-------|--------------|---------|
| **Process ID** | An arbitrary number identifying this OSPF instance on the switch | `100` |
| **Area** | All fabric links go in a single OSPF area (usually backbone area 0) | `0.0.0.0` |

### What Gets Generated

```
router ospf 100
   router-id 10.1.0.11
   max-lsa 12000

! On each fabric interface:
   ip ospf area 0.0.0.0
   ip ospf network point-to-point
```

---

## 8. VXLAN

**What it is:** VXLAN (Virtual Extensible LAN) creates tunnels between leaf switches. It wraps Layer 2 frames inside UDP packets so VLANs can stretch across the entire fabric.

**Why it matters:** Without VXLAN, a VLAN would be limited to one switch. With VXLAN, a server on leaf1 in VLAN 10 can talk to a server on leaf4 in VLAN 10 — even though they're on different physical switches.

### How It Works (Analogy)

Think of VXLAN as **the postal service for your VLANs**:
- Each VLAN gets a **VNI** (like a ZIP code) — e.g., VLAN 10 = VNI 10010
- Each leaf switch has a **VTEP** (like a post office) — the Loopback1 IP
- When leaf1 needs to send VLAN 10 traffic to leaf4, it wraps the frame in a VXLAN UDP packet, stamps it with VNI 10010, and sends it to leaf4's VTEP IP
- Leaf4 receives it, sees VNI 10010, and delivers it to its local VLAN 10

### What Gets Generated

```
interface Vxlan1
   vxlan source-interface Loopback1        ← VTEP source IP
   vxlan udp-port 4789                     ← standard VXLAN port
   vxlan virtual-router encapsulation mac-address mlag-system-id  ← for MLAG
   vxlan vlan 10 vni 10010                 ← VLAN 10 uses VNI 10010
   vxlan vlan 20 vni 10020                 ← VLAN 20 uses VNI 10020
   vxlan vrf PROD vni 50001                ← VRF PROD uses L3 VNI 50001
```

### Key Points
- **Source Interface: Loopback1** — this is the VTEP IP. All VXLAN tunnels originate from here
- **UDP Port: 4789** — standard IANA port for VXLAN
- **MLAG system-id** — when two leaves are MLAG'd, they share one VTEP IP. This line ensures both use the same MAC for VXLAN encapsulation
- VNI mappings come from your **VLANs** section (L2 VNIs) and **VRFs** section (L3 VNIs)

---

## 9. EVPN

**What it is:** EVPN (Ethernet VPN) is the **control plane** for VXLAN. It uses BGP to tell each leaf switch where MAC and IP addresses live across the fabric.

**Why it matters:** Without EVPN, switches would have to flood unknown traffic everywhere (like old-school networking). With EVPN, each leaf knows exactly which VTEP has which MAC address — like a smart address book.

### How It Works (Analogy)

Think of EVPN as **a shared contacts app**:
- When a server connects to leaf1 with MAC `aa:bb:cc:dd:ee:ff`, leaf1 announces it via BGP: "Hey everyone, MAC aa:bb:cc:dd:ee:ff is at my VTEP 10.1.1.11"
- All other leaves learn this and update their forwarding tables
- When leaf4 needs to reach that MAC, it already knows to send the VXLAN packet to 10.1.1.11 — no flooding needed

### EVPN Route Types

| Type | Name | What It Carries |
|------|------|----------------|
| Type-2 | MAC/IP | "MAC aa:bb:cc:dd:ee:ff with IP 10.10.10.5 is at VTEP 10.1.1.11" |
| Type-3 | IMET | "VTEP 10.1.1.11 wants to receive BUM traffic for VNI 10010" |
| Type-5 | IP Prefix | "Subnet 10.10.10.0/24 is reachable via VRF PROD at VTEP 10.1.1.11" |

### What Gets Generated

```
! Per-VLAN EVPN config (inside router bgp):
   vlan 10
      rd auto                           ← auto-generated route distinguisher
      route-target both 10010:10010     ← import/export matching
      redistribute learned              ← advertise locally learned MACs

! Per-VRF EVPN config:
   vrf PROD
      rd 10.1.0.11:50001
      route-target import evpn 50001:50001
      route-target export evpn 50001:50001
      redistribute connected
```

---

## 10. VLANs

**What it is:** VLANs split your network into separate broadcast domains. Each VLAN is an isolated "room" — devices in the same VLAN can talk directly, devices in different VLANs need a router.

**Why it matters:** You use VLANs to separate different types of traffic (data, voice, management) or different tenants/applications.

### Fields Per VLAN

| Field | What It Means | Example |
|-------|--------------|---------|
| **ID** | The VLAN number (1-4094) | `10` |
| **Name** | Descriptive name | `PROD_DATA` |
| **L2 VNI** | VXLAN identifier for this VLAN. Convention: 10000 + VLAN ID | `10010` |
| **VRF** | Which VRF this VLAN belongs to (dropdown, populated from VRFs section) | `PROD` |
| **Gateway** | The anycast gateway IP — the default gateway for servers in this VLAN | `10.10.10.1/24` |

### How To Use

1. First define your **VRFs** (in the VRFs section)
2. Click **+ Add VLAN**
3. Fill in ID, name, VNI, select the VRF, set the gateway IP
4. Repeat for each VLAN

### Real-World Example

> "My production environment needs a data VLAN and a voice VLAN."
>
> VLAN 10: `PROD_DATA`, VNI 10010, VRF PROD, Gateway 10.10.10.1/24
> VLAN 20: `PROD_VOICE`, VNI 10020, VRF PROD, Gateway 10.20.20.1/24

---

## 11. VRFs

**What it is:** VRFs (Virtual Routing and Forwarding) create separate routing tables inside one switch — like having multiple independent routers in the same box.

**Why it matters:** VRFs isolate traffic between tenants, environments, or security zones. A server in VRF "PROD" cannot reach a server in VRF "DEV" unless you explicitly allow it (route leaking).

### Fields Per VRF

| Field | What It Means | Example |
|-------|--------------|---------|
| **Name** | VRF name — used in EOS config | `PROD` |
| **L3 VNI** | VXLAN identifier for inter-subnet routing within this VRF. Convention: 50000+ | `50001` |

### L2 VNI vs L3 VNI — What's The Difference?

| | L2 VNI | L3 VNI |
|---|---|---|
| **Scope** | One per VLAN | One per VRF |
| **Purpose** | Stretch a VLAN across leaves (Layer 2) | Route between subnets across leaves (Layer 3) |
| **Example** | VLAN 10 → VNI 10010 | VRF PROD → VNI 50001 |
| **Configured in** | VLANs section | VRFs section |
| **Used when** | A server on leaf1 talks to a server on leaf4 in the same VLAN | A server in VLAN 10 talks to a server in VLAN 20 on a different leaf |

### Real-World Example

> "We have production and development environments that must be isolated."
>
> VRF PROD: L3 VNI 50001 — contains VLAN 10 (data) and VLAN 20 (voice)
> VRF DEV: L3 VNI 50002 — contains VLAN 100 (dev servers)

---

## 12. Anycast Gateway

**What it is:** An anycast gateway gives every leaf switch the **same virtual IP and MAC address** for each VLAN's SVI (Switch Virtual Interface). No matter which leaf a server connects to, its default gateway is always "local."

**Why it matters:** Traditional HSRP/VRRP has one "active" and one "standby" gateway — if the active fails, there's a switchover delay. With anycast, every leaf IS the gateway — instant failover, optimal routing, no wasted bandwidth.

### Fields

| Field | What It Means | Example |
|-------|--------------|---------|
| **Virtual-Router MAC** | The shared MAC address advertised by all leaves for SVI traffic | `00:1c:73:00:00:01` |

### How It Works

```
! On EVERY leaf switch (identical config):
ip virtual-router mac-address 00:1c:73:00:00:01

interface Vlan10
   vrf PROD
   ip address virtual 10.10.10.1/24    ← same IP on every leaf!

interface Vlan20
   vrf PROD
   ip address virtual 10.20.20.1/24    ← same IP on every leaf!
```

Servers see `10.10.10.1` as their gateway. No matter which leaf they're connected to, the gateway is always one hop away — zero failover time.

---

## 13. MLAG

**What it is:** MLAG (Multi-Chassis Link Aggregation) bonds two physical leaf switches into one logical switch. Servers dual-connect to both leaves — if one fails, traffic flows through the other.

**Why it matters:** Server-facing redundancy. Without MLAG, if a leaf switch dies, all servers on it lose connectivity. With MLAG, servers keep working because they're connected to both leaves.

### Fields

| Field | What It Means | Example |
|-------|--------------|---------|
| **Peer-link Interfaces** | Physical interfaces forming the inter-switch link between MLAG peers | `Ethernet1,Ethernet6` |
| **Port-Channel #** | The port-channel number for the peer-link bundle | `2000` |
| **MLAG Peering VLAN** | VLAN for MLAG keepalive and state sync (never used by user traffic) | `4094` |
| **MLAG iBGP VLAN** | VLAN for BGP peering between the two MLAG peers | `4093` |
| **Peer IP Base** | IP range for MLAG peering — one /31 per pair | `169.254.0.0` |
| **iBGP IP Base** | IP range for iBGP peering between peers — one /31 per pair | `169.254.1.0` |

### Why 169.254.x.x?

Link-local addresses (169.254.x.x) are used for MLAG peering because:
- They never appear in routing tables — zero risk of conflicts
- They're only valid between the two directly-connected peers
- Industry best practice recommended by Arista

### What Gets Generated

```
! VLANs for MLAG control
vlan 4093
   name MLAG_iBGP
   trunk group MLAG_PEER
vlan 4094
   name MLAG_PEER
   trunk group MLAG_PEER

! Peer-link port-channel
interface Port-Channel2000
   switchport mode trunk
   switchport trunk group MLAG_PEER

! MLAG config block
mlag configuration
   domain-id DC1_LEAF1
   local-interface Vlan4094
   peer-address 169.254.0.1          ← the other leaf's IP
   peer-link Port-Channel2000
   reload-delay mlag 300
   reload-delay non-mlag 330
```

---

## 14. EVPN Multihoming

**What it is:** A modern alternative to MLAG. Instead of a dedicated peer-link, EVPN's control plane handles multi-homing using Ethernet Segment Identifiers (ESI).

**Why it matters:** More flexible than MLAG — any set of leaves (not just pairs) can share a host connection. No peer-link overhead.

### When To Use

- **Use MLAG** if: you want proven, widely deployed redundancy
- **Use EVPN-MH** if: you need more than 2 leaves per server, or want to avoid peer-link complexity

### What Gets Generated (Example)

```
interface Port-Channel1
   switchport trunk allowed vlan 10,20
   switchport mode trunk
   evpn ethernet-segment
      identifier 0000:0101:0101:0101:0001    ← unique ESI
      route-target import 01:01:01:01:00:01
   lacp system-id 0000.0001.0000
```

---

## 15. Route Policies

**What it is:** Prefix-lists and route-maps that control what gets advertised into BGP and how routes from MLAG peers are treated.

**Why it matters:** Without route policies, BGP would advertise ALL connected routes — including management IPs, MLAG VLANs, and other internal addresses. Route policies ensure only loopback IPs (the ones other switches need) are advertised.

### Three Components

**1. Prefix-List: PL-LOOPBACKS-EVPN-OVERLAY**

Defines which IP ranges are "allowed" — matches your Loopback0 and Loopback1 subnets:

```
ip prefix-list PL-LOOPBACKS-EVPN-OVERLAY
   seq 10 permit 10.1.0.0/24 eq 32     ← match Loopback0 range
   seq 20 permit 10.1.1.0/24 eq 32     ← match Loopback1 range
```

**2. Route-Map: RM-CONN-2-BGP**

Applied to `redistribute connected` in BGP — only allows routes matching the prefix-list:

```
route-map RM-CONN-2-BGP permit 10
   match ip address prefix-list PL-LOOPBACKS-EVPN-OVERLAY
```

**3. Route-Map: RM-MLAG-PEER-IN**

Applied to the MLAG iBGP peer inbound — makes routes learned via the peer-link less preferred:

```
route-map RM-MLAG-PEER-IN permit 10
   description Make routes learned over MLAG Peer-link less preferred
   set origin incomplete
```

**Why "set origin incomplete"?** When a spine sends a route to leaf1, and leaf1 passes it to leaf2 via the MLAG iBGP peer, we want leaf2 to prefer the DIRECT route from the spine (not the one via leaf1). Setting origin to "incomplete" makes the peer-learned route less preferred.

### Fields

| Field | What It Means | Default |
|-------|--------------|---------|
| **Enable** | Toggle route policies on/off | Checked |
| **Prefix-List Name** | Name of the prefix-list | `PL-LOOPBACKS-EVPN-OVERLAY` |
| **Prefix-List Entries** | Auto-populated from your Loopback0/Loopback1 ranges. Add/edit/remove. | Based on IP Addressing |
| **Route-Map Connected** | Name of the route-map for redistribute connected | `RM-CONN-2-BGP` |
| **Route-Map MLAG Peer** | Name of the route-map for MLAG peer inbound | `RM-MLAG-PEER-IN` |

---

## 16. Static Routes

**What it is:** Manually configured routes that tell the switch where to send traffic for specific destinations.

**Why it matters:** Sometimes you need a fixed path — a default route to the internet, a route to an external network, or a backup path.

### Fields Per Route

| Field | What It Means | Example |
|-------|--------------|---------|
| **VRF** | Which VRF this route belongs to (dropdown) | `PROD` |
| **Destination** | The network you want to reach (CIDR) | `0.0.0.0/0` |
| **Next-hop** | Where to send traffic for that destination | `10.99.0.1` |

### Common Use Cases

| Route | Meaning |
|-------|---------|
| `0.0.0.0/0 → 10.99.0.1` | Default route — send all unknown traffic to this gateway (internet/WAN) |
| `10.200.0.0/16 → 10.1.50.1` | Route to a remote network via a specific next-hop |

---

## 17. Route Leaking

**What it is:** Allows traffic to flow between VRFs that are normally isolated. Using EVPN route-target import, one VRF can learn routes from another.

**Why it matters:** Sometimes isolated VRFs need to reach shared services — like DNS, NTP, or a monitoring system in a different VRF.

### How To Use

1. Add at least **2 VRFs** in the VRFs section
2. Come to Route Leaking — you'll see checkboxes for each VRF pair
3. Check the pair you want to connect (e.g., PROD ↔ DEV)

### What Gets Generated

```
! In VRF PROD — import routes from DEV:
   vrf PROD
      route-target import evpn 50002:50002    ← DEV's L3 VNI

! In VRF DEV — import routes from PROD:
   vrf DEV
      route-target import evpn 50001:50001    ← PROD's L3 VNI
```

---

## 18. Management

**What it is:** Out-of-band management configuration — how you SSH into the switches, resolve DNS names, sync clocks, and authenticate.

### Fields

| Field | What It Means | Example |
|-------|--------------|---------|
| **Management VRF** | Keep management traffic separate from production | Checked (recommended) |
| **Interface** | Management interface name | `Management0` or `Management1` |
| **Subnet Base** | Management IP range | `192.168.1.0` |
| **Prefix Length** | Subnet mask | `24` |
| **Gateway** | Default gateway for management traffic | `192.168.1.1` |
| **First Device Offset** | First device gets base + this offset | `11` → spine1 gets .11 |
| **DNS Servers** | Comma-separated DNS servers | `8.8.8.8,8.8.4.4` |
| **NTP Servers** | Comma-separated time servers | `time.google.com` |
| **STP Mode** | Spanning-tree mode | `MSTP` (recommended) |
| **Username/Password** | Local admin credentials | `admin`/`admin` |

### Important Notes

- **ATD/Lab environments** often use `Management0` (not `Management1`) and **no management VRF** — uncheck the VRF box and use `Management0`
- **NTP conflicts**: If the switch already has NTP servers configured without a VRF, adding NTP with `vrf MGMT` will cause an error. Clear the NTP field to avoid this
- **STP Mode**: MSTP is recommended for EVPN/VXLAN fabrics

---

## 19. Generated Configs

**What it is:** The output — complete EOS config files for every device.

### How To Use

1. Click **Generate Configs ▶** in the header
2. The Output section shows a tab for each device file
3. Click a device tab to see its config
4. Use the buttons:
   - **Save All to Disk** — saves to `output/<fabric>/` on your computer
   - **Download Current** — downloads the currently viewed config file
   - **Copy to Clipboard** — copies the config text

### What Each Config Contains

A complete switch config with all sections in the correct order:
```
hostname, service routing, STP, VLANs, users, VRFs,
MLAG port-channel, MLAG interfaces, P2P interfaces,
Loopback0, Loopback1, Management, SVIs (gateway IPs),
MLAG SVIs, VXLAN interface, ip virtual-router MAC,
ip routing, static routes, DNS, NTP,
prefix-lists, route-maps, MLAG config block,
OSPF (if used), BGP (underlay + overlay + EVPN + VRFs)
```

---

## 20. Deploy

**What it is:** Push your generated configs directly to CVaaS, CVP, or switches — from the GUI or CLI.

### Three Methods

**CVaaS (Cloud):**
- Creates one configlet per device in your CVaaS workspace
- Requires: CVaaS URL + service account token
- After push: review in CVaaS → Submit workspace → Change Control → Execute

**CVP (On-Prem):**
- Creates one configlet per device in CVP
- Requires: CVP URL + username + password
- After push: review in CVP → Tasks → Change Control → Execute

**eAPI (Direct — Lab Only):**
- Pushes config straight to switch running-config via HTTPS
- Requires: switch username + password
- No review step — immediate

### How To Use (GUI)

1. **Generate configs first** (they must exist before deploying)
2. Click **Deploy** in the sidebar
3. Select method (CVaaS / CVP / eAPI)
4. Enter credentials
5. Check/uncheck devices to push
6. Click **Dry Run** first (safe — no changes)
7. Click **Deploy ▶** when ready

### How To Use (CLI)

```bash
# CVP
python3 deploy.py cvp --url https://cvp-server --user admin --password pass --configs output/dc1/ --no-verify-ssl

# CVaaS
python3 deploy.py cvaas --url https://www.arista.io --token $TOKEN --configs output/dc1/

# eAPI (direct to switches)
python3 deploy.py eapi --user admin --password admin --configs output/dc1/ --no-verify-ssl

# Push only spines
python3 deploy.py cvp --url ... --user ... --password ... --configs output/dc1/ --filter spine
```

---

## 21. Per-Section Config Preview

**What it is:** Every protocol section has a **Generate** button that shows the EOS config for JUST that section — not the full device config.

### How To Use

1. Go to any section (e.g., VLANs, BGP, MLAG)
2. Scroll to the bottom — you'll see a **Config Preview** card (hidden until you click Generate)
3. Click **Generate ▶**
4. Switch the dropdown between **Leaf** and **Spine** to see both sides
5. Click **Copy** to copy the snippet

### Why It's Useful

- Learn what each section produces without generating the full config
- Compare leaf vs spine config for the same protocol
- Debug: "what does my MLAG config look like?" — just generate that section

---

## 22. Appendix: CLI Tools

> **Most users should use the GUI** (`python3 app.py`). These CLI tools exist for automation, scripting, and CI/CD pipelines.

### dc_fabric_builder.py — Terminal Wizard

```bash
python3 dc_fabric_builder.py
```

Same config generation as the GUI but through terminal prompts. Use when you don't have a browser available.

### studio_builder.py — YAML-Based Manual IP Control

```bash
python3 studio_builder.py template --name dc1 --spines 2 --leaf-pairs 2
python3 studio_builder.py build dc1_studio.yaml
```

Generates a YAML file where you set every IP explicitly. Use for scripted/automated deployments.

### deploy.py — CLI Deploy

```bash
python3 deploy.py cvp --url https://cvp-server --user admin --password pass --configs output/dc1/ --no-verify-ssl
```

Same as the GUI Deploy section but from the terminal. Use for scripting or when running headless.

---

## 23. Common Scenarios

### Scenario 1: "I just want a quick 2-spine, 4-leaf eBGP EVPN fabric"

1. Open GUI (`python3 app.py`)
2. Leave all defaults in Topology (2 spines, 2 MLAG pairs)
3. Add a VRF and 2 VLANs in the Services sections
4. Click Generate Configs ▶
5. Done — 6 device configs ready

### Scenario 2: "I need to match our existing IP scheme"

1. Fill in Topology
2. Go to **IP Addressing** — enter your specific Loopback0, Loopback1, P2P ranges
3. Go to **Devices** — override specific interface IPs that don't follow the pool
4. Generate and verify

### Scenario 3: "Some leaves are different models than others"

1. Fill in Topology
2. Go to **Devices** → Refresh from Topology
3. Expand each device → select the correct model
4. Set per-device ASN if needed
5. Generate

### Scenario 4: "I need to deploy to my CVP lab"

1. Generate configs
2. Go to **Deploy** → select CVP
3. Enter CVP URL, username, password
4. Click Dry Run → verify
5. Click Deploy
6. Go to CVP UI → Change Control → Execute

### Scenario 5: "I have a multi-site DC (site1 + site2)"

1. Configure and generate Site 1 (fabric name = `s1`)
2. Click **Save Design** to save s1's design as JSON
3. Change fabric name to `s2`, update IP ranges, generate
4. Deploy both: `deploy.py cvp --configs output/s1/` then `--configs output/s2/`

---

## 24. Troubleshooting

| Problem | Solution |
|---------|----------|
| **Can't scroll in a section** | Hard refresh: Cmd+Shift+R |
| **NTP error on CVP** | Your switch already has NTP without VRF. Clear the NTP field, or uncheck Management VRF |
| **Management1 vs Management0** | ATD labs use `Management0`. Change it in Management section |
| **"device not in inventory"** | Hostname in your config doesn't match CVP. Go to Devices section and check names match CVP inventory |
| **BGP neighbors not coming up** | Check P2P IPs match on both ends. Verify ASN is correct. Check `show ip bgp summary` |
| **MLAG not forming** | Check domain-id matches on both peers. Check peer-link is up: `show mlag` |
| **Configlet already exists** | The tool auto-updates existing configlets (doesn't duplicate) |
| **Dry run shows devices but push fails** | Check credentials. Check `--no-verify-ssl` for self-signed certs |
| **Generated config has wrong IPs** | Check the Devices section for overrides. Check IP Addressing base ranges |

---

## 25. Glossary

| Term | Definition |
|------|-----------|
| **Spine** | Backbone switch in a leaf-spine fabric — connects to all leaves, provides transit |
| **Leaf** | Access switch — connects to servers and uplinks to spines |
| **Border Leaf** | A leaf switch that also connects to external networks (WAN, internet, other DCs) |
| **MLAG** | Multi-Chassis Link Aggregation — two switches acting as one for server redundancy |
| **VTEP** | VXLAN Tunnel Endpoint — the IP address where VXLAN tunnels start/end (Loopback1) |
| **VNI** | VXLAN Network Identifier — a tunnel label. L2 VNI per VLAN, L3 VNI per VRF |
| **VRF** | Virtual Routing and Forwarding — isolated routing table inside a switch |
| **SVI** | Switch Virtual Interface — a VLAN's routed interface (e.g., interface Vlan10) |
| **Anycast** | Same IP/MAC on multiple switches simultaneously — servers always see a local gateway |
| **BFD** | Bidirectional Forwarding Detection — fast failure detection (~50ms) |
| **Route-Map** | A filter that controls which routes enter or leave BGP |
| **Prefix-List** | A list of IP ranges used by route-maps to match traffic |
| **Peer-Link** | The physical connection between two MLAG partner switches |
| **ESI** | Ethernet Segment Identifier — used in EVPN multihoming to identify shared connections |
| **ASN** | Autonomous System Number — a BGP identity number. Each leaf pair gets its own |
| **RD** | Route Distinguisher — makes EVPN routes unique per device |
| **RT** | Route Target — controls which routes are imported/exported between VRFs |
| **P2P** | Point-to-Point — a /31 link between two switches (one IP per end) |
| **Configlet** | A block of EOS config in CVP/CVaaS that gets applied to a device |
| **Change Control** | CVP/CVaaS workflow for reviewing and approving config changes before pushing to switches |
| **eAPI** | Arista's REST API on switches — push config directly via HTTPS JSON-RPC |
