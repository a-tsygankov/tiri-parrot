"""Import the wheel-guard STEP files into a new Onshape document.

Run on the machine that holds the keys:
    python hardware/wheel-guards/onshape_import.py --keys C:/path/onshape-account.local.txt

The key file may hold other lines (such as a login). Only lines that look like
    access_key = ...      secret_key: ...      (also "access key", "accessKey")
are used. Key values are kept in memory only: never printed, logged or written.
Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

API = "https://cad.onshape.com/api/v6"
HERE = Path(__file__).resolve().parent
DEFAULT_FILES = ["assembly_robot_coords.step"]


def load_auth(path: Path) -> str:
    found = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        m = re.match(r"\s*(access|secret)[\s_-]?key\s*[:=]?\s*[\"']?([^\s\"']+)", line, re.I)
        if m:
            found[m.group(1).lower()] = m.group(2)
    missing = [k for k in ("access", "secret") if k not in found]
    if missing:
        raise SystemExit(f"key file has no {' or '.join(m + '_key' for m in missing)} line "
                         "(values are not shown)")
    token = base64.b64encode(f"{found['access']}:{found['secret']}".encode()).decode()
    found.clear()
    return "Basic " + token


def call(auth, method, path, body=None, content_type="application/json"):
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    req = urllib.request.Request(API + path, data=data, method=method, headers={
        "Authorization": auth, "Accept": "application/json", "Content-Type": content_type})
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            raw = res.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        # The error body comes from Onshape and never contains our keys.
        raise SystemExit(f"{method} {path}: HTTP {e.code} {e.read()[:300].decode(errors='replace')}")


def multipart(fields: dict, file_path: Path):
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                  f"filename=\"{file_path.name}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode())
    parts.append(file_path.read_bytes())
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keys", required=True, type=Path, help="file with access_key and secret_key lines")
    ap.add_argument("--name", default="Tiri wheel guards")
    ap.add_argument("--did", help="import into this existing document instead of creating one")
    ap.add_argument("files", nargs="*", help=f"STEP files in print/ (default: {DEFAULT_FILES})")
    args = ap.parse_args()
    auth = load_auth(args.keys)

    if args.did:
        doc = call(auth, "GET", f"/documents/{args.did}")
    else:
        doc = call(auth, "POST", "/documents", {"name": args.name})
    did, wid = doc["id"], doc["defaultWorkspace"]["id"]
    print(f"document https://cad.onshape.com/documents/{did}/w/{wid}")

    for name in args.files or DEFAULT_FILES:
        path = Path(name) if Path(name).is_file() else HERE / "print" / name
        body, ctype = multipart({"translate": "true", "flattenAssemblies": "false",
                                 "createComposite": "false", "unit": "millimeter"}, path)
        res = call(auth, "POST", f"/blobelements/d/{did}/w/{wid}", body, ctype)
        tid = res.get("translationId")
        print(f"uploaded {path.name}; translating" if tid else f"uploaded {path.name}")
        state = "ACTIVE"
        for wait in (1, 2, 4, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8):
            if not tid:
                break
            time.sleep(wait)
            t = call(auth, "GET", f"/translations/{tid}")
            state = t.get("requestState")
            if state != "ACTIVE":
                break
        if tid:
            print(f"  translation {state}" + (f": {t.get('failureReason')}" if state == "FAILED" else ""))
            if state != "DONE":
                sys.exit(1)

    tabs = call(auth, "GET", f"/documents/d/{did}/w/{wid}/elements")
    for el in tabs:
        print(f"  tab {el.get('elementType', '?'):12s} {el.get('name')}")


if __name__ == "__main__":
    main()
