#!/usr/bin/env python3
"""
Studio Builder — generate Arista EOS configs from an explicit-IP YAML studio.

Two modes:
  template  — auto-generate a YAML template with computed default IPs
  build     — read a YAML studio and produce per-device .cfg files

Requires PyYAML:  pip3 install pyyaml
"""

import argparse
import ipaddress
import os
import sys
from datetime import datetime

try:
    import yaml
except ImportError:
    sys.exit(
        "PyYAML is required.  Install it with:\n"
        "  pip3 install pyyaml\n"
    )


# ═══════════════════════════════════════════════════════════════════════
#  HELPERS
# ═══════════════════════════════════════════════════════════════════════

def ip_only(cidr):
    """'10.0.0.1/31' → '10.0.0.1'"""
    return str(cidr).split("/")[0]

def mask_only(cidr):
    """'10.0.0.1/31' → 31"""
    return int(str(cidr).split("/")[1])

def peer_ip_31(cidr):
    """Return the other end of a /31.  '10.0.100.1/31' → '10.0.100.0/31'"""
    addr = ipaddress.IPv4Address(ip_only(cidr))
    peer = ipaddress.IPv4Address(int(addr) ^ 1)
    return f"{peer}/31"

def ip_add(base, offset):
    return str(ipaddress.IPv4Address(base) + offset)


# ═══════════════════════════════════════════════════════════════════════
#  BUILD  —  read YAML, emit per-device .cfg
# ═══════════════════════════════════════════════════════════════════════

def _build_device_lookup(studio):
    """hostname → {loopback0, bgp_asn, role}"""
    db = {}
    for s in studio.get("spines", []):
        db[s["hostname"]] = {
            "lo0": ip_only(s["loopback0"]),
            "asn": s["bgp_asn"],
            "role": "spine",
        }
    for lf in studio.get("leaves", []):
        db[lf["hostname"]] = {
            "lo0": ip_only(lf["loopback0"]),
            "asn": lf["bgp_asn"],
            "role": "leaf",
        }
    return db


def _gen_spine(spine, fab, db):
    s = fab["settings"]
    lo0 = ip_only(spine["loopback0"])
    asn = spine["bgp_asn"]
    is_ebgp = s["underlay"] == "ebgp"
    L = []

    L.append(f"hostname {spine['hostname']}")
    L.append("!")
    L.append("service routing protocols model multi-agent")
    L.append("!")
    if s.get("stp_mode", "mstp") != "none":
        L.append(f"spanning-tree mode {s['stp_mode']}")
    else:
        L.append("no spanning-tree vlan-id 1-4094")
    L.append("!")
    L.append(f"username {s['local_user']} privilege 15 role network-admin "
             f"secret {s['local_password']}")
    L.append("!")
    if s.get("mgmt_vrf"):
        L.append("vrf instance MGMT")
        L.append("!")

    # Loopback0
    L += ["interface Loopback0", "   description Router-ID",
          f"   ip address {spine['loopback0']}"]
    if not is_ebgp:
        L.append(f"   ip ospf area {fab['ospf']['area']}")
    L.append("!")

    # Downlinks
    for dl in spine.get("downlinks", []):
        L += [f"interface {dl['local_interface']}",
              f"   description P2P-to-{dl['remote_device']}",
              f"   mtu {s['mtu']}", "   no switchport",
              f"   ip address {dl['local_ip']}"]
        if not is_ebgp:
            L += [f"   ip ospf area {fab['ospf']['area']}",
                  "   ip ospf network point-to-point"]
        L.append("!")

    # Management
    mi = s.get("mgmt_interface", "Management1")
    L.append(f"interface {mi}")
    if s.get("mgmt_vrf"):
        L.append("   vrf MGMT")
    L.append(f"   ip address {spine['mgmt_ip']}")
    L.append("!")

    # IP routing
    L.append("ip routing")
    if s.get("mgmt_vrf"):
        L.append("ip routing vrf MGMT")
    L.append("!")

    # Static routes
    if s.get("mgmt_vrf"):
        L.append(f"ip route vrf MGMT 0.0.0.0/0 {spine['mgmt_gateway']}")
        L.append("!")

    # DNS / NTP
    vt = " vrf MGMT" if s.get("mgmt_vrf") else ""
    for srv in s.get("dns_servers", []):
        L.append(f"ip name-server{vt} {srv}")
    L.append("!")
    for srv in s.get("ntp_servers", []):
        L.append(f"ntp server{vt} {srv}")
    L.append("!")

    # OSPF
    if not is_ebgp:
        L += [f"router ospf {fab['ospf']['process_id']}",
              f"   router-id {lo0}", "   max-lsa 12000"]
        L.append("!")

    # BGP
    L += [f"router bgp {asn}", f"   router-id {lo0}",
          "   no bgp default ipv4-unicast",
          "   maximum-paths 4 ecmp 4"]
    if is_ebgp:
        L.append("   bgp bestpath as-path multipath-relax")
    L.append("   !")

    # Collect all leaf info from downlinks
    leaf_peers = {}
    for dl in spine.get("downlinks", []):
        rdev = dl["remote_device"]
        if rdev not in leaf_peers:
            leaf_peers[rdev] = {"underlay_ips": [], "info": db.get(rdev, {})}
        leaf_peers[rdev]["underlay_ips"].append(ip_only(dl["local_ip"]))

    if is_ebgp:
        # Underlay peer group
        L += ["   neighbor LEAF_UNDERLAY peer group",
              "   neighbor LEAF_UNDERLAY send-community extended",
              "   neighbor LEAF_UNDERLAY maximum-routes 12000"]
        if s.get("bfd"):
            L.append("   neighbor LEAF_UNDERLAY bfd")
        L.append("   !")

        # Overlay peer group
        L += ["   neighbor LEAF_OVERLAY peer group",
              "   neighbor LEAF_OVERLAY update-source Loopback0",
              "   neighbor LEAF_OVERLAY ebgp-multihop 3",
              "   neighbor LEAF_OVERLAY send-community extended",
              "   neighbor LEAF_OVERLAY maximum-routes 0"]
        L.append("   !")

        # Explicit underlay neighbors (from P2P IPs)
        for dl in spine.get("downlinks", []):
            rdev = dl["remote_device"]
            info = db.get(rdev, {})
            remote_ip = ip_only(peer_ip_31(dl["local_ip"]))
            L.append(f"   neighbor {remote_ip} peer group LEAF_UNDERLAY")
            L.append(f"   neighbor {remote_ip} remote-as {info.get('asn', asn)}")
        L.append("   !")

        # Explicit overlay neighbors (from leaf loopback0)
        seen = set()
        for rdev, pinfo in leaf_peers.items():
            lo = pinfo["info"].get("lo0")
            if lo and lo not in seen:
                seen.add(lo)
                L.append(f"   neighbor {lo} peer group LEAF_OVERLAY")
                L.append(f"   neighbor {lo} remote-as {pinfo['info'].get('asn', asn)}")
        L.append("   !")

        L += ["   address-family ipv4",
              "      neighbor LEAF_UNDERLAY activate",
              "      redistribute connected", "   !",
              "   address-family evpn",
              "      neighbor LEAF_OVERLAY activate"]
    else:
        # iBGP — route-reflector
        L += ["   neighbor LEAF_OVERLAY peer group",
              f"   neighbor LEAF_OVERLAY remote-as {asn}",
              "   neighbor LEAF_OVERLAY update-source Loopback0",
              "   neighbor LEAF_OVERLAY route-reflector-client",
              "   neighbor LEAF_OVERLAY send-community extended",
              "   neighbor LEAF_OVERLAY maximum-routes 0"]
        if s.get("bfd"):
            L.append("   neighbor LEAF_OVERLAY bfd")
        L.append("   !")
        seen = set()
        for rdev, pinfo in leaf_peers.items():
            lo = pinfo["info"].get("lo0")
            if lo and lo not in seen:
                seen.add(lo)
                L.append(f"   neighbor {lo} peer group LEAF_OVERLAY")
        L += ["   !", "   address-family evpn",
              "      neighbor LEAF_OVERLAY activate"]

    L += ["!", "end"]
    return "\n".join(L) + "\n"


def _gen_leaf(leaf, fab, db):
    s = fab["settings"]
    lo0 = ip_only(leaf["loopback0"])
    lo1 = ip_only(leaf["loopback1"])
    asn = leaf["bgp_asn"]
    is_ebgp = s["underlay"] == "ebgp"
    mlag = leaf.get("mlag")
    L = []

    L += [f"hostname {leaf['hostname']}", "!",
          "service routing protocols model multi-agent", "!"]
    if s.get("stp_mode", "mstp") != "none":
        L.append(f"spanning-tree mode {s['stp_mode']}")
        if mlag:
            L.append(f"no spanning-tree vlan-id "
                     f"{mlag['ibgp_vlan']}-{mlag['peer_vlan']}")
    else:
        L.append("no spanning-tree vlan-id 1-4094")
    L.append("!")

    # VLANs
    for v in fab.get("vlans", []):
        L += [f"vlan {v['id']}", f"   name {v['name']}", "!"]
    if mlag:
        L += [f"vlan {mlag['ibgp_vlan']}", "   name MLAG_iBGP",
              "   trunk group MLAG_PEER", "!",
              f"vlan {mlag['peer_vlan']}", "   name MLAG_PEER",
              "   trunk group MLAG_PEER", "!"]

    # User
    L.append(f"username {s['local_user']} privilege 15 role network-admin "
             f"secret {s['local_password']}")
    L.append("!")

    # VRFs
    if s.get("mgmt_vrf"):
        L += ["vrf instance MGMT", "!"]
    for vrf in fab.get("vrfs", []):
        L += [f"vrf instance {vrf['name']}", "!"]

    # MLAG port-channel + member interfaces
    if mlag:
        L += [f"interface Port-Channel{mlag['peer_link_port_channel']}",
              "   description MLAG_PEER_LINK",
              "   switchport mode trunk",
              "   switchport trunk group MLAG_PEER", "!"]
        for ifc in mlag.get("peer_link_interfaces", []):
            L += [f"interface {ifc}",
                  f"   description MLAG-PEER-{mlag['peer_device']}",
                  f"   channel-group {mlag['peer_link_port_channel']} mode active",
                  "!"]

    # Uplinks to spines
    for ul in leaf.get("uplinks", []):
        L += [f"interface {ul['local_interface']}",
              f"   description P2P-to-{ul['remote_device']}",
              f"   mtu {s['mtu']}", "   no switchport",
              f"   ip address {ul['local_ip']}"]
        if not is_ebgp:
            L += [f"   ip ospf area {fab['ospf']['area']}",
                  "   ip ospf network point-to-point"]
        L.append("!")

    # Loopback0
    L += ["interface Loopback0", "   description Router-ID",
          f"   ip address {leaf['loopback0']}"]
    if not is_ebgp:
        L.append(f"   ip ospf area {fab['ospf']['area']}")
    L.append("!")

    # Loopback1
    L += ["interface Loopback1", "   description VTEP",
          f"   ip address {leaf['loopback1']}"]
    if not is_ebgp:
        L.append(f"   ip ospf area {fab['ospf']['area']}")
    L.append("!")

    # Management
    mi = s.get("mgmt_interface", "Management1")
    L.append(f"interface {mi}")
    if s.get("mgmt_vrf"):
        L.append("   vrf MGMT")
    L += [f"   ip address {leaf['mgmt_ip']}", "!"]

    # SVIs — anycast gateways
    for v in fab.get("vlans", []):
        L += [f"interface Vlan{v['id']}", f"   description {v['name']}",
              f"   vrf {v['vrf']}",
              f"   ip address virtual {v['gateway']}", "!"]

    # MLAG SVIs
    if mlag:
        L += [f"interface Vlan{mlag['ibgp_vlan']}",
              "   description MLAG_iBGP_Peering", "   no autostate",
              f"   ip address {mlag['ibgp_local_ip']}", "!"]
        L += [f"interface Vlan{mlag['peer_vlan']}",
              "   description MLAG_Peer", "   no autostate",
              f"   ip address {mlag['peer_local_ip']}", "!"]

    # VXLAN
    L += ["interface Vxlan1",
          "   vxlan source-interface Loopback1",
          "   vxlan udp-port 4789"]
    if mlag:
        L.append("   vxlan virtual-router encapsulation mac-address mlag-system-id")
    for v in fab.get("vlans", []):
        L.append(f"   vxlan vlan {v['id']} vni {v['l2_vni']}")
    for vrf in fab.get("vrfs", []):
        L.append(f"   vxlan vrf {vrf['name']} vni {vrf['l3_vni']}")
    L.append("!")

    # ip virtual-router mac
    if fab.get("vlans"):
        L += [f"ip virtual-router mac-address {s['anycast_mac']}", "!"]

    # IP routing
    L.append("ip routing")
    if s.get("mgmt_vrf"):
        L.append("ip routing vrf MGMT")
    for vrf in fab.get("vrfs", []):
        L.append(f"ip routing vrf {vrf['name']}")
    L.append("!")

    # Static routes
    if s.get("mgmt_vrf"):
        L.append(f"ip route vrf MGMT 0.0.0.0/0 {leaf['mgmt_gateway']}")
    for vrf in fab.get("vrfs", []):
        for sr in vrf.get("static_routes", []):
            L.append(f"ip route vrf {vrf['name']} {sr['dest']} {sr['next_hop']}")
    L.append("!")

    # DNS / NTP
    vt = " vrf MGMT" if s.get("mgmt_vrf") else ""
    for srv in s.get("dns_servers", []):
        L.append(f"ip name-server{vt} {srv}")
    L.append("!")
    for srv in s.get("ntp_servers", []):
        L.append(f"ntp server{vt} {srv}")
    L.append("!")

    # MLAG config block
    if mlag:
        peer_ip = ip_only(peer_ip_31(mlag["peer_local_ip"]))
        L += ["mlag configuration",
              f"   domain-id {mlag['domain_id']}",
              f"   local-interface Vlan{mlag['peer_vlan']}",
              f"   peer-address {peer_ip}",
              f"   peer-link Port-Channel{mlag['peer_link_port_channel']}",
              "   reload-delay mlag 300",
              "   reload-delay non-mlag 330", "!"]

    # OSPF
    if not is_ebgp:
        L += [f"router ospf {fab['ospf']['process_id']}",
              f"   router-id {lo0}", "   max-lsa 12000", "!"]

    # BGP
    L += [f"router bgp {asn}", f"   router-id {lo0}",
          "   no bgp default ipv4-unicast",
          "   maximum-paths 4 ecmp 4", "   !"]

    # Underlay peers (eBGP only)
    if is_ebgp:
        L += ["   neighbor SPINE_UNDERLAY peer group",
              "   neighbor SPINE_UNDERLAY send-community extended",
              "   neighbor SPINE_UNDERLAY maximum-routes 12000"]
        if s.get("bfd"):
            L.append("   neighbor SPINE_UNDERLAY bfd")
        for ul in leaf.get("uplinks", []):
            rdev = ul["remote_device"]
            remote_ip = ip_only(peer_ip_31(ul["local_ip"]))
            spine_asn = db.get(rdev, {}).get("asn", asn)
            L += [f"   neighbor {remote_ip} peer group SPINE_UNDERLAY",
                  f"   neighbor {remote_ip} remote-as {spine_asn}"]
        L.append("   !")

    # Overlay peers
    if is_ebgp:
        L += ["   neighbor SPINE_OVERLAY peer group",
              "   neighbor SPINE_OVERLAY update-source Loopback0",
              "   neighbor SPINE_OVERLAY ebgp-multihop 3",
              "   neighbor SPINE_OVERLAY send-community extended",
              "   neighbor SPINE_OVERLAY maximum-routes 0"]
    else:
        L += ["   neighbor SPINE_OVERLAY peer group",
              f"   neighbor SPINE_OVERLAY remote-as {asn}",
              "   neighbor SPINE_OVERLAY update-source Loopback0",
              "   neighbor SPINE_OVERLAY send-community extended",
              "   neighbor SPINE_OVERLAY maximum-routes 0"]
    if s.get("bfd"):
        L.append("   neighbor SPINE_OVERLAY bfd")
    for ul in leaf.get("uplinks", []):
        rdev = ul["remote_device"]
        info = db.get(rdev, {})
        spine_lo0 = info.get("lo0")
        if spine_lo0:
            L.append(f"   neighbor {spine_lo0} peer group SPINE_OVERLAY")
            if is_ebgp:
                L.append(f"   neighbor {spine_lo0} remote-as {info.get('asn', asn)}")
    L.append("   !")

    # MLAG iBGP peer
    if mlag:
        mlag_peer_ibgp = ip_only(peer_ip_31(mlag["ibgp_local_ip"]))
        L += ["   neighbor MLAG_PEER peer group",
              f"   neighbor MLAG_PEER remote-as {asn}",
              "   neighbor MLAG_PEER next-hop-self",
              "   neighbor MLAG_PEER send-community extended",
              "   neighbor MLAG_PEER maximum-routes 12000",
              f"   neighbor {mlag_peer_ibgp} peer group MLAG_PEER", "   !"]

    # EVPN per-VLAN
    for v in fab.get("vlans", []):
        L += [f"   vlan {v['id']}", "      rd auto",
              f"      route-target both {v['l2_vni']}:{v['l2_vni']}",
              "      redistribute learned", "   !"]

    # Address families
    if is_ebgp or mlag:
        L.append("   address-family ipv4")
        if is_ebgp:
            L += ["      neighbor SPINE_UNDERLAY activate",
                  "      redistribute connected"]
        if mlag:
            L.append("      neighbor MLAG_PEER activate")
        L.append("   !")

    L += ["   address-family evpn",
          "      neighbor SPINE_OVERLAY activate"]
    if mlag:
        L.append("      neighbor MLAG_PEER activate")
    L.append("   !")

    # VRF sections
    vni_map = {vrf["name"]: vrf["l3_vni"] for vrf in fab.get("vrfs", [])}
    for vrf in fab.get("vrfs", []):
        L += [f"   vrf {vrf['name']}",
              f"      rd {lo0}:{vrf['l3_vni']}",
              f"      route-target import evpn {vrf['l3_vni']}:{vrf['l3_vni']}",
              f"      route-target export evpn {vrf['l3_vni']}:{vrf['l3_vni']}"]
        for pair in fab.get("route_leaking", []):
            other = pair[1] if pair[0] == vrf["name"] else (
                    pair[0] if pair[1] == vrf["name"] else None)
            if other and other in vni_map:
                L.append(f"      route-target import evpn {vni_map[other]}:{vni_map[other]}")
        L.append("      redistribute connected")
        if vrf.get("static_routes"):
            L.append("      redistribute static")
        L.append("   !")

    L += ["!", "end"]
    return "\n".join(L) + "\n"


def _gen_summary(studio, fab):
    out = []
    out.append(f"DC Fabric: {fab['name']}")
    out.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    out.append("=" * 70)
    out.append(f"Underlay : {fab['settings']['underlay'].upper()}")
    out.append(f"Spines   : {len(studio.get('spines', []))}")
    out.append(f"Leaves   : {len(studio.get('leaves', []))}")

    out.append(f"\n{'Device':<22} {'Lo0':<18} {'Lo1':<18} {'ASN':<8} {'Mgmt IP'}")
    out.append("-" * 80)
    for sp in studio.get("spines", []):
        out.append(f"{sp['hostname']:<22} {sp['loopback0']:<18} {'—':<18} "
                   f"{sp['bgp_asn']:<8} {sp['mgmt_ip']}")
    for lf in studio.get("leaves", []):
        out.append(f"{lf['hostname']:<22} {lf['loopback0']:<18} "
                   f"{lf['loopback1']:<18} {lf['bgp_asn']:<8} {lf['mgmt_ip']}")

    out.append(f"\n── P2P Links ──")
    out.append(f"{'Spine':<22} {'Spine IP':<20} {'Leaf':<22} {'Leaf IP'}")
    out.append("-" * 80)
    for sp in studio.get("spines", []):
        for dl in sp.get("downlinks", []):
            leaf_ip = peer_ip_31(dl["local_ip"])
            out.append(f"{sp['hostname']:<22} {dl['local_ip']:<20} "
                       f"{dl['remote_device']:<22} {leaf_ip}")

    mlag_pairs = {}
    for lf in studio.get("leaves", []):
        m = lf.get("mlag")
        if m:
            key = tuple(sorted([lf["hostname"], m["peer_device"]]))
            if key not in mlag_pairs:
                mlag_pairs[key] = {
                    "domain": m["domain_id"],
                    "vtep": lf["loopback1"],
                    "a": lf["hostname"],
                    "a_peer": m["peer_local_ip"],
                    "a_ibgp": m["ibgp_local_ip"],
                }
    if mlag_pairs:
        out.append(f"\n── MLAG Pairs ──")
        for (a, b), info in mlag_pairs.items():
            out.append(f"  {a} ↔ {b}  domain={info['domain']}")
            out.append(f"    Shared VTEP: {info['vtep']}")

    if fab.get("vrfs"):
        out.append(f"\n── VRFs ──")
        for vrf in fab["vrfs"]:
            out.append(f"  {vrf['name']:<20} L3 VNI {vrf['l3_vni']}")
    if fab.get("vlans"):
        out.append(f"\n── VLANs ──")
        out.append(f"  {'ID':<6} {'Name':<20} {'VNI':<10} {'VRF':<15} {'Gateway'}")
        for v in fab["vlans"]:
            out.append(f"  {v['id']:<6} {v['name']:<20} {v['l2_vni']:<10} "
                       f"{v['vrf']:<15} {v['gateway']}")
    out.append("")
    return "\n".join(out)


def cmd_build(args):
    with open(args.studio) as f:
        studio = yaml.safe_load(f)
    fab = studio["fabric"]
    db = _build_device_lookup(studio)
    out_dir = args.output or os.path.join("output", fab["name"])
    os.makedirs(out_dir, exist_ok=True)

    files = {}
    for sp in studio.get("spines", []):
        files[f"{sp['hostname']}.cfg"] = _gen_spine(sp, fab, db)
    for lf in studio.get("leaves", []):
        files[f"{lf['hostname']}.cfg"] = _gen_leaf(lf, fab, db)
    files["topology_summary.txt"] = _gen_summary(studio, fab)

    for fname, content in files.items():
        path = os.path.join(out_dir, fname)
        with open(path, "w") as fh:
            fh.write(content)

    # Save a copy of the studio YAML
    with open(os.path.join(out_dir, "studio.yaml"), "w") as fh:
        yaml.dump(studio, fh, default_flow_style=False, sort_keys=False)

    print(f"\n  Build complete")
    print(f"  Fabric : {fab['name']}")
    print(f"  Devices: {len(studio.get('spines',[]))} spines + "
          f"{len(studio.get('leaves',[]))} leaves")
    print(f"  Output : {os.path.abspath(out_dir)}/")
    print(f"  Files  :")
    for fname in sorted(files):
        fp = os.path.join(out_dir, fname)
        print(f"    {fname:40s} ({os.path.getsize(fp):,} bytes)")
    print()


# ═══════════════════════════════════════════════════════════════════════
#  TEMPLATE  —  auto-generate a YAML with computed defaults
# ═══════════════════════════════════════════════════════════════════════

def cmd_template(args):
    name = args.name
    ns = args.spines
    use_mlag = args.mlag
    if use_mlag:
        np = args.leaf_pairs
        nl = np * 2
    else:
        nl = args.leaves or 4
        np = 0
    lo0 = args.lo0_base
    lo1 = args.lo1_base
    p2p = args.p2p_base
    sasn = args.spine_asn
    lasn = args.leaf_asn_start
    mpb = args.mlag_peer_base
    mib = args.mlag_ibgp_base
    mgmt = args.mgmt_base

    studio = {
        "fabric": {
            "name": name,
            "settings": {
                "underlay": "ebgp",
                "mtu": 9214,
                "bfd": True,
                "stp_mode": "mstp",
                "anycast_mac": "00:1c:73:00:00:01",
                "dns_servers": ["8.8.8.8", "8.8.4.4"],
                "ntp_servers": ["time.google.com"],
                "local_user": "admin",
                "local_password": "admin",
                "mgmt_vrf": True,
                "mgmt_interface": "Management1",
            },
            "ospf": {"process_id": 100, "area": "0.0.0.0"},
            "vrfs": [
                {"name": "PROD", "l3_vni": 50001, "static_routes": []},
            ],
            "vlans": [
                {"id": 10, "name": "PROD_DATA", "l2_vni": 10010,
                 "vrf": "PROD", "gateway": "10.10.10.1/24"},
                {"id": 20, "name": "PROD_VOICE", "l2_vni": 10020,
                 "vrf": "PROD", "gateway": "10.20.20.1/24"},
            ],
            "route_leaking": [],
        },
        "spines": [],
        "leaves": [],
    }

    # Build spines
    link_idx = 0
    spine_downlinks = {si: [] for si in range(ns)}
    for si in range(ns):
        sp = {
            "hostname": f"{name}-spine{si+1}",
            "loopback0": f"{ip_add(lo0, si+1)}/32",
            "bgp_asn": sasn,
            "mgmt_ip": f"{ip_add(mgmt, 11+si)}/24",
            "mgmt_gateway": ip_add(mgmt, 1),
            "downlinks": [],
        }
        studio["spines"].append(sp)

    # Build leaves and wire links
    for li in range(nl):
        if use_mlag:
            pair = li // 2
            is_a = li % 2 == 0
            l_asn = lasn + pair
            vtep = f"{ip_add(lo1, 11+pair)}/32"
            dom = f"{name.upper()}_LEAF{pair+1}"
            peer_name = f"{name}-leaf{pair+1}{'b' if is_a else 'a'}"
        else:
            l_asn = lasn + li
            vtep = f"{ip_add(lo1, 11+li)}/32"

        if use_mlag:
            lf_name = f"{name}-leaf{pair+1}{'a' if is_a else 'b'}"
        else:
            lf_name = f"{name}-leaf{li+1}"

        lf = {
            "hostname": lf_name,
            "loopback0": f"{ip_add(lo0, 11+li)}/32",
            "loopback1": vtep,
            "bgp_asn": l_asn,
            "mgmt_ip": f"{ip_add(mgmt, 11+ns+li)}/24",
            "mgmt_gateway": ip_add(mgmt, 1),
            "uplinks": [],
        }

        # Wire to each spine
        for si in range(ns):
            offset = (si * nl + li) * 2
            sp_ip = f"{ip_add(p2p, offset)}/31"
            lf_ip = f"{ip_add(p2p, offset+1)}/31"
            sp_eth = f"Ethernet{1 + li}"
            lf_eth = f"Ethernet{49 + si}"

            lf["uplinks"].append({
                "local_interface": lf_eth,
                "local_ip": lf_ip,
                "remote_device": studio["spines"][si]["hostname"],
                "remote_interface": sp_eth,
            })
            studio["spines"][si]["downlinks"].append({
                "local_interface": sp_eth,
                "local_ip": sp_ip,
                "remote_device": lf_name,
                "remote_interface": lf_eth,
            })

        # MLAG
        if use_mlag:
            side = 0 if is_a else 1
            lf["mlag"] = {
                "peer_device": peer_name,
                "domain_id": dom,
                "peer_link_interfaces": ["Ethernet53", "Ethernet54"],
                "peer_link_port_channel": 2000,
                "peer_vlan": 4094,
                "peer_local_ip": f"{ip_add(mpb, pair*2 + side)}/31",
                "ibgp_vlan": 4093,
                "ibgp_local_ip": f"{ip_add(mib, pair*2 + side)}/31",
            }

        studio["leaves"].append(lf)

    out_path = args.output or f"{name}_studio.yaml"
    with open(out_path, "w") as fh:
        # Write with comments header
        fh.write("# Auto-generated studio template\n")
        fh.write(f"# Fabric: {name}  |  {ns} spines, {nl} leaves")
        if use_mlag:
            fh.write(f" ({np} MLAG pairs)")
        fh.write("\n# Edit IPs below, then build with:\n")
        fh.write(f"#   python3 studio_builder.py build {out_path} -o output/\n\n")
        yaml.dump(studio, fh, default_flow_style=False, sort_keys=False)

    print(f"\n  Template generated: {os.path.abspath(out_path)}")
    print(f"  {ns} spines + {nl} leaves", end="")
    if use_mlag:
        print(f" ({np} MLAG pairs)")
    else:
        print()
    print(f"  Edit the YAML, then run:")
    print(f"    python3 studio_builder.py build {out_path}\n")


# ═══════════════════════════════════════════════════════════════════════
#  CLI
# ═══════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="Studio Builder — explicit-IP Arista EOS config generator")
    sub = parser.add_subparsers(dest="command")

    # template
    tp = sub.add_parser("template",
                        help="Auto-generate a YAML template with computed IPs")
    tp.add_argument("--name", default="dc1", help="Fabric name (default: dc1)")
    tp.add_argument("--spines", type=int, default=2, help="Number of spines")
    tp.add_argument("--leaf-pairs", type=int, default=2,
                    help="Number of MLAG leaf pairs (with --mlag)")
    tp.add_argument("--leaves", type=int, default=None,
                    help="Number of leaves (with --no-mlag)")
    tp.add_argument("--mlag", dest="mlag", action="store_true", default=True)
    tp.add_argument("--no-mlag", dest="mlag", action="store_false")
    tp.add_argument("--lo0-base", default="10.0.0.0")
    tp.add_argument("--lo1-base", default="10.0.1.0")
    tp.add_argument("--p2p-base", default="10.0.100.0")
    tp.add_argument("--spine-asn", type=int, default=65000)
    tp.add_argument("--leaf-asn-start", type=int, default=65001)
    tp.add_argument("--mlag-peer-base", default="169.254.0.0")
    tp.add_argument("--mlag-ibgp-base", default="169.254.1.0")
    tp.add_argument("--mgmt-base", default="192.168.1.0")
    tp.add_argument("-o", "--output", help="Output YAML path")

    # build
    bp = sub.add_parser("build",
                        help="Read a YAML studio and generate .cfg files")
    bp.add_argument("studio", help="Path to studio YAML file")
    bp.add_argument("-o", "--output", help="Output directory")

    args = parser.parse_args()
    if args.command == "template":
        cmd_template(args)
    elif args.command == "build":
        cmd_build(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
