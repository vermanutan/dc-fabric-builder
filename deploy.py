#!/usr/bin/env python3
"""
Deploy — push generated EOS configs to CVaaS, CVP, or directly via eAPI.

Usage:
  python3 deploy.py cvaas  --url https://... --token TOKEN --configs output/dc1/
  python3 deploy.py cvp    --url https://... --user admin --password pass --configs output/dc1/
  python3 deploy.py eapi   --user admin --password admin --configs output/dc1/

All subcommands support --dry-run and --filter <hostname-pattern>.

Requirements:  pip3 install requests
"""

import argparse
import glob
import json
import os
import re
import sys
import urllib.request
import urllib.error
import ssl

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

# ═══════════════════════════════════════════════════════════════
#  HELPERS
# ═══════════════════════════════════════════════════════════════

def _load_configs(path, filt=None):
    """Load .cfg files from a directory or single file → {hostname: content}."""
    configs = {}
    if os.path.isdir(path):
        files = sorted(glob.glob(os.path.join(path, "*.cfg")))
    elif os.path.isfile(path):
        files = [path]
    else:
        print(f"  Error: {path} not found")
        sys.exit(1)

    for f in files:
        content = open(f).read()
        name = os.path.basename(f).replace(".cfg", "")
        if filt and filt not in name:
            continue
        configs[name] = content
    return configs


def _extract_mgmt_ip(config_text):
    """Parse management IP from EOS config text."""
    in_mgmt = False
    for line in config_text.splitlines():
        stripped = line.strip()
        if re.match(r"interface Management\d", stripped):
            in_mgmt = True
            continue
        if in_mgmt and stripped.startswith("ip address"):
            ip_cidr = stripped.split("ip address")[-1].strip()
            return ip_cidr.split("/")[0]
        if in_mgmt and stripped.startswith("!") or (in_mgmt and stripped.startswith("interface ")):
            in_mgmt = False
    return None


def _print_results(results):
    print(f"\n  {'Hostname':<30} {'Status':<12} {'Details'}")
    print(f"  {'─'*30} {'─'*12} {'─'*40}")
    ok = fail = skip = 0
    for r in results:
        sym = "✓" if r["status"] == "success" else ("⊘" if r["status"] == "skipped" else "✗")
        print(f"  {r['hostname']:<30} {sym} {r['status']:<10} {r.get('message','')}")
        if r["status"] == "success": ok += 1
        elif r["status"] == "failed": fail += 1
        else: skip += 1
    print(f"\n  Total: {ok} success, {fail} failed, {skip} skipped\n")


def _ensure_requests():
    if not HAS_REQUESTS:
        print("\n  'requests' library required. Install:\n    pip3 install requests\n")
        sys.exit(1)


def _session(verify_ssl=True):
    s = requests.Session()
    if not verify_ssl:
        s.verify = False
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    return s


# ═══════════════════════════════════════════════════════════════
#  CVaaS — push as static configlets via Resource API
# ═══════════════════════════════════════════════════════════════

def deploy_cvaas(args):
    _ensure_requests()
    configs = _load_configs(args.configs, args.filter)
    if not configs:
        print("  No config files found."); return []

    url = args.url.rstrip("/")
    headers = {
        "Authorization": f"Bearer {args.token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    sess = _session(not args.no_verify_ssl)
    sess.headers.update(headers)
    results = []

    print(f"\n  CVaaS Deploy → {url}")
    print(f"  Configs: {len(configs)} devices")
    if args.dry_run:
        print("  MODE: DRY RUN\n")

    # Step 1: Get device inventory for serial number lookup
    device_map = {}
    if not args.dry_run:
        try:
            r = sess.post(f"{url}/api/resources/inventory/v1/DeviceService/GetAll",
                          json={"partialEqFilter": []})
            if r.status_code == 200:
                for dev in r.json().get("data", []):
                    result = dev.get("result", {})
                    key = result.get("key", {})
                    hostname = result.get("hostname", "")
                    serial = key.get("deviceId", "")
                    if hostname and serial:
                        device_map[hostname] = serial
            print(f"  Inventory: {len(device_map)} devices found in CVaaS\n")
        except Exception as e:
            print(f"  Warning: Could not fetch inventory: {e}\n")

    # Step 2: Create configlets + assign
    for hostname, content in configs.items():
        configlet_name = f"DC-Fabric-{hostname}"

        if args.dry_run:
            serial = device_map.get(hostname, "<serial>")
            results.append({
                "hostname": hostname,
                "status": "skipped",
                "message": f"DRY RUN — would create configlet '{configlet_name}' "
                           f"({len(content)} bytes)",
            })
            continue

        # Create configlet
        try:
            payload = {
                "value": {
                    "key": {"configletId": configlet_name},
                    "displayName": configlet_name,
                    "description": f"Generated by DC Fabric Builder for {hostname}",
                    "body": content,
                    "migratePrepare": "CONFIGLET_MIGRATE_PREPARE_UNSPECIFIED",
                }
            }
            r = sess.post(
                f"{url}/api/resources/configlet/v1/ConfigletConfig",
                json=payload)

            if r.status_code not in (200, 201):
                results.append({
                    "hostname": hostname, "status": "failed",
                    "message": f"Configlet create failed: {r.status_code} {r.text[:200]}",
                })
                continue

            # Assign to device if serial found
            serial = device_map.get(hostname)
            msg = f"Configlet '{configlet_name}' created"
            if serial:
                assign_payload = {
                    "value": {
                        "key": {"configletAssignmentId": f"assign-{configlet_name}"},
                        "configletIds": {"values": [configlet_name]},
                        "query": f"device:{serial}",
                        "matchPolicy": "MATCH_POLICY_MATCH_ALL",
                    }
                }
                ra = sess.post(
                    f"{url}/api/resources/configlet/v1/ConfigletAssignmentConfig",
                    json=assign_payload)
                if ra.status_code in (200, 201):
                    msg += f" + assigned to {hostname} ({serial})"
                else:
                    msg += f" (assign failed: {ra.status_code})"
            else:
                msg += " (device not in inventory — assign manually)"

            results.append({"hostname": hostname, "status": "success", "message": msg})
        except Exception as e:
            results.append({
                "hostname": hostname, "status": "failed",
                "message": str(e)[:200],
            })

    _print_results(results)
    if not args.dry_run:
        print(f"  Next: Go to CVaaS → Workspaces → review configlets → Submit workspace")
        print(f"        Then create a Change Control to push to devices.\n")
    return results


# ═══════════════════════════════════════════════════════════════
#  CVP — push as static configlets via REST API
# ═══════════════════════════════════════════════════════════════

def deploy_cvp(args):
    _ensure_requests()
    configs = _load_configs(args.configs, args.filter)
    if not configs:
        print("  No config files found."); return []

    url = args.url.rstrip("/")
    sess = _session(not args.no_verify_ssl)
    results = []

    print(f"\n  CVP Deploy → {url}")
    print(f"  Configs: {len(configs)} devices")
    if args.dry_run:
        print("  MODE: DRY RUN\n")

    # Step 1: Authenticate
    if not args.dry_run:
        try:
            r = sess.post(f"{url}/cvpservice/login/authenticate.do",
                          json={"userId": args.user, "password": args.password})
            if r.status_code != 200:
                print(f"  Auth failed: {r.status_code} {r.text[:200]}")
                return []
            print(f"  Authenticated as '{args.user}'\n")
        except Exception as e:
            print(f"  Connection failed: {e}")
            return []

    # Step 2: Get device inventory
    device_map = {}
    if not args.dry_run:
        try:
            r = sess.get(f"{url}/cvpservice/inventory/devices",
                         params={"provisioned": "true"})
            if r.status_code == 200:
                for dev in r.json():
                    device_map[dev.get("hostname", "")] = {
                        "serial": dev.get("serialNumber", ""),
                        "sysMAC": dev.get("systemMacAddress", ""),
                        "key": dev.get("key", ""),
                        "fqdn": dev.get("fqdn", ""),
                    }
            print(f"  Inventory: {len(device_map)} devices found in CVP\n")
        except Exception as e:
            print(f"  Warning: Could not fetch inventory: {e}\n")

    # Step 3: Create configlets + assign
    task_ids = []
    for hostname, content in configs.items():
        configlet_name = f"DC-Fabric-{hostname}"

        if args.dry_run:
            results.append({
                "hostname": hostname, "status": "skipped",
                "message": f"DRY RUN — would create configlet '{configlet_name}' "
                           f"({len(content)} bytes)",
            })
            continue

        try:
            # Create configlet
            r = sess.post(f"{url}/cvpservice/configlet/addConfiglet.do",
                          json={"config": content, "name": configlet_name})
            if r.status_code != 200 or r.json().get("errorCode"):
                err = r.json().get("errorMessage", r.text[:200])
                # Try update if configlet already exists
                r2 = sess.get(f"{url}/cvpservice/configlet/getConfigletByName.do",
                              params={"name": configlet_name})
                if r2.status_code == 200 and r2.json().get("key"):
                    existing_key = r2.json()["key"]
                    r3 = sess.post(
                        f"{url}/cvpservice/configlet/updateConfiglet.do",
                        json={"config": content, "name": configlet_name,
                              "key": existing_key})
                    if r3.status_code != 200:
                        results.append({
                            "hostname": hostname, "status": "failed",
                            "message": f"Update failed: {r3.text[:200]}",
                        })
                        continue
                else:
                    results.append({
                        "hostname": hostname, "status": "failed",
                        "message": f"Create failed: {err}",
                    })
                    continue

            msg = f"Configlet '{configlet_name}' created/updated"

            # Assign to device if found
            dev_info = device_map.get(hostname)
            if dev_info:
                configlet_key_resp = sess.get(
                    f"{url}/cvpservice/configlet/getConfigletByName.do",
                    params={"name": configlet_name})
                if configlet_key_resp.status_code == 200:
                    clet = configlet_key_resp.json()
                    try:
                        assign_r = sess.post(
                            f"{url}/cvpservice/provisioning/addTempAction.do",
                            json={
                                "data": [{
                                    "info": f"Assign {configlet_name} to {hostname}",
                                    "infoPreview": f"Assign configlet {configlet_name}",
                                    "action": "associate",
                                    "nodeType": "configlet",
                                    "nodeId": "",
                                    "configletList": [clet],
                                    "nodeIpAddress": dev_info.get("key", ""),
                                    "nodeTargetIpAddress": dev_info.get("key", ""),
                                    "toId": dev_info.get("key", ""),
                                    "toIdType": "netelement",
                                }]
                            })
                        if assign_r.status_code == 200:
                            task_data = assign_r.json().get("data", {})
                            if isinstance(task_data, dict) and task_data.get("taskIds"):
                                task_ids.extend(task_data["taskIds"])
                            msg += f" + assigned to {hostname}"
                        else:
                            msg += f" (assign: {assign_r.status_code})"
                    except Exception as ae:
                        msg += f" (assign error: {ae})"
            else:
                msg += " (device not in inventory — assign manually)"

            results.append({"hostname": hostname, "status": "success", "message": msg})
        except Exception as e:
            results.append({
                "hostname": hostname, "status": "failed",
                "message": str(e)[:200],
            })

    _print_results(results)
    if not args.dry_run:
        if task_ids:
            print(f"  Tasks created: {task_ids}")
        print(f"  Next: Go to CVP → Provisioning → review pending tasks")
        print(f"        Create Change Control → approve → execute\n")
    return results


# ═══════════════════════════════════════════════════════════════
#  eAPI — push to switches via config session (atomic, safe)
# ═══════════════════════════════════════════════════════════════

def _eapi_call(mgmt_ip, user, password, cmds, verify_ssl=True):
    """Send commands via eAPI JSON-RPC. Returns (success, result_or_error)."""
    eapi_url = f"https://{mgmt_ip}/command-api"
    payload = {
        "jsonrpc": "2.0", "method": "runCmds", "id": "deploy",
        "params": {"version": 1, "cmds": cmds, "format": "json"},
    }
    if HAS_REQUESTS:
        sess = _session(verify_ssl)
        r = sess.post(eapi_url, auth=(user, password),
                      json=payload, timeout=60)
        if r.status_code == 200:
            body = r.json()
            if "error" in body:
                return False, body["error"].get("message", str(body["error"]))
            return True, body.get("result", [])
        return False, f"HTTP {r.status_code}"
    else:
        import base64
        ctx = ssl.create_default_context()
        if not verify_ssl:
            ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
        req = urllib.request.Request(eapi_url, json.dumps(payload).encode(),
            {"Content-Type": "application/json",
             "Authorization": "Basic " + base64.b64encode(
                 f"{user}:{password}".encode()).decode()})
        resp = urllib.request.urlopen(req, context=ctx, timeout=60)
        body = json.loads(resp.read())
        if "error" in body:
            return False, body["error"].get("message", "")
        return True, body.get("result", [])


def deploy_eapi(args):
    configs = _load_configs(args.configs, args.filter)
    if not configs:
        print("  No config files found."); return []

    verify_ssl = not args.no_verify_ssl
    inventory = {}
    if hasattr(args, 'inventory') and args.inventory:
        for pair in args.inventory.split(","):
            if "=" in pair:
                h, ip = pair.split("=", 1)
                inventory[h.strip()] = ip.strip()

    results = []

    print(f"\n  eAPI Deploy (config session)")
    print(f"  Configs: {len(configs)} devices")
    if inventory:
        print(f"  Inventory: {len(inventory)} management IPs provided")
    if args.dry_run:
        print("  MODE: DRY RUN\n")
    else:
        print(f"  Using config sessions for atomic commit\n")

    for hostname, content in configs.items():
        mgmt_ip = inventory.get(hostname) or _extract_mgmt_ip(content)
        if not mgmt_ip:
            results.append({
                "hostname": hostname, "status": "failed",
                "message": "No management IP — add to inventory or config",
            })
            continue

        config_lines = []
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("!") or stripped == "end" or not stripped:
                continue
            if stripped.startswith("hostname "):
                continue
            config_lines.append(line.rstrip())

        session_name = f"DC-FABRIC-{hostname}"

        if args.dry_run:
            results.append({
                "hostname": hostname, "status": "skipped",
                "message": f"DRY RUN — {len(config_lines)} lines → {mgmt_ip} "
                           f"(session: {session_name})",
            })
            continue

        try:
            # Step 1: Create config session and push commands
            cmds = (["enable", f"configure session {session_name}"]
                    + config_lines
                    + ["end"])
            ok, res = _eapi_call(mgmt_ip, args.user, args.password,
                                 cmds, verify_ssl)
            if not ok:
                results.append({
                    "hostname": hostname, "status": "failed",
                    "message": f"Session create failed: {res}",
                })
                continue

            # Step 2: Show diff (for logging)
            ok2, diff_res = _eapi_call(
                mgmt_ip, args.user, args.password,
                ["enable",
                 f"show session-config named {session_name} diffs"],
                verify_ssl)
            diff_lines = 0
            if ok2 and diff_res:
                diff_text = diff_res[-1].get("output", "") if isinstance(diff_res[-1], dict) else ""
                diff_lines = len([l for l in diff_text.splitlines() if l.strip()])

            # Step 3: Commit the session
            ok3, commit_res = _eapi_call(
                mgmt_ip, args.user, args.password,
                ["enable", f"configure session {session_name} commit"],
                verify_ssl)
            if ok3:
                results.append({
                    "hostname": hostname, "status": "success",
                    "message": f"Session '{session_name}' committed on {mgmt_ip} "
                               f"({len(config_lines)} lines, {diff_lines} diffs)",
                })
            else:
                # Abort on commit failure
                _eapi_call(mgmt_ip, args.user, args.password,
                           ["enable", f"configure session {session_name} abort"],
                           verify_ssl)
                results.append({
                    "hostname": hostname, "status": "failed",
                    "message": f"Commit failed (aborted): {commit_res}",
                })
        except Exception as e:
            results.append({
                "hostname": hostname, "status": "failed",
                "message": str(e)[:200],
            })

    _print_results(results)
    return results


# ═══════════════════════════════════════════════════════════════
#  LIBRARY ENTRY POINT (called by GUI via app.py)
# ═══════════════════════════════════════════════════════════════

def deploy_from_gui(method, auth, configs_dict, dry_run=False):
    """
    Called by app.py /api/deploy endpoint.
    method: "cvaas" | "cvp" | "eapi"
    auth: {url, token} or {url, user, password} or {user, password}
    configs_dict: {hostname: config_text, ...}
    Returns: [{hostname, status, message}, ...]
    """
    results = []
    verify_ssl = not auth.get("no_verify_ssl", False)

    if method == "cvaas":
        _ensure_requests()
        url = auth["url"].rstrip("/")
        sess = _session(verify_ssl)
        sess.headers.update({
            "Authorization": f"Bearer {auth['token']}",
            "Content-Type": "application/json",
        })

        device_map = {}
        if not dry_run:
            try:
                r = sess.post(f"{url}/api/resources/inventory/v1/DeviceService/GetAll",
                              json={"partialEqFilter": []})
                if r.status_code == 200:
                    for dev in r.json().get("data", []):
                        res = dev.get("result", {})
                        hn = res.get("hostname", "")
                        sn = res.get("key", {}).get("deviceId", "")
                        if hn and sn:
                            device_map[hn] = sn
            except Exception:
                pass

        for hostname, content in configs_dict.items():
            if hostname.endswith(".txt"):
                continue
            cname = f"DC-Fabric-{hostname}"
            if dry_run:
                results.append({"hostname": hostname, "status": "skipped",
                                "message": f"DRY RUN — '{cname}' ({len(content)} bytes)"})
                continue
            try:
                r = sess.post(f"{url}/api/resources/configlet/v1/ConfigletConfig",
                              json={"value": {"key": {"configletId": cname},
                                              "displayName": cname, "body": content}})
                msg = f"Configlet '{cname}' "
                msg += "created" if r.status_code in (200, 201) else f"error {r.status_code}"
                serial = device_map.get(hostname)
                if serial and r.status_code in (200, 201):
                    ra = sess.post(f"{url}/api/resources/configlet/v1/ConfigletAssignmentConfig",
                                   json={"value": {"key": {"configletAssignmentId": f"assign-{cname}"},
                                                   "configletIds": {"values": [cname]},
                                                   "query": f"device:{serial}"}})
                    msg += " + assigned" if ra.status_code in (200, 201) else ""
                results.append({"hostname": hostname,
                                "status": "success" if r.status_code in (200, 201) else "failed",
                                "message": msg})
            except Exception as e:
                results.append({"hostname": hostname, "status": "failed", "message": str(e)[:200]})

    elif method == "cvp":
        _ensure_requests()
        url = auth["url"].rstrip("/")
        sess = _session(verify_ssl)
        if not dry_run:
            r = sess.post(f"{url}/cvpservice/login/authenticate.do",
                          json={"userId": auth["user"], "password": auth["password"]})
            if r.status_code != 200:
                return [{"hostname": "AUTH", "status": "failed", "message": f"Login failed: {r.status_code}"}]

        for hostname, content in configs_dict.items():
            if hostname.endswith(".txt"):
                continue
            cname = f"DC-Fabric-{hostname}"
            if dry_run:
                results.append({"hostname": hostname, "status": "skipped",
                                "message": f"DRY RUN — '{cname}' ({len(content)} bytes)"})
                continue
            try:
                r = sess.post(f"{url}/cvpservice/configlet/addConfiglet.do",
                              json={"config": content, "name": cname})
                if r.status_code == 200 and not r.json().get("errorCode"):
                    results.append({"hostname": hostname, "status": "success",
                                    "message": f"Configlet '{cname}' created"})
                else:
                    r2 = sess.get(f"{url}/cvpservice/configlet/getConfigletByName.do",
                                  params={"name": cname})
                    if r2.status_code == 200 and r2.json().get("key"):
                        r3 = sess.post(f"{url}/cvpservice/configlet/updateConfiglet.do",
                                       json={"config": content, "name": cname,
                                             "key": r2.json()["key"]})
                        results.append({"hostname": hostname,
                                        "status": "success" if r3.status_code == 200 else "failed",
                                        "message": f"Configlet '{cname}' updated"})
                    else:
                        results.append({"hostname": hostname, "status": "failed",
                                        "message": r.json().get("errorMessage", "Unknown error")[:200]})
            except Exception as e:
                results.append({"hostname": hostname, "status": "failed", "message": str(e)[:200]})

    elif method == "eapi":
        inventory = auth.get("inventory", {})
        for hostname, content in configs_dict.items():
            if hostname.endswith(".txt"):
                continue
            mgmt_ip = inventory.get(hostname) or _extract_mgmt_ip(content)
            if not mgmt_ip:
                results.append({"hostname": hostname, "status": "failed",
                                "message": "No management IP — add to Inventory"})
                continue
            config_lines = [l.rstrip() for l in content.splitlines()
                            if l.strip() and not l.strip().startswith("!")
                            and l.strip() != "end" and not l.strip().startswith("hostname ")]
            session_name = f"DC-FABRIC-{hostname}"
            if dry_run:
                results.append({"hostname": hostname, "status": "skipped",
                                "message": f"DRY RUN — {len(config_lines)} lines → {mgmt_ip} "
                                           f"(session: {session_name})"})
                continue
            try:
                user, pw = auth["user"], auth["password"]
                ok, res = _eapi_call(mgmt_ip, user, pw,
                    ["enable", f"configure session {session_name}"] + config_lines + ["end"],
                    verify_ssl)
                if not ok:
                    results.append({"hostname": hostname, "status": "failed",
                                    "message": f"Session failed: {res}"})
                    continue
                ok3, _ = _eapi_call(mgmt_ip, user, pw,
                    ["enable", f"configure session {session_name} commit"], verify_ssl)
                if ok3:
                    results.append({"hostname": hostname, "status": "success",
                                    "message": f"Session '{session_name}' committed on {mgmt_ip}"})
                else:
                    _eapi_call(mgmt_ip, user, pw,
                        ["enable", f"configure session {session_name} abort"], verify_ssl)
                    results.append({"hostname": hostname, "status": "failed",
                                    "message": f"Commit failed — session aborted"})
            except Exception as e:
                results.append({"hostname": hostname, "status": "failed", "message": str(e)[:200]})

    return results


# ═══════════════════════════════════════════════════════════════
#  CLI
# ═══════════════════════════════════════════════════════════════

def main():
    p = argparse.ArgumentParser(
        description="Deploy EOS configs to CVaaS, CVP, or directly via eAPI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  # CVaaS — push as configlets (requires workspace review)
  python3 deploy.py cvaas --url https://www.arista.io --token $TOKEN --configs output/dc1/

  # CVP — push as configlets (creates change control tasks)
  python3 deploy.py cvp --url https://cvp.local --user admin --password pass --configs output/dc1/

  # eAPI — push directly to switches (lab/dev only!)
  python3 deploy.py eapi --user admin --password admin --configs output/dc1/

  # Dry run any method
  python3 deploy.py cvaas --url ... --token ... --configs output/dc1/ --dry-run

  # Push only spines
  python3 deploy.py eapi --user admin --password admin --configs output/dc1/ --filter spine
""")
    sub = p.add_subparsers(dest="method")

    # CVaaS
    cv = sub.add_parser("cvaas", help="Push as configlets to CVaaS (cloud)")
    cv.add_argument("--url", required=True, help="CVaaS URL")
    cv.add_argument("--token", required=True, help="Service account API token")
    cv.add_argument("--configs", required=True, help="Directory or file with .cfg configs")
    cv.add_argument("--filter", help="Only push hostnames containing this string")
    cv.add_argument("--dry-run", action="store_true", help="Preview without pushing")
    cv.add_argument("--no-verify-ssl", action="store_true")

    # CVP
    cp = sub.add_parser("cvp", help="Push as configlets to CVP (on-prem)")
    cp.add_argument("--url", required=True, help="CVP URL")
    cp.add_argument("--user", required=True, help="CVP username")
    cp.add_argument("--password", required=True, help="CVP password")
    cp.add_argument("--configs", required=True, help="Directory or file with .cfg configs")
    cp.add_argument("--filter", help="Only push hostnames containing this string")
    cp.add_argument("--dry-run", action="store_true", help="Preview without pushing")
    cp.add_argument("--no-verify-ssl", action="store_true")

    # eAPI
    ea = sub.add_parser("eapi", help="Push to switches via eAPI config session")
    ea.add_argument("--user", required=True, help="Switch username")
    ea.add_argument("--password", required=True, help="Switch password")
    ea.add_argument("--configs", required=True, help="Directory or file with .cfg configs")
    ea.add_argument("--inventory", help="Management IPs: hostname1=ip1,hostname2=ip2,...")
    ea.add_argument("--filter", help="Only push hostnames containing this string")
    ea.add_argument("--dry-run", action="store_true", help="Preview without pushing")
    ea.add_argument("--no-verify-ssl", action="store_true")

    args = p.parse_args()
    if not args.method:
        p.print_help()
        return

    if args.method == "cvaas":
        deploy_cvaas(args)
    elif args.method == "cvp":
        deploy_cvp(args)
    elif args.method == "eapi":
        deploy_eapi(args)


if __name__ == "__main__":
    main()
