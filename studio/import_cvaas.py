#!/usr/bin/env python3
"""
Import the Manual IP Override studio into CVaaS via the Resource API.

Usage:
  python3 import_cvaas.py \\
    --url https://www.cv-staging.corp.arista.io \\
    --token <service-account-token> \\
    --inputs cvaas/manual_ip_override_inputs.yaml

  python3 import_cvaas.py --url https://... --token ... --dry-run

Requirements:
  pip3 install requests pyyaml
"""

import argparse
import json
import os
import sys

try:
    import requests
    import yaml
except ImportError as e:
    print(f"\n  Missing dependency: {e.name}")
    print("  Install with:  pip3 install requests pyyaml\n")
    sys.exit(1)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

STUDIO_ID = "studio-manual-ip-override"
STUDIO_NAME = "Manual IP Override"
STUDIO_DESC = (
    "Override auto-assigned IPs from the L3 Leaf-Spine Fabric studio. "
    "Set explicit loopback, P2P, MLAG, and management IPs per device."
)


def load_template():
    path = os.path.join(SCRIPT_DIR, "cvaas", "manual_ip_override_template.j2")
    with open(path) as f:
        return f.read()


def load_inputs(path):
    with open(path) as f:
        return yaml.safe_load(f)


def build_studio_config(template_body):
    """Build the studio definition payload for the CVaaS Resource API."""
    return {
        "key": {"studioId": STUDIO_ID},
        "displayName": STUDIO_NAME,
        "description": STUDIO_DESC,
        "template": {"body": template_body},
        "inputSchema": {
            "fields": {
                "values": {
                    "devices": {
                        "id": "devices",
                        "name": "Devices",
                        "type": "FIELD_TYPE_RESOLVER",
                        "resolverFieldProps": {
                            "baseTagLabel": "device",
                            "displayMode": "DISPLAY_MODE_ALL",
                            "inputMode": "INPUT_MODE_SINGLE_DEVICE",
                            "tagLabel": "device",
                        },
                        "memberFields": {
                            "values": {
                                "overrides": {
                                    "id": "overrides",
                                    "name": "IP Overrides",
                                    "type": "FIELD_TYPE_GROUP",
                                    "memberFields": {
                                        "values": {
                                            "loopback0": {
                                                "id": "loopback0",
                                                "name": "Loopback0 IP",
                                                "type": "FIELD_TYPE_STRING",
                                                "stringProps": {
                                                    "placeholder": "10.0.0.1/32",
                                                },
                                            },
                                            "loopback1": {
                                                "id": "loopback1",
                                                "name": "Loopback1 (VTEP) IP",
                                                "type": "FIELD_TYPE_STRING",
                                                "stringProps": {
                                                    "placeholder": "10.0.1.1/32",
                                                },
                                            },
                                            "bgpAsn": {
                                                "id": "bgpAsn",
                                                "name": "BGP ASN",
                                                "type": "FIELD_TYPE_INTEGER",
                                            },
                                            "mgmtIp": {
                                                "id": "mgmtIp",
                                                "name": "Management IP",
                                                "type": "FIELD_TYPE_STRING",
                                                "stringProps": {
                                                    "placeholder": "192.168.1.11/24",
                                                },
                                            },
                                            "mgmtGateway": {
                                                "id": "mgmtGateway",
                                                "name": "Management Gateway",
                                                "type": "FIELD_TYPE_STRING",
                                                "stringProps": {
                                                    "placeholder": "192.168.1.1",
                                                },
                                            },
                                            "interfaces": {
                                                "id": "interfaces",
                                                "name": "P2P Interface Overrides",
                                                "type": "FIELD_TYPE_RESOLVER",
                                                "resolverFieldProps": {
                                                    "baseTagLabel": "interface",
                                                    "displayMode": "DISPLAY_MODE_ALL",
                                                    "inputMode": "INPUT_MODE_SINGLE_DEVICE",
                                                    "tagLabel": "interface",
                                                },
                                                "memberFields": {
                                                    "values": {
                                                        "p2pOverride": {
                                                            "id": "p2pOverride",
                                                            "name": "P2P Override",
                                                            "type": "FIELD_TYPE_GROUP",
                                                            "memberFields": {
                                                                "values": {
                                                                    "ipAddress": {
                                                                        "id": "ipAddress",
                                                                        "name": "IP Address",
                                                                        "type": "FIELD_TYPE_STRING",
                                                                        "stringProps": {
                                                                            "placeholder": "10.0.100.1/31",
                                                                        },
                                                                    },
                                                                    "description": {
                                                                        "id": "description",
                                                                        "name": "Description",
                                                                        "type": "FIELD_TYPE_STRING",
                                                                    },
                                                                },
                                                            },
                                                        },
                                                    },
                                                },
                                            },
                                            "mlag": {
                                                "id": "mlag",
                                                "name": "MLAG Overrides",
                                                "type": "FIELD_TYPE_GROUP",
                                                "memberFields": {
                                                    "values": {
                                                        "peerVlanIp": {
                                                            "id": "peerVlanIp",
                                                            "name": "Peer VLAN IP",
                                                            "type": "FIELD_TYPE_STRING",
                                                            "stringProps": {"placeholder": "169.254.0.0/31"},
                                                        },
                                                        "ibgpVlanIp": {
                                                            "id": "ibgpVlanIp",
                                                            "name": "iBGP VLAN IP",
                                                            "type": "FIELD_TYPE_STRING",
                                                            "stringProps": {"placeholder": "169.254.1.0/31"},
                                                        },
                                                        "domainId": {
                                                            "id": "domainId",
                                                            "name": "Domain ID",
                                                            "type": "FIELD_TYPE_STRING",
                                                            "stringProps": {"placeholder": "DC1_LEAF1"},
                                                        },
                                                        "peerVlan": {
                                                            "id": "peerVlan",
                                                            "name": "Peer VLAN ID",
                                                            "type": "FIELD_TYPE_INTEGER",
                                                            "integerProps": {"defaultValue": 4094},
                                                        },
                                                        "ibgpVlan": {
                                                            "id": "ibgpVlan",
                                                            "name": "iBGP VLAN ID",
                                                            "type": "FIELD_TYPE_INTEGER",
                                                            "integerProps": {"defaultValue": 4093},
                                                        },
                                                    },
                                                },
                                            },
                                        },
                                    },
                                },
                            },
                        },
                    },
                },
            },
        },
    }


def push_studio(url, token, dry_run=False):
    """Create or update the studio definition in CVaaS."""
    template = load_template()
    payload = build_studio_config(template)

    if dry_run:
        print("\n  [DRY RUN] Studio definition that would be pushed:\n")
        print(json.dumps(payload, indent=2)[:3000])
        print(f"\n  ... ({len(json.dumps(payload))} bytes total)")
        print("  Template: manual_ip_override_template.j2")
        print(f"  Studio ID: {STUDIO_ID}")
        print(f"  Studio Name: {STUDIO_NAME}")
        return

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    api_url = f"{url.rstrip('/')}/api/resources/studio/v1/StudioConfig"

    print(f"\n  Pushing studio definition to {api_url} ...")
    resp = requests.post(api_url, headers=headers, json={"value": payload})

    if resp.status_code in (200, 201):
        print(f"  Studio '{STUDIO_NAME}' created/updated successfully.")
    else:
        print(f"  Error {resp.status_code}: {resp.text[:500]}")
        sys.exit(1)


def push_inputs(url, token, inputs_path, dry_run=False):
    """Push studio input data for each device."""
    inputs = load_inputs(inputs_path)
    devices = inputs.get("inputs", {}).get("devices", [])

    if dry_run:
        print(f"\n  [DRY RUN] Would push inputs for {len(devices)} devices:")
        for d in devices:
            hostname = d["tags"]["query"].replace("device:", "")
            ovr = d["inputs"]["overrides"]
            intfs = len(ovr.get("interfaces", []))
            has_mlag = "mlag" in ovr
            print(f"    {hostname:25s}  lo0={ovr.get('loopback0','—'):18s}  "
                  f"p2p_intfs={intfs}  mlag={'yes' if has_mlag else 'no'}")
        return

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    api_url = (f"{url.rstrip('/')}/api/resources/studio/v1/"
               f"InputsConfig")

    payload = {
        "value": {
            "key": {
                "studioId": STUDIO_ID,
                "workspaceId": "",
                "path": {"values": []},
            },
            "inputs": json.dumps(inputs["inputs"]),
        }
    }

    print(f"\n  Pushing inputs ({len(devices)} devices) to {api_url} ...")
    resp = requests.post(api_url, headers=headers, json=payload)

    if resp.status_code in (200, 201):
        print(f"  Inputs pushed successfully for {len(devices)} devices.")
    else:
        print(f"  Error {resp.status_code}: {resp.text[:500]}")
        sys.exit(1)


def main():
    p = argparse.ArgumentParser(
        description="Import Manual IP Override studio into CVaaS",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  # Dry run — see what would be pushed
  python3 import_cvaas.py --url https://www.cv-staging.corp.arista.io \\
      --token $CVAAS_TOKEN --dry-run

  # Push studio definition only
  python3 import_cvaas.py --url https://www.cv-staging.corp.arista.io \\
      --token $CVAAS_TOKEN --studio-only

  # Push studio + inputs
  python3 import_cvaas.py --url https://www.cv-staging.corp.arista.io \\
      --token $CVAAS_TOKEN \\
      --inputs cvaas/manual_ip_override_inputs.yaml
""")
    p.add_argument("--url", required=True, help="CVaaS URL (e.g., https://www.arista.io)")
    p.add_argument("--token", required=True, help="Service account API token")
    p.add_argument("--inputs", help="Path to inputs YAML file")
    p.add_argument("--studio-only", action="store_true", help="Push studio definition only, no inputs")
    p.add_argument("--dry-run", action="store_true", help="Show what would be pushed without sending")
    args = p.parse_args()

    push_studio(args.url, args.token, dry_run=args.dry_run)

    if args.inputs and not args.studio_only:
        push_inputs(args.url, args.token, args.inputs, dry_run=args.dry_run)
    elif not args.studio_only and not args.dry_run:
        print("\n  Studio pushed. To also push inputs, add:")
        print("    --inputs cvaas/manual_ip_override_inputs.yaml\n")


if __name__ == "__main__":
    main()
