#!/usr/bin/env python3
"""
Arista DC Fabric Configuration Builder
========================================
Interactive CLI tool that generates complete Arista EOS configurations
for leaf-spine data center fabrics.  No external dependencies — runs
offline with any Python 3.6+ interpreter.

Supported features
------------------
  Underlay  : eBGP  /  OSPF
  Overlay   : eBGP EVPN  /  iBGP EVPN (spines as RR)
  Encap     : VXLAN
  Redundancy: MLAG  /  EVPN Multihoming  /  None
  Services  : VRFs, VLANs, anycast gateways, static routes, route leaking
  Mgmt      : Management VRF, DNS, NTP, local user

Usage
-----
  python3 dc_fabric_builder.py               # interactive wizard
  python3 dc_fabric_builder.py --load design.json   # regenerate from saved design
"""

import argparse
import ipaddress
import json
import math
import os
import sys
from datetime import datetime

# ═══════════════════════════════════════════════════════════════════════
#  HELPERS
# ═══════════════════════════════════════════════════════════════════════

def _prompt(msg, default=None):
    tag = f" [{default}]" if default is not None else ""
    val = input(f"  {msg}{tag}: ").strip()
    if not val and default is not None:
        return str(default)
    return val

def _prompt_int(msg, default, low=1, high=4294967295):
    while True:
        raw = _prompt(msg, default)
        try:
            n = int(raw)
            if low <= n <= high:
                return n
            print(f"    ↳ enter a number between {low} and {high}")
        except ValueError:
            print("    ↳ enter a valid integer")

def _prompt_choice(msg, options, default=1):
    """options = [(key, label), …]  — returns key"""
    print(f"\n  {msg}")
    for i, (_k, label) in enumerate(options, 1):
        star = "  ← default" if i == default else ""
        print(f"    {i}) {label}{star}")
    while True:
        raw = _prompt("Choice", default)
        try:
            n = int(raw)
            if 1 <= n <= len(options):
                return options[n - 1][0]
        except ValueError:
            pass
        print(f"    ↳ enter 1–{len(options)}")

def _prompt_yn(msg, default=True):
    hint = "Y/n" if default else "y/N"
    raw = input(f"  {msg} [{hint}]: ").strip()
    if not raw:
        return default
    return raw.lower().startswith("y")

def _banner(title):
    w = 60
    print("\n" + "=" * w)
    print(f"  {title}")
    print("=" * w)

def _section(title):
    print(f"\n{'─' * 56}\n  {title}\n{'─' * 56}")

def ip_add(base, offset):
    return str(ipaddress.IPv4Address(base) + offset)

def _covering_prefix(base, num_addrs):
    if num_addrs <= 1:
        return f"{base}/32"
    bits = math.ceil(math.log2(num_addrs))
    plen = 32 - bits
    net = ipaddress.IPv4Network(f"{base}/{plen}", strict=False)
    return str(net)


# ═══════════════════════════════════════════════════════════════════════
#  PER-DEVICE OVERRIDE HELPERS
# ═══════════════════════════════════════════════════════════════════════

def _ovr(hostname, field, default, d):
    """Return per-device override or pool-calculated default."""
    return d.get("device_overrides", {}).get(hostname, {}).get(field, default)

def _ovr_iface_ip(hostname, iface_name, default_ip, d):
    """Return per-interface IP override or pool-calculated default."""
    return (d.get("device_overrides", {})
             .get(hostname, {})
             .get("interfaces", {})
             .get(iface_name, {})
             .get("ip", default_ip))

def _ovr_iface_desc(hostname, iface_name, default_desc, d):
    """Return per-interface description override or default."""
    return (d.get("device_overrides", {})
             .get(hostname, {})
             .get("interfaces", {})
             .get(iface_name, {})
             .get("desc", default_desc))


# ═══════════════════════════════════════════════════════════════════════
#  DEVICE-INFO HELPERS (pure functions over the design dict)
# ═══════════════════════════════════════════════════════════════════════

def _total_leaves(d):
    if d["redundancy"] == "mlag":
        return d["num_leaf_pairs"] * 2
    return d["num_leaves"]

def _spine_name(idx, d):
    return f"{d['fabric_name']}-spine{idx + 1}"

def _leaf_name(idx, d):
    if d["redundancy"] == "mlag":
        pair = idx // 2 + 1
        side = "a" if idx % 2 == 0 else "b"
        return f"{d['fabric_name']}-leaf{pair}{side}"
    return f"{d['fabric_name']}-leaf{idx + 1}"

def _spine_lo0(idx, d):
    return ip_add(d["lo0_base"], idx + 1)

def _leaf_lo0(idx, d):
    return ip_add(d["lo0_base"], 11 + idx)

def _leaf_lo1(idx, d):
    if d["redundancy"] == "mlag":
        pair = idx // 2
        return ip_add(d["lo1_base"], 11 + pair)
    return ip_add(d["lo1_base"], 11 + idx)

def _leaf_asn(idx, d):
    if d["underlay"] == "ospf":
        return d["fabric_asn"]
    if d["redundancy"] == "mlag":
        return d["leaf_asn_start"] + idx // 2
    return d["leaf_asn_start"] + idx

def _p2p_ips(spine_idx, leaf_idx, d):
    total = _total_leaves(d)
    offset = (spine_idx * total + leaf_idx) * 2
    return ip_add(d["p2p_base"], offset), ip_add(d["p2p_base"], offset + 1)

def _mlag_peer_ips(pair_idx, d):
    base = d["mlag_peer_base"]
    return ip_add(base, pair_idx * 2), ip_add(base, pair_idx * 2 + 1)

def _mlag_ibgp_ips(pair_idx, d):
    base = d["mlag_ibgp_base"]
    return ip_add(base, pair_idx * 2), ip_add(base, pair_idx * 2 + 1)

def _mgmt_ip(device_order, d):
    return ip_add(d["mgmt_base"], d["mgmt_start_offset"] + device_order)

def _max_leaf_asn(d):
    if d["underlay"] == "ospf":
        return d["fabric_asn"]
    if d["redundancy"] == "mlag":
        return d["leaf_asn_start"] + d["num_leaf_pairs"] - 1
    return d["leaf_asn_start"] + d["num_leaves"] - 1


# ═══════════════════════════════════════════════════════════════════════
#  INTERACTIVE WIZARD
# ═══════════════════════════════════════════════════════════════════════

def _collect_basics(d):
    _section("Step 1 / 6 — Fabric Basics")
    d["fabric_name"] = _prompt("Fabric name", "dc1")
    d["num_spines"] = _prompt_int("Number of spine switches", 2, 1, 8)

    d["redundancy"] = _prompt_choice(
        "Leaf redundancy model:",
        [("mlag",    "MLAG — paired leaves, traditional"),
         ("evpn-mh", "EVPN Multihoming — ESI-based, flexible grouping"),
         ("none",    "None — single-attached hosts")],
    )

    if d["redundancy"] == "mlag":
        d["num_leaf_pairs"] = _prompt_int("Number of leaf MLAG pairs", 2, 1, 32)
        d["num_leaves"] = d["num_leaf_pairs"] * 2
        print(f"    → {d['num_leaves']} leaf switches "
              f"({d['num_leaf_pairs']} pairs)")
    else:
        d["num_leaves"] = _prompt_int("Number of leaf switches", 4, 1, 64)
        d["num_leaf_pairs"] = 0


def _collect_underlay(d):
    _section("Step 2 / 6 — Underlay & Overlay")
    d["underlay"] = _prompt_choice(
        "Underlay routing protocol:",
        [("ebgp", "eBGP  (recommended for scalable fabrics)"),
         ("ospf", "OSPF  (simpler, good for small fabrics)")],
    )

    if d["underlay"] == "ebgp":
        d["spine_asn"]      = _prompt_int("Spine ASN", 65000)
        d["leaf_asn_start"] = _prompt_int("Leaf starting ASN (one per pair/leaf)", 65001)
        d["overlay"] = "ebgp"
        max_asn = _max_leaf_asn(d)
        print(f"    → Leaf ASN range: {d['leaf_asn_start']}–{max_asn}")
        print(f"    → Overlay: eBGP EVPN")
    else:
        d["fabric_asn"] = _prompt_int("Fabric BGP ASN (single ASN, iBGP)", 65000)
        d["spine_asn"]  = d["fabric_asn"]
        d["leaf_asn_start"] = d["fabric_asn"]
        d["ospf_process_id"] = _prompt_int("OSPF process ID", 100, 1, 65535)
        d["ospf_area"]       = _prompt("OSPF area", "0.0.0.0")
        d["overlay"] = "ibgp"
        print(f"    → Overlay: iBGP EVPN (spines as route-reflectors)")

    d["lo0_base"] = _prompt("Loopback0 (Router-ID) base", "10.0.0.0")
    d["lo1_base"] = _prompt("Loopback1 (VTEP) base", "10.0.1.0")
    d["p2p_base"] = _prompt("P2P link base (/31s)", "10.0.100.0")
    d["mtu"]      = _prompt_int("Fabric interface MTU", 9214, 1500, 9214)
    d["bfd"]      = _prompt_yn("Enable BFD on fabric links?", True)

    print("\n  Computed addressing:")
    print(f"    Spines Lo0: ", end="")
    for i in range(d["num_spines"]):
        print(_spine_lo0(i, d), end="  ")
    print()
    tl = _total_leaves(d)
    show = min(tl, 6)
    print(f"    Leaves Lo0: ", end="")
    for i in range(show):
        print(_leaf_lo0(i, d), end="  ")
    if tl > show:
        print("…")
    else:
        print()


def _collect_interfaces(d):
    _section("Step 3 / 6 — Interface Mapping")
    d["leaf_uplink_start"]   = _prompt_int(
        "Leaf uplink start Ethernet# (to spines)", 49, 1, 200)
    d["spine_downlink_start"] = _prompt_int(
        "Spine downlink start Ethernet# (to leaves)", 1, 1, 200)


def _collect_redundancy(d):
    if d["redundancy"] == "mlag":
        _section("Step 4 / 6 — MLAG Configuration")
        raw = _prompt("Peer-link interfaces (comma-sep)", "Ethernet53,Ethernet54")
        d["mlag_interfaces"] = [s.strip() for s in raw.split(",")]
        d["mlag_po"]         = _prompt_int("Peer-link Port-Channel #", 2000, 1, 9999)
        d["mlag_vlan"]       = _prompt_int("MLAG peering VLAN", 4094, 2, 4094)
        d["mlag_ibgp_vlan"]  = _prompt_int("MLAG iBGP VLAN", 4093, 2, 4094)
        d["mlag_peer_base"]  = _prompt("MLAG peer IP base (/31 per pair)", "169.254.0.0")
        d["mlag_ibgp_base"]  = _prompt("MLAG iBGP IP base (/31 per pair)", "169.254.1.0")

    elif d["redundancy"] == "evpn-mh":
        _section("Step 4 / 6 — EVPN Multihoming")
        d["evpn_mh_mac_base"] = _prompt(
            "LACP system-id base (last byte increments per ES)", "0000.0001.0000")
        print("    → ESI auto-generated per port-channel example")
    else:
        _section("Step 4 / 6 — Redundancy")
        print("  No redundancy selected — skipping.")


def _collect_services(d):
    _section("Step 5 / 6 — Tenant Services (VRFs / VLANs / Gateways)")
    d["anycast_mac"] = _prompt("Virtual-router MAC (anycast)", "00:1c:73:00:00:01")
    d["vrfs"]  = []
    d["vlans"] = []

    print("\n  Define VRFs and their VLANs.  Leave VRF name empty to finish.\n")
    while True:
        vrf_name = _prompt("VRF name (empty = done)", "")
        if not vrf_name:
            if not d["vrfs"]:
                if _prompt_yn("No VRFs defined. Continue without tenant services?", False):
                    break
                continue
            break

        vrf_vni = _prompt_int(
            f"  L3 VNI for '{vrf_name}'", 50001 + len(d["vrfs"]), 1, 16777215)
        vrf = {"name": vrf_name, "vni": vrf_vni, "static_routes": []}

        print(f"\n    VLANs for VRF '{vrf_name}' (empty ID = done):")
        while True:
            vid_raw = _prompt("    VLAN ID", "")
            if not vid_raw:
                break
            try:
                vid = int(vid_raw)
            except ValueError:
                print("      ↳ invalid number"); continue
            vname = _prompt(f"    VLAN {vid} name", f"{vrf_name}_{vid}")
            vvni  = _prompt_int(f"    VLAN {vid} L2 VNI", 10000 + vid, 1, 16777215)
            vgw   = _prompt(f"    VLAN {vid} anycast gateway (CIDR)",
                            f"10.{vid}.{vid}.1/24")
            d["vlans"].append({
                "id": vid, "name": vname, "vni": vvni,
                "vrf": vrf_name, "gateway": vgw,
            })

        if _prompt_yn(f"  Add static routes for '{vrf_name}'?", False):
            while True:
                dest = _prompt("    Destination CIDR (empty = done)", "")
                if not dest:
                    break
                nh = _prompt("    Next-hop IP", "")
                if nh:
                    vrf["static_routes"].append({"dest": dest, "nexthop": nh})

        d["vrfs"].append(vrf)

    d["route_leaking"] = []
    if len(d["vrfs"]) >= 2:
        if _prompt_yn("Enable inter-VRF route leaking (EVPN RT import)?", False):
            for i, v1 in enumerate(d["vrfs"]):
                for v2 in d["vrfs"][i + 1:]:
                    if _prompt_yn(
                        f"  Leak between '{v1['name']}' ↔ '{v2['name']}'?", False):
                        d["route_leaking"].append([v1["name"], v2["name"]])


def _collect_management(d):
    _section("Step 6 / 6 — Management & Access")
    d["mgmt_vrf"]       = _prompt_yn("Use management VRF (MGMT)?", True)
    d["mgmt_interface"]  = _prompt("Management interface name", "Management1")
    d["mgmt_base"]       = _prompt("Management subnet base", "192.168.1.0")
    d["mgmt_mask"]       = _prompt_int("Management prefix length", 24, 8, 30)
    d["mgmt_gateway"]    = _prompt("Management default gateway", "192.168.1.1")
    d["mgmt_start_offset"] = _prompt_int(
        "First device IP offset (e.g. 11 → x.x.x.11)", 11, 1, 254)

    raw_dns = _prompt("DNS servers (comma-sep)", "8.8.8.8,8.8.4.4")
    d["dns_servers"] = [s.strip() for s in raw_dns.split(",") if s.strip()]

    raw_ntp = _prompt("NTP servers (comma-sep)", "time.google.com")
    d["ntp_servers"] = [s.strip() for s in raw_ntp.split(",") if s.strip()]

    d["stp_mode"] = _prompt_choice(
        "Spanning-tree mode:",
        [("mstp",       "MSTP (recommended)"),
         ("rapid-pvst", "Rapid-PVST+"),
         ("none",       "Disable STP")],
    )

    d["local_user"]     = _prompt("Local username", "admin")
    d["local_password"] = _prompt("Local password (hashed by switch at boot)", "admin")


def run_wizard():
    _banner("ARISTA DC FABRIC CONFIGURATION BUILDER")
    print("  Answer the prompts below.  Press Enter to accept defaults [in brackets].")
    print("  Your design is saved as JSON so you can tweak and regenerate later.")
    d = {}
    _collect_basics(d)
    _collect_underlay(d)
    _collect_interfaces(d)
    _collect_redundancy(d)
    _collect_services(d)
    _collect_management(d)
    return d


# ═══════════════════════════════════════════════════════════════════════
#  CONFIG GENERATION
# ═══════════════════════════════════════════════════════════════════════

def _L(lines, *texts):
    """Append one or more lines."""
    for t in texts:
        lines.append(t)

def _blank(lines):
    lines.append("!")


# ────────────────── SPINE ──────────────────

def gen_spine(si, d):
    """Generate full EOS config for spine *si* (0-based)."""
    lines = []
    hostname = _spine_name(si, d)
    lo0 = _ovr(hostname, "loopback0", _spine_lo0(si, d), d)
    tl  = _total_leaves(d)
    asn = _ovr(hostname, "bgp_asn", d["spine_asn"], d)
    model = _ovr(hostname, "model", "", d)

    # --- header ---
    _L(lines,
       f"! ════════════════════════════════════════════",
       f"! {hostname}",
       f"! Role : spine" + (f"  |  Model : {model}" if model else ""),
       f"! ════════════════════════════════════════════",
       f"!",
       f"hostname {hostname}",)
    _blank(lines)
    _L(lines, "service routing protocols model multi-agent")
    _blank(lines)

    # --- STP ---
    if d["stp_mode"] != "none":
        _L(lines, f"spanning-tree mode {d['stp_mode']}")
    else:
        _L(lines, "no spanning-tree vlan-id 1-4094")
    _blank(lines)

    # --- user ---
    _L(lines,
       f"username {d['local_user']} privilege 15 role network-admin "
       f"secret {d['local_password']}")
    _blank(lines)

    # --- VRFs ---
    if d["mgmt_vrf"]:
        _L(lines, "vrf instance MGMT")
        _blank(lines)

    # --- Loopback0 ---
    _L(lines,
       "interface Loopback0",
       "   description Router-ID",
       f"   ip address {lo0}/32")
    if d["underlay"] == "ospf":
        _L(lines,
           f"   ip ospf area {d['ospf_area']}")
    _blank(lines)

    # --- P2P interfaces ---
    for li in range(tl):
        default_sp, default_lf = _p2p_ips(si, li, d)
        eth = d["spine_downlink_start"] + li
        iface = f"Ethernet{eth}"
        rname = _leaf_name(li, d)
        sp_ip = _ovr_iface_ip(hostname, iface, default_sp, d)
        desc  = _ovr_iface_desc(hostname, iface, f"P2P-to-{rname}", d)
        _L(lines,
           f"interface {iface}",
           f"   description {desc}",
           f"   mtu {d['mtu']}",
           "   no switchport",
           f"   ip address {sp_ip}/31")
        if d["underlay"] == "ospf":
            _L(lines,
               f"   ip ospf area {d['ospf_area']}",
               "   ip ospf network point-to-point")
        if d.get("bfd"):
            if d["underlay"] == "ospf":
                _L(lines, "   ip ospf bfd")
        _blank(lines)

    # --- Management ---
    mgmt_order = si
    mip = _mgmt_ip(mgmt_order, d)
    _L(lines, f"interface {d['mgmt_interface']}")
    if d["mgmt_vrf"]:
        _L(lines, "   vrf MGMT")
    _L(lines, f"   ip address {mip}/{d['mgmt_mask']}")
    _blank(lines)

    # --- ip routing ---
    _L(lines, "ip routing")
    if d["mgmt_vrf"]:
        _L(lines, "ip routing vrf MGMT")
    _blank(lines)

    # --- static routes ---
    if d["mgmt_vrf"]:
        _L(lines, f"ip route vrf MGMT 0.0.0.0/0 {d['mgmt_gateway']}")
        _blank(lines)

    # --- DNS / NTP ---
    vrf_tag = " vrf MGMT" if d["mgmt_vrf"] else ""
    for srv in d["dns_servers"]:
        _L(lines, f"ip name-server{vrf_tag} {srv}")
    _blank(lines)
    for srv in d["ntp_servers"]:
        _L(lines, f"ntp server{vrf_tag} {srv}")
    _blank(lines)

    # --- OSPF ---
    if d["underlay"] == "ospf":
        _L(lines,
           f"router ospf {d['ospf_process_id']}",
           f"   router-id {lo0}",
           f"   max-lsa 12000")
        _blank(lines)

    # --- BGP ---
    if d["underlay"] == "ebgp":
        # peer-filter
        min_asn = d["leaf_asn_start"]
        max_asn = _max_leaf_asn(d)
        _L(lines,
           "peer-filter LEAF_ASN_RANGE",
           f"   10 match {min_asn}-{max_asn} result accept")
        _blank(lines)

    _L(lines,
       f"router bgp {asn}",
       f"   router-id {lo0}",
       "   no bgp default ipv4-unicast",
       "   maximum-paths 4 ecmp 4")
    if d["underlay"] == "ebgp":
        _L(lines, "   bgp bestpath as-path multipath-relax")
    _L(lines, "   !")

    if d["underlay"] == "ebgp":
        # --- underlay peer group ---
        _L(lines,
           "   neighbor LEAF_UNDERLAY peer group",
           "   neighbor LEAF_UNDERLAY send-community extended",
           "   neighbor LEAF_UNDERLAY maximum-routes 12000")
        if d.get("bfd"):
            _L(lines, "   neighbor LEAF_UNDERLAY bfd")
        _L(lines, "   !")

        # --- overlay peer group ---
        _L(lines,
           "   neighbor LEAF_OVERLAY peer group",
           "   neighbor LEAF_OVERLAY update-source Loopback0",
           "   neighbor LEAF_OVERLAY ebgp-multihop 3",
           "   neighbor LEAF_OVERLAY send-community extended",
           "   neighbor LEAF_OVERLAY maximum-routes 0")
        _L(lines, "   !")

        # dynamic listen ranges
        p2p_range = _covering_prefix(d["p2p_base"],
                                     d["num_spines"] * tl * 2)
        lo_range  = _covering_prefix(d["lo0_base"], 11 + tl)
        _L(lines,
           f"   bgp listen range {p2p_range} peer-group LEAF_UNDERLAY "
           f"peer-filter LEAF_ASN_RANGE",
           f"   bgp listen range {lo_range} peer-group LEAF_OVERLAY "
           f"peer-filter LEAF_ASN_RANGE",
           "   !")

        # address families
        _L(lines,
           "   address-family ipv4",
           "      neighbor LEAF_UNDERLAY activate",
           "      redistribute connected",
           "   !",
           "   address-family evpn",
           "      neighbor LEAF_OVERLAY activate")

    else:
        # iBGP overlay — explicit neighbors, route-reflector
        _L(lines,
           "   neighbor LEAF_OVERLAY peer group",
           f"   neighbor LEAF_OVERLAY remote-as {asn}",
           "   neighbor LEAF_OVERLAY update-source Loopback0",
           "   neighbor LEAF_OVERLAY route-reflector-client",
           "   neighbor LEAF_OVERLAY send-community extended",
           "   neighbor LEAF_OVERLAY maximum-routes 0")
        if d.get("bfd"):
            _L(lines, "   neighbor LEAF_OVERLAY bfd")
        _L(lines, "   !")
        for li in range(tl):
            _L(lines, f"   neighbor {_leaf_lo0(li, d)} peer group LEAF_OVERLAY")
        _L(lines, "   !",
           "   address-family evpn",
           "      neighbor LEAF_OVERLAY activate")

    _blank(lines)
    _L(lines, "end")
    return "\n".join(lines) + "\n"


# ────────────────── LEAF ──────────────────

def gen_leaf(li, d):
    """Generate full EOS config for leaf *li* (0-based)."""
    lines = []
    hostname = _leaf_name(li, d)
    lo0 = _ovr(hostname, "loopback0", _leaf_lo0(li, d), d)
    lo1 = _ovr(hostname, "loopback1", _leaf_lo1(li, d), d)
    asn = _ovr(hostname, "bgp_asn", _leaf_asn(li, d), d)
    tl  = _total_leaves(d)
    model = _ovr(hostname, "model", "", d)

    is_mlag    = d["redundancy"] == "mlag"
    is_mh      = d["redundancy"] == "evpn-mh"
    is_leaf_a  = (li % 2 == 0) if is_mlag else None
    pair_idx   = li // 2 if is_mlag else None

    # --- header ---
    _L(lines,
       f"! ════════════════════════════════════════════",
       f"! {hostname}",
       f"! Role : leaf" + (f"  |  Model : {model}" if model else ""),)
    if is_mlag:
        peer = _leaf_name(li + 1 if is_leaf_a else li - 1, d)
        _L(lines, f"! MLAG peer : {peer}")
    _L(lines,
       f"! ════════════════════════════════════════════",
       "!",
       f"hostname {hostname}")
    _blank(lines)
    _L(lines, "service routing protocols model multi-agent")
    _blank(lines)

    # --- STP ---
    if d["stp_mode"] != "none":
        _L(lines, f"spanning-tree mode {d['stp_mode']}")
        if is_mlag:
            _L(lines,
               f"no spanning-tree vlan-id {d['mlag_ibgp_vlan']}-{d['mlag_vlan']}")
    else:
        _L(lines, "no spanning-tree vlan-id 1-4094")
    _blank(lines)

    # --- VLANs ---
    for v in d["vlans"]:
        _L(lines, f"vlan {v['id']}", f"   name {v['name']}")
        _blank(lines)

    if is_mlag:
        _L(lines,
           f"vlan {d['mlag_ibgp_vlan']}",
           "   name MLAG_iBGP",
           "   trunk group MLAG_PEER")
        _blank(lines)
        _L(lines,
           f"vlan {d['mlag_vlan']}",
           "   name MLAG_PEER",
           "   trunk group MLAG_PEER")
        _blank(lines)

    # --- user ---
    _L(lines,
       f"username {d['local_user']} privilege 15 role network-admin "
       f"secret {d['local_password']}")
    _blank(lines)

    # --- VRFs ---
    if d["mgmt_vrf"]:
        _L(lines, "vrf instance MGMT")
        _blank(lines)
    for vrf in d["vrfs"]:
        _L(lines, f"vrf instance {vrf['name']}")
        _blank(lines)

    # --- MLAG port-channel ---
    if is_mlag:
        _L(lines,
           f"interface Port-Channel{d['mlag_po']}",
           "   description MLAG_PEER_LINK",
           "   switchport mode trunk",
           "   switchport trunk group MLAG_PEER")
        _blank(lines)

    # --- MLAG member interfaces ---
    if is_mlag:
        peer_name = _leaf_name(li + 1 if is_leaf_a else li - 1, d)
        for iface in d["mlag_interfaces"]:
            _L(lines,
               f"interface {iface}",
               f"   description MLAG-PEER-{peer_name}",
               f"   channel-group {d['mlag_po']} mode active")
            _blank(lines)

    # --- P2P uplinks to spines ---
    for si in range(d["num_spines"]):
        default_sp, default_lf = _p2p_ips(si, li, d)
        eth = d["leaf_uplink_start"] + si
        iface = f"Ethernet{eth}"
        sname = _spine_name(si, d)
        lf_ip = _ovr_iface_ip(hostname, iface, default_lf, d)
        desc  = _ovr_iface_desc(hostname, iface, f"P2P-to-{sname}", d)
        _L(lines,
           f"interface {iface}",
           f"   description {desc}",
           f"   mtu {d['mtu']}",
           "   no switchport",
           f"   ip address {lf_ip}/31")
        if d["underlay"] == "ospf":
            _L(lines,
               f"   ip ospf area {d['ospf_area']}",
               "   ip ospf network point-to-point")
            if d.get("bfd"):
                _L(lines, "   ip ospf bfd")
        _blank(lines)

    # --- Loopback0 ---
    _L(lines,
       "interface Loopback0",
       "   description Router-ID",
       f"   ip address {lo0}/32")
    if d["underlay"] == "ospf":
        _L(lines, f"   ip ospf area {d['ospf_area']}")
    _blank(lines)

    # --- Loopback1 ---
    _L(lines,
       "interface Loopback1",
       "   description VTEP",
       f"   ip address {lo1}/32")
    if d["underlay"] == "ospf":
        _L(lines, f"   ip ospf area {d['ospf_area']}")
    _blank(lines)

    # --- Management ---
    mgmt_order = d["num_spines"] + li
    mip = _mgmt_ip(mgmt_order, d)
    _L(lines, f"interface {d['mgmt_interface']}")
    if d["mgmt_vrf"]:
        _L(lines, "   vrf MGMT")
    _L(lines, f"   ip address {mip}/{d['mgmt_mask']}")
    _blank(lines)

    # --- SVIs (tenant gateways) ---
    for v in d["vlans"]:
        _L(lines,
           f"interface Vlan{v['id']}",
           f"   description {v['name']}",
           f"   vrf {v['vrf']}",
           f"   ip address virtual {v['gateway']}")
        _blank(lines)

    # --- MLAG SVIs ---
    if is_mlag:
        # iBGP peering VLAN
        ibgp_a, ibgp_b = _mlag_ibgp_ips(pair_idx, d)
        my_ibgp   = ibgp_a if is_leaf_a else ibgp_b
        _L(lines,
           f"interface Vlan{d['mlag_ibgp_vlan']}",
           "   description MLAG_iBGP_Peering",
           "   no autostate",
           f"   ip address {my_ibgp}/31")
        _blank(lines)

        # MLAG peer VLAN
        peer_a, peer_b = _mlag_peer_ips(pair_idx, d)
        my_peer  = peer_a if is_leaf_a else peer_b
        _L(lines,
           f"interface Vlan{d['mlag_vlan']}",
           "   description MLAG_Peer",
           "   no autostate",
           f"   ip address {my_peer}/31")
        _blank(lines)

    # --- VXLAN ---
    _L(lines,
       "interface Vxlan1",
       "   vxlan source-interface Loopback1",
       "   vxlan udp-port 4789")
    if is_mlag:
        _L(lines, "   vxlan virtual-router encapsulation mac-address mlag-system-id")
    for v in d["vlans"]:
        _L(lines, f"   vxlan vlan {v['id']} vni {v['vni']}")
    for vrf in d["vrfs"]:
        _L(lines, f"   vxlan vrf {vrf['name']} vni {vrf['vni']}")
    _blank(lines)

    # --- ip virtual-router mac ---
    if d["vlans"]:
        _L(lines, f"ip virtual-router mac-address {d['anycast_mac']}")
        _blank(lines)

    # --- ip routing ---
    _L(lines, "ip routing")
    if d["mgmt_vrf"]:
        _L(lines, "ip routing vrf MGMT")
    for vrf in d["vrfs"]:
        _L(lines, f"ip routing vrf {vrf['name']}")
    _blank(lines)

    # --- static routes ---
    if d["mgmt_vrf"]:
        _L(lines, f"ip route vrf MGMT 0.0.0.0/0 {d['mgmt_gateway']}")
    for vrf in d["vrfs"]:
        for sr in vrf["static_routes"]:
            _L(lines, f"ip route vrf {vrf['name']} {sr['dest']} {sr['nexthop']}")
    _blank(lines)

    # --- DNS / NTP ---
    vrf_tag = " vrf MGMT" if d["mgmt_vrf"] else ""
    for srv in d["dns_servers"]:
        _L(lines, f"ip name-server{vrf_tag} {srv}")
    _blank(lines)
    for srv in d["ntp_servers"]:
        _L(lines, f"ntp server{vrf_tag} {srv}")
    _blank(lines)

    # --- MLAG config block ---
    if is_mlag:
        peer_a, peer_b = _mlag_peer_ips(pair_idx, d)
        remote_peer = peer_b if is_leaf_a else peer_a
        domain = f"{d['fabric_name'].upper()}_LEAF{pair_idx + 1}"
        _L(lines,
           "mlag configuration",
           f"   domain-id {domain}",
           f"   local-interface Vlan{d['mlag_vlan']}",
           f"   peer-address {remote_peer}",
           f"   peer-link Port-Channel{d['mlag_po']}",
           "   reload-delay mlag 300",
           "   reload-delay non-mlag 330")
        _blank(lines)

    # --- OSPF ---
    if d["underlay"] == "ospf":
        _L(lines,
           f"router ospf {d['ospf_process_id']}",
           f"   router-id {lo0}",
           "   max-lsa 12000")
        _blank(lines)

    # --- Route Policies (prefix-lists + route-maps) ---
    rp = d.get("route_policies", {})
    pl_entries = rp.get("prefix_list_entries", [])
    if not pl_entries:
        pl_entries = [
            {"seq": 10, "prefix": f"{d['lo0_base']}/24", "match": "eq 32"},
        ]
        if d.get("lo1_base"):
            pl_entries.append(
                {"seq": 20, "prefix": f"{d['lo1_base']}/24", "match": "eq 32"})

    pl_name = rp.get("prefix_list_name", "PL-LOOPBACKS-EVPN-OVERLAY")
    rm_conn = rp.get("route_map_connected", "RM-CONN-2-BGP")
    rm_mlag = rp.get("route_map_mlag_peer", "RM-MLAG-PEER-IN")

    if rp.get("enabled", True):
        _L(lines, f"ip prefix-list {pl_name}")
        for entry in pl_entries:
            _L(lines,
               f"   seq {entry['seq']} permit {entry['prefix']} {entry.get('match','eq 32')}")
        _blank(lines)

        _L(lines,
           f"route-map {rm_conn} permit 10",
           f"   match ip address prefix-list {pl_name}")
        _blank(lines)

        if is_mlag:
            _L(lines,
               f"route-map {rm_mlag} permit 10",
               "   description Make routes learned over MLAG Peer-link less preferred on spines to ensure optimal routing",
               "   set origin incomplete")
            _blank(lines)

    # ═══════ BGP ═══════
    _L(lines,
       f"router bgp {asn}",
       f"   router-id {lo0}",
       "   no bgp default ipv4-unicast",
       "   maximum-paths 4 ecmp 4",
       "   !")

    # ── underlay peer group (eBGP only) ──
    if d["underlay"] == "ebgp":
        _L(lines,
           "   neighbor SPINE_UNDERLAY peer group",
           f"   neighbor SPINE_UNDERLAY remote-as {d['spine_asn']}",
           "   neighbor SPINE_UNDERLAY send-community extended",
           "   neighbor SPINE_UNDERLAY maximum-routes 12000")
        if d.get("bfd"):
            _L(lines, "   neighbor SPINE_UNDERLAY bfd")
        # explicit underlay neighbors
        for si in range(d["num_spines"]):
            sp_ip, _ = _p2p_ips(si, li, d)
            _L(lines, f"   neighbor {sp_ip} peer group SPINE_UNDERLAY")
        _L(lines, "   !")

    # ── overlay peer group ──
    if d["overlay"] == "ebgp":
        _L(lines,
           "   neighbor SPINE_OVERLAY peer group",
           f"   neighbor SPINE_OVERLAY remote-as {d['spine_asn']}",
           "   neighbor SPINE_OVERLAY update-source Loopback0",
           "   neighbor SPINE_OVERLAY ebgp-multihop 3",
           "   neighbor SPINE_OVERLAY send-community extended",
           "   neighbor SPINE_OVERLAY maximum-routes 0")
    else:
        _L(lines,
           "   neighbor SPINE_OVERLAY peer group",
           f"   neighbor SPINE_OVERLAY remote-as {asn}",
           "   neighbor SPINE_OVERLAY update-source Loopback0",
           "   neighbor SPINE_OVERLAY send-community extended",
           "   neighbor SPINE_OVERLAY maximum-routes 0")
    if d.get("bfd"):
        _L(lines, "   neighbor SPINE_OVERLAY bfd")
    for si in range(d["num_spines"]):
        _L(lines,
           f"   neighbor {_spine_lo0(si, d)} peer group SPINE_OVERLAY")
    _L(lines, "   !")

    # ── MLAG iBGP peer ──
    if is_mlag:
        ibgp_a, ibgp_b = _mlag_ibgp_ips(pair_idx, d)
        remote_ibgp = ibgp_b if is_leaf_a else ibgp_a
        _L(lines,
           "   neighbor MLAG_PEER peer group",
           f"   neighbor MLAG_PEER remote-as {asn}",
           "   neighbor MLAG_PEER next-hop-self",
           "   neighbor MLAG_PEER send-community extended",
           "   neighbor MLAG_PEER maximum-routes 12000",
           f"   neighbor {remote_ibgp} peer group MLAG_PEER",
           "   !")

    # ── EVPN per-VLAN ──
    for v in d["vlans"]:
        _L(lines,
           f"   vlan {v['id']}",
           "      rd auto",
           f"      route-target both {v['vni']}:{v['vni']}",
           "      redistribute learned",
           "   !")

    # ── address-family ipv4 ──
    rp_enabled = d.get("route_policies", {}).get("enabled", True)
    rm_conn_name = d.get("route_policies", {}).get("route_map_connected", "RM-CONN-2-BGP")
    rm_mlag_name = d.get("route_policies", {}).get("route_map_mlag_peer", "RM-MLAG-PEER-IN")
    redist_cmd = f"      redistribute connected route-map {rm_conn_name}" if rp_enabled else "      redistribute connected"

    if d["underlay"] == "ebgp" or is_mlag:
        _L(lines, "   address-family ipv4")
        if d["underlay"] == "ebgp":
            _L(lines,
               "      neighbor SPINE_UNDERLAY activate",
               redist_cmd)
        if is_mlag:
            _L(lines, "      neighbor MLAG_PEER activate")
            if rp_enabled:
                _L(lines, f"      neighbor MLAG_PEER route-map {rm_mlag_name} in")
        _L(lines, "   !")

    # ── address-family evpn ──
    _L(lines,
       "   address-family evpn",
       "      neighbor SPINE_OVERLAY activate")
    if is_mlag:
        _L(lines, "      neighbor MLAG_PEER activate")
    _L(lines, "   !")

    # ── VRF sections ──
    vni_by_vrf = {vrf["name"]: vrf["vni"] for vrf in d["vrfs"]}
    for vrf in d["vrfs"]:
        _L(lines,
           f"   vrf {vrf['name']}",
           f"      rd {lo0}:{vrf['vni']}",
           f"      route-target import evpn {vrf['vni']}:{vrf['vni']}",
           f"      route-target export evpn {vrf['vni']}:{vrf['vni']}")

        # route leaking
        for pair in d.get("route_leaking", []):
            other = pair[1] if pair[0] == vrf["name"] else (
                    pair[0] if pair[1] == vrf["name"] else None)
            if other and other in vni_by_vrf:
                ovni = vni_by_vrf[other]
                _L(lines, f"      route-target import evpn {ovni}:{ovni}")

        _L(lines,
           "      redistribute connected")
        if vrf["static_routes"]:
            _L(lines, "      redistribute static")
        _L(lines, "   !")

    _blank(lines)

    # --- EVPN Multihoming example ---
    if is_mh:
        _L(lines,
           "! ── EVPN Multihoming — example host-facing port-channel ──",
           "! Duplicate on every leaf that shares this Ethernet Segment.",
           "! Adjust Port-Channel number, VLANs, ESI, and system-id per host.",
           "!",
           "! interface Port-Channel1",
           "!    switchport trunk allowed vlan 10,20",
           "!    switchport mode trunk",
           "!    evpn ethernet-segment",
           f"!       identifier 0000:0101:0101:0101:000{li + 1}",
           f"!       route-target import 01:01:01:01:00:0{li + 1}",
           f"!    lacp system-id {d.get('evpn_mh_mac_base', '0000.0001.0000')}",
           "!")

    _L(lines, "end")
    return "\n".join(lines) + "\n"


# ═══════════════════════════════════════════════════════════════════════
#  TOPOLOGY SUMMARY
# ═══════════════════════════════════════════════════════════════════════

def gen_summary(d):
    out = []
    tl = _total_leaves(d)
    out.append(f"DC Fabric: {d['fabric_name']}")
    out.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    out.append("=" * 60)

    out.append(f"\nTopology : {d['num_spines']}-spine / {tl}-leaf leaf-spine")
    out.append(f"Underlay : {d['underlay'].upper()}")
    out.append(f"Overlay  : {d['overlay'].upper()} EVPN")
    out.append(f"Redundancy: {d['redundancy'].upper() if d['redundancy'] != 'none' else 'None'}")
    out.append(f"MTU      : {d['mtu']}")
    out.append(f"BFD      : {'Yes' if d.get('bfd') else 'No'}")
    out.append(f"STP      : {d['stp_mode']}")

    out.append("\n── Device Addressing ──")
    out.append(f"{'Device':<25} {'Lo0 (RID)':<18} {'Lo1 (VTEP)':<18} {'ASN':<10} {'Mgmt IP'}")
    out.append("-" * 90)
    for si in range(d["num_spines"]):
        name = _spine_name(si, d)
        lo0  = _spine_lo0(si, d)
        mip  = _mgmt_ip(si, d)
        out.append(f"{name:<25} {lo0:<18} {'—':<18} {d['spine_asn']:<10} {mip}/{d['mgmt_mask']}")

    for li in range(tl):
        name = _leaf_name(li, d)
        lo0  = _leaf_lo0(li, d)
        lo1  = _leaf_lo1(li, d)
        a    = _leaf_asn(li, d)
        mip  = _mgmt_ip(d["num_spines"] + li, d)
        out.append(f"{name:<25} {lo0:<18} {lo1:<18} {a:<10} {mip}/{d['mgmt_mask']}")

    out.append("\n── P2P Links ──")
    out.append(f"{'Spine':<20} {'Leaf':<20} {'Spine IP':<18} {'Leaf IP'}")
    out.append("-" * 76)
    for si in range(d["num_spines"]):
        for li in range(tl):
            sp_ip, lf_ip = _p2p_ips(si, li, d)
            out.append(
                f"{_spine_name(si,d):<20} {_leaf_name(li,d):<20} "
                f"{sp_ip + '/31':<18} {lf_ip}/31")

    if d["redundancy"] == "mlag":
        out.append("\n── MLAG Pairs ──")
        for p in range(d["num_leaf_pairs"]):
            la = _leaf_name(p * 2, d)
            lb = _leaf_name(p * 2 + 1, d)
            pa, pb = _mlag_peer_ips(p, d)
            ia, ib = _mlag_ibgp_ips(p, d)
            domain = f"{d['fabric_name'].upper()}_LEAF{p + 1}"
            out.append(f"  Pair {p+1}: {la} ↔ {lb}  domain={domain}")
            out.append(f"    Peer VLAN {d['mlag_vlan']}: {pa}/31 ↔ {pb}/31")
            out.append(f"    iBGP VLAN {d['mlag_ibgp_vlan']}: {ia}/31 ↔ {ib}/31")
            out.append(f"    Shared VTEP: {_leaf_lo1(p*2, d)}")

    if d["vrfs"]:
        out.append("\n── VRFs ──")
        for vrf in d["vrfs"]:
            out.append(f"  {vrf['name']:20s} VNI {vrf['vni']}")
            for sr in vrf["static_routes"]:
                out.append(f"    static: {sr['dest']} → {sr['nexthop']}")

    if d["vlans"]:
        out.append("\n── VLANs ──")
        out.append(f"  {'ID':<8} {'Name':<20} {'VNI':<10} {'VRF':<15} {'Gateway'}")
        out.append("  " + "-" * 72)
        for v in d["vlans"]:
            out.append(
                f"  {v['id']:<8} {v['name']:<20} {v['vni']:<10} "
                f"{v['vrf']:<15} {v['gateway']}")

    if d.get("route_leaking"):
        out.append("\n── Inter-VRF Route Leaking ──")
        for pair in d["route_leaking"]:
            out.append(f"  {pair[0]} ↔ {pair[1]}")

    out.append("")
    return "\n".join(out)


# ═══════════════════════════════════════════════════════════════════════
#  OUTPUT
# ═══════════════════════════════════════════════════════════════════════
#  PER-SECTION PREVIEW  (used by the GUI's per-protocol Generate button)
# ═══════════════════════════════════════════════════════════════════════

def generate_sections(d):
    """Return {section_name: {title, leaf, spine}} config snippets."""
    S = {}
    tl = _total_leaves(d)
    li, si = 0, 0
    lname  = _leaf_name(li, d)
    sname  = _spine_name(si, d)
    lo0_l  = _leaf_lo0(li, d)
    lo1_l  = _leaf_lo1(li, d)
    lo0_s  = _spine_lo0(si, d)
    asn_l  = _leaf_asn(li, d)
    asn_s  = d["spine_asn"]
    is_mlag = d["redundancy"] == "mlag"
    is_mh   = d["redundancy"] == "evpn-mh"
    is_ebgp = d["underlay"]   == "ebgp"
    pair_idx = li // 2 if is_mlag else 0

    # ── topology ──
    S["topology"] = {
        "title": "Hostname & System",
        "leaf":  f"hostname {lname}\n!\nservice routing protocols model multi-agent",
        "spine": f"hostname {sname}\n!\nservice routing protocols model multi-agent",
    }

    # ── addressing ──
    la = ["interface Loopback0", "   description Router-ID",
          f"   ip address {lo0_l}/32", "!",
          "interface Loopback1", "   description VTEP",
          f"   ip address {lo1_l}/32", "!"]
    for s in range(d["num_spines"]):
        sp, lf = _p2p_ips(s, li, d)
        eth = d["leaf_uplink_start"] + s
        la += [f"interface Ethernet{eth}",
               f"   description P2P-to-{_spine_name(s, d)}",
               f"   mtu {d['mtu']}", "   no switchport",
               f"   ip address {lf}/31", "!"]
    sa = ["interface Loopback0", "   description Router-ID",
          f"   ip address {lo0_s}/32", "!"]
    for l in range(tl):
        sp, lf = _p2p_ips(si, l, d)
        eth = d["spine_downlink_start"] + l
        sa += [f"interface Ethernet{eth}",
               f"   description P2P-to-{_leaf_name(l, d)}",
               f"   mtu {d['mtu']}", "   no switchport",
               f"   ip address {sp}/31", "!"]
    S["addressing"] = {"title": "Loopbacks & P2P Interfaces",
                       "leaf": "\n".join(la), "spine": "\n".join(sa)}

    # ── vlans ──
    vl = []
    for v in d.get("vlans", []):
        vl += [f"vlan {v['id']}", f"   name {v['name']}", "!"]
    S["vlans"] = {"title": "VLAN Definitions",
                  "leaf": "\n".join(vl) or "! No VLANs defined",
                  "spine": "! Spines are pure L3 — no VLAN configuration"}

    # ── vrfs ──
    vr = []
    rl = ["ip routing"]
    for vrf in d.get("vrfs", []):
        vr += [f"vrf instance {vrf['name']}", "!"]
        rl.append(f"ip routing vrf {vrf['name']}")
    S["vrfs"] = {"title": "VRF Instances",
                 "leaf": "\n".join(vr + [""] + rl) if vr else "! No VRFs defined",
                 "spine": "ip routing"}

    # ── bgp — leaf ──
    bl = [f"router bgp {asn_l}", f"   router-id {lo0_l}",
          "   no bgp default ipv4-unicast",
          "   maximum-paths 4 ecmp 4", "   !"]
    if is_ebgp:
        bl += ["   neighbor SPINE_UNDERLAY peer group",
               f"   neighbor SPINE_UNDERLAY remote-as {asn_s}",
               "   neighbor SPINE_UNDERLAY send-community extended",
               "   neighbor SPINE_UNDERLAY maximum-routes 12000"]
        if d.get("bfd"):
            bl.append("   neighbor SPINE_UNDERLAY bfd")
        for s in range(d["num_spines"]):
            sp, _ = _p2p_ips(s, li, d)
            bl.append(f"   neighbor {sp} peer group SPINE_UNDERLAY")
        bl.append("   !")
    overlay_as = asn_s if is_ebgp else asn_l
    bl += ["   neighbor SPINE_OVERLAY peer group",
           f"   neighbor SPINE_OVERLAY remote-as {overlay_as}",
           "   neighbor SPINE_OVERLAY update-source Loopback0",
           "   neighbor SPINE_OVERLAY send-community extended"]
    if is_ebgp:
        bl.append("   neighbor SPINE_OVERLAY ebgp-multihop 3")
    if d.get("bfd"):
        bl.append("   neighbor SPINE_OVERLAY bfd")
    for s in range(d["num_spines"]):
        bl.append(f"   neighbor {_spine_lo0(s, d)} peer group SPINE_OVERLAY")
    bl.append("   !")
    if is_mlag:
        ib_a, ib_b = _mlag_ibgp_ips(pair_idx, d)
        bl += ["   neighbor MLAG_PEER peer group",
               f"   neighbor MLAG_PEER remote-as {asn_l}",
               "   neighbor MLAG_PEER next-hop-self",
               "   neighbor MLAG_PEER send-community extended",
               f"   neighbor {ib_b} peer group MLAG_PEER", "   !"]
    if is_ebgp or is_mlag:
        bl.append("   address-family ipv4")
        if is_ebgp:
            bl += ["      neighbor SPINE_UNDERLAY activate",
                   "      redistribute connected"]
        if is_mlag:
            bl.append("      neighbor MLAG_PEER activate")
        bl.append("   !")
    bl += ["   address-family evpn",
           "      neighbor SPINE_OVERLAY activate"]
    if is_mlag:
        bl.append("      neighbor MLAG_PEER activate")

    # ── bgp — spine ──
    bs = [f"router bgp {asn_s}", f"   router-id {lo0_s}",
          "   no bgp default ipv4-unicast",
          "   maximum-paths 4 ecmp 4"]
    if is_ebgp:
        bs.append("   bgp bestpath as-path multipath-relax")
    bs.append("   !")
    if is_ebgp:
        mn, mx = d["leaf_asn_start"], _max_leaf_asn(d)
        bs += [f"peer-filter LEAF_ASN_RANGE",
               f"   10 match {mn}-{mx} result accept", "!"]
        bs += ["   neighbor LEAF_UNDERLAY peer group",
               "   neighbor LEAF_UNDERLAY send-community extended",
               "   neighbor LEAF_UNDERLAY maximum-routes 12000"]
        if d.get("bfd"):
            bs.append("   neighbor LEAF_UNDERLAY bfd")
        bs += ["   !", "   neighbor LEAF_OVERLAY peer group",
               "   neighbor LEAF_OVERLAY update-source Loopback0",
               "   neighbor LEAF_OVERLAY ebgp-multihop 3",
               "   neighbor LEAF_OVERLAY send-community extended", "   !"]
        pr = _covering_prefix(d["p2p_base"], d["num_spines"] * tl * 2)
        lr = _covering_prefix(d["lo0_base"], 11 + tl)
        bs += [f"   bgp listen range {pr} peer-group LEAF_UNDERLAY peer-filter LEAF_ASN_RANGE",
               f"   bgp listen range {lr} peer-group LEAF_OVERLAY peer-filter LEAF_ASN_RANGE",
               "   !",
               "   address-family ipv4",
               "      neighbor LEAF_UNDERLAY activate",
               "      redistribute connected", "   !",
               "   address-family evpn",
               "      neighbor LEAF_OVERLAY activate"]
    else:
        bs += ["   neighbor LEAF_OVERLAY peer group",
               f"   neighbor LEAF_OVERLAY remote-as {asn_s}",
               "   neighbor LEAF_OVERLAY update-source Loopback0",
               "   neighbor LEAF_OVERLAY route-reflector-client",
               "   neighbor LEAF_OVERLAY send-community extended"]
        if d.get("bfd"):
            bs.append("   neighbor LEAF_OVERLAY bfd")
        bs.append("   !")
        for l in range(tl):
            bs.append(f"   neighbor {_leaf_lo0(l, d)} peer group LEAF_OVERLAY")
        bs += ["   !", "   address-family evpn",
               "      neighbor LEAF_OVERLAY activate"]
    S["bgp"] = {"title": "BGP Configuration",
                "leaf": "\n".join(bl), "spine": "\n".join(bs)}

    # ── ospf ──
    if d["underlay"] == "ospf":
        area = d["ospf_area"]
        ol = [f"router ospf {d['ospf_process_id']}",
              f"   router-id {lo0_l}", "   max-lsa 12000", "!",
              "! Add to Loopback0 and each P2P interface:",
              f"   ip ospf area {area}", "   ip ospf network point-to-point"]
        os_ = [f"router ospf {d['ospf_process_id']}",
               f"   router-id {lo0_s}", "   max-lsa 12000", "!",
               "! Add to Loopback0 and each P2P interface:",
               f"   ip ospf area {area}", "   ip ospf network point-to-point"]
        S["ospf"] = {"title": "OSPF Configuration",
                     "leaf": "\n".join(ol), "spine": "\n".join(os_)}
    else:
        na = "! OSPF not active — underlay is eBGP"
        S["ospf"] = {"title": "OSPF Configuration", "leaf": na, "spine": na}

    # ── vxlan ──
    vx = ["interface Vxlan1",
          "   vxlan source-interface Loopback1",
          "   vxlan udp-port 4789"]
    if is_mlag:
        vx.append("   vxlan virtual-router encapsulation mac-address mlag-system-id")
    for v in d.get("vlans", []):
        vx.append(f"   vxlan vlan {v['id']} vni {v['vni']}")
    for vrf in d.get("vrfs", []):
        vx.append(f"   vxlan vrf {vrf['name']} vni {vrf['vni']}")
    S["vxlan"] = {"title": "VXLAN Tunnel Interface",
                  "leaf": "\n".join(vx),
                  "spine": "! Spines do not run VXLAN — no VTEP configured"}

    # ── evpn ──
    ev = ["! EVPN per-VLAN (inside router bgp)"]
    for v in d.get("vlans", []):
        ev += [f"   vlan {v['id']}", "      rd auto",
               f"      route-target both {v['vni']}:{v['vni']}",
               "      redistribute learned", "   !"]
    ev += ["", "! EVPN per-VRF (inside router bgp)"]
    for vrf in d.get("vrfs", []):
        ev += [f"   vrf {vrf['name']}",
               f"      rd {lo0_l}:{vrf['vni']}",
               f"      route-target import evpn {vrf['vni']}:{vrf['vni']}",
               f"      route-target export evpn {vrf['vni']}:{vrf['vni']}",
               "      redistribute connected"]
        if vrf.get("static_routes"):
            ev.append("      redistribute static")
        ev.append("   !")
    S["evpn"] = {"title": "EVPN Control Plane",
                 "leaf": "\n".join(ev),
                 "spine": "! Spines relay EVPN routes — no local EVPN config"}

    # ── gateway ──
    gw = []
    if d.get("vlans"):
        gw.append(f"ip virtual-router mac-address {d.get('anycast_mac', '00:1c:73:00:00:01')}")
        gw.append("!")
        for v in d.get("vlans", []):
            gw += [f"interface Vlan{v['id']}", f"   description {v['name']}",
                   f"   vrf {v['vrf']}", f"   ip address virtual {v['gateway']}", "!"]
    S["gateway"] = {"title": "Anycast Gateway & SVIs",
                    "leaf": "\n".join(gw) if gw else "! No VLANs — add VLANs first",
                    "spine": "! Spines do not host anycast gateways"}

    # ── mlag ──
    if is_mlag:
        pa, pb = _mlag_peer_ips(pair_idx, d)
        ia, ib = _mlag_ibgp_ips(pair_idx, d)
        dom = f"{d['fabric_name'].upper()}_LEAF{pair_idx + 1}"
        ml = [f"no spanning-tree vlan-id "
              f"{d.get('mlag_ibgp_vlan',4093)}-{d.get('mlag_vlan',4094)}",
              "!",
              f"vlan {d.get('mlag_ibgp_vlan',4093)}",
              "   name MLAG_iBGP", "   trunk group MLAG_PEER", "!",
              f"vlan {d.get('mlag_vlan',4094)}",
              "   name MLAG_PEER", "   trunk group MLAG_PEER", "!",
              f"interface Port-Channel{d['mlag_po']}",
              "   description MLAG_PEER_LINK",
              "   switchport mode trunk",
              "   switchport trunk group MLAG_PEER", "!"]
        for ifc in d.get("mlag_interfaces", []):
            ml += [f"interface {ifc}",
                   f"   channel-group {d['mlag_po']} mode active", "!"]
        ml += [f"interface Vlan{d.get('mlag_vlan',4094)}",
               "   description MLAG_Peer", "   no autostate",
               f"   ip address {pa}/31", "!",
               f"interface Vlan{d.get('mlag_ibgp_vlan',4093)}",
               "   description MLAG_iBGP_Peering", "   no autostate",
               f"   ip address {ia}/31", "!",
               "mlag configuration",
               f"   domain-id {dom}",
               f"   local-interface Vlan{d.get('mlag_vlan',4094)}",
               f"   peer-address {pb}",
               f"   peer-link Port-Channel{d['mlag_po']}",
               "   reload-delay mlag 300",
               "   reload-delay non-mlag 330"]
        S["mlag"] = {"title": "MLAG Configuration",
                     "leaf": "\n".join(ml),
                     "spine": "! MLAG is a leaf-only feature"}
    else:
        na = "! MLAG not active — redundancy model is " + d["redundancy"]
        S["mlag"] = {"title": "MLAG Configuration", "leaf": na,
                     "spine": "! MLAG is a leaf-only feature"}

    # ── evpnmh ──
    if is_mh:
        mac = d.get("evpn_mh_mac_base", "0000.0001.0000")
        mh = ["! Example host-facing port-channel with EVPN-MH",
              "! Duplicate on every leaf sharing this Ethernet Segment",
              "!", "interface Port-Channel1",
              "   switchport trunk allowed vlan 10,20",
              "   switchport mode trunk",
              "   evpn ethernet-segment",
              "      identifier 0000:0101:0101:0101:0001",
              "      route-target import 01:01:01:01:00:01",
              f"   lacp system-id {mac}"]
        S["evpnmh"] = {"title": "EVPN Multihoming",
                       "leaf": "\n".join(mh),
                       "spine": "! EVPN-MH is a leaf-only feature"}
    else:
        na = "! EVPN-MH not active — redundancy model is " + d["redundancy"]
        S["evpnmh"] = {"title": "EVPN Multihoming", "leaf": na,
                       "spine": "! EVPN-MH is a leaf-only feature"}

    # ── static routes ──
    sr = []
    if d.get("mgmt_vrf"):
        sr.append(f"ip route vrf MGMT 0.0.0.0/0 {d.get('mgmt_gateway','192.168.1.1')}")
    for vrf in d.get("vrfs", []):
        for r in vrf.get("static_routes", []):
            sr.append(f"ip route vrf {vrf['name']} {r['dest']} {r['nexthop']}")
    S["static"] = {"title": "Static Routes",
                   "leaf": "\n".join(sr) if sr else "! No static routes defined",
                   "spine": f"ip route vrf MGMT 0.0.0.0/0 "
                            f"{d.get('mgmt_gateway','192.168.1.1')}"
                            if d.get("mgmt_vrf") else "! No static routes"}

    # ── route leaking ──
    vni_map = {vrf["name"]: vrf["vni"] for vrf in d.get("vrfs", [])}
    lk = []
    for pair in d.get("route_leaking", []):
        a, b = pair[0], pair[1]
        if a in vni_map and b in vni_map:
            lk += [f"! VRF {a} — import from {b}:",
                   f"      route-target import evpn {vni_map[b]}:{vni_map[b]}",
                   f"! VRF {b} — import from {a}:",
                   f"      route-target import evpn {vni_map[a]}:{vni_map[a]}", "!"]
    S["leaking"] = {"title": "Inter-VRF Route Leaking",
                    "leaf": "\n".join(lk) if lk else "! No route leaking configured",
                    "spine": "! Route leaking is leaf-only"}

    # ── management ──
    def _mgmt_block(dev_ip, hostname):
        m = []
        stp = d.get("stp_mode", "mstp")
        if stp != "none":
            m += [f"spanning-tree mode {stp}", "!"]
        m.append(f"username {d.get('local_user','admin')} privilege 15 "
                 f"role network-admin secret {d.get('local_password','admin')}")
        m.append("!")
        if d.get("mgmt_vrf"):
            m += ["vrf instance MGMT", "!"]
        m.append(f"interface {d.get('mgmt_interface','Management1')}")
        if d.get("mgmt_vrf"):
            m.append("   vrf MGMT")
        m += [f"   ip address {dev_ip}/{d.get('mgmt_mask',24)}", "!"]
        vt = " vrf MGMT" if d.get("mgmt_vrf") else ""
        for srv in d.get("dns_servers", []):
            m.append(f"ip name-server{vt} {srv}")
        m.append("!")
        for srv in d.get("ntp_servers", []):
            m.append(f"ntp server{vt} {srv}")
        return "\n".join(m)

    S["mgmt"] = {
        "title": "Management & System",
        "leaf":  _mgmt_block(_mgmt_ip(d["num_spines"] + li, d), lname),
        "spine": _mgmt_block(_mgmt_ip(si, d), sname),
    }

    return S


# ═══════════════════════════════════════════════════════════════════════
#  OUTPUT
# ═══════════════════════════════════════════════════════════════════════

def generate_all(d):
    configs = {}
    for si in range(d["num_spines"]):
        name = _spine_name(si, d)
        configs[f"{name}.cfg"] = gen_spine(si, d)

    tl = _total_leaves(d)
    for li in range(tl):
        name = _leaf_name(li, d)
        configs[f"{name}.cfg"] = gen_leaf(li, d)

    configs["topology_summary.txt"] = gen_summary(d)
    return configs


def save_outputs(configs, design, out_dir):
    os.makedirs(out_dir, exist_ok=True)

    # save configs
    for fname, content in configs.items():
        path = os.path.join(out_dir, fname)
        with open(path, "w") as fh:
            fh.write(content)

    # save design JSON
    design_path = os.path.join(out_dir, "design.json")
    with open(design_path, "w") as fh:
        json.dump(design, fh, indent=2)

    return out_dir, design_path


# ═══════════════════════════════════════════════════════════════════════
#  MAIN
# ═══════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="Arista DC Fabric Configuration Builder")
    parser.add_argument(
        "--load", metavar="FILE",
        help="Load a previously saved design.json instead of running the wizard")
    parser.add_argument(
        "-o", "--output", metavar="DIR",
        help="Output directory (default: ./output/<fabric_name>)")
    args = parser.parse_args()

    if args.load:
        with open(args.load) as fh:
            design = json.load(fh)
        print(f"\n  Loaded design '{design['fabric_name']}' from {args.load}")
    else:
        design = run_wizard()

    # generate
    configs = generate_all(design)

    out_dir = args.output or os.path.join("output", design["fabric_name"])
    out_dir, design_path = save_outputs(configs, design, out_dir)

    # summary
    _banner("GENERATION COMPLETE")
    tl = _total_leaves(design)
    print(f"  Fabric   : {design['fabric_name']}")
    print(f"  Devices  : {design['num_spines']} spines + {tl} leaves")
    print(f"  Underlay : {design['underlay'].upper()}")
    print(f"  Overlay  : {design['overlay'].upper()} EVPN")
    print(f"  Output   : {os.path.abspath(out_dir)}/")
    print()
    print("  Generated files:")
    for fname in sorted(configs.keys()):
        full = os.path.join(out_dir, fname)
        print(f"    {fname:40s} ({os.path.getsize(full):,} bytes)")
    print(f"    {'design.json':40s} (reload with --load)")
    print()
    print("  To regenerate after editing design.json:")
    print(f"    python3 dc_fabric_builder.py --load {design_path}")
    print()


if __name__ == "__main__":
    main()
