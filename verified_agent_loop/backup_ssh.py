#!/usr/bin/env python3
"""verified-agent-loop — optional additive backup over SSH, verified by reading back from the destination.

    backup_ssh.py --config backup.json check                 # non-interactive SSH + destination
    backup_ssh.py --config backup.json init                  # create <parent>/<root_name>
    backup_ssh.py --config backup.json push --label L PATH…  # copy to <root>/<stamp>_<L>.partial, verify, finalize
    backup_ssh.py --config backup.json verify --label L      # re-read from the destination + restore test
    backup_ssh.py --config backup.json status --label L      # exit 0 only if the latest copy is VERIFIED
    backup_ssh.py --config backup.json restore --label L --to DIR
    backup_ssh.py --config backup.json list

Rules: SSH runs with BatchMode=yes (a password prompt is a failure: an interactive login does not
prove the loop can copy unattended); host keys are verified by SSH's normal mechanism and never
disabled; nothing is ever deleted on the destination (no delete command exists); copies live in
dated folders; a copy is VERIFIED only after every file was read back from the destination and
its SHA-256 matched, and restores succeeded in a temporary directory. Only POSIX `sh`, `mkdir`,
`cat`, `mv`, `ls`, `test` are needed on the destination. Secrets never appear in configs or logs.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

CHUNK = 1 << 20
STATES = ("VERIFIED", "INCOMPLETE", "HASH_MISMATCH", "RESTORE_FAILED")


class Backup:
    def __init__(self, cfg_path: str):
        cfg = json.loads(Path(cfg_path).read_text(encoding="utf-8"))
        if cfg.get("backup_schema_version") != 1:
            raise SystemExit("backup_schema_version must be 1")
        for k in ("host", "root_name", "status_dir"):
            if not cfg.get(k):
                raise SystemExit(f"backup config: '{k}' is required")
        unfilled = [k for k, v in cfg.items() if isinstance(v, str) and v.startswith("REPLACE_WITH_")]
        if unfilled:   # the shipped template never connects anywhere
            raise SystemExit(f"backup config still has template placeholders in {unfilled}: fill them first")
        if "password" in json.dumps(cfg).lower():
            raise SystemExit("backup config must not contain passwords (use an SSH key with ssh-agent)")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", cfg["root_name"]):
            raise SystemExit("root_name must be a plain folder name")
        self.cfg = cfg
        self.status_dir = Path(os.path.expanduser(cfg["status_dir"]))
        self.status_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ ssh
    def ssh_cmd(self, remote: str) -> list[str]:
        c = self.cfg
        cmd = [c.get("ssh_executable", "ssh"), "-o", "BatchMode=yes",
               "-o", f"ConnectTimeout={c.get('connect_timeout_s', 20)}"]
        if c.get("port"):
            cmd += ["-p", str(c["port"])]
        target = f"{c['user']}@{c['host']}" if c.get("user") else c["host"]
        return cmd + [target, remote]

    def sh(self, remote: str, timeout: int = 120, stdin=None) -> tuple[int, str]:
        try:
            p = subprocess.run(self.ssh_cmd(remote), capture_output=True, text=True, timeout=timeout, stdin=stdin)
            return p.returncode, (p.stdout + p.stderr).strip()
        except FileNotFoundError:
            return 127, "ssh executable not found"
        except subprocess.TimeoutExpired:
            return 124, "ssh timeout"

    def read_remote(self, path: str):
        """Stream a remote file; yields chunks. Raises RuntimeError on failure."""
        p = subprocess.Popen(self.ssh_cmd(f"cat {shlex.quote(path)}"), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        while True:
            b = p.stdout.read(CHUNK)
            if not b:
                break
            yield b
        if p.wait() != 0:
            raise RuntimeError(f"cannot read {path}: {p.stderr.read().decode(errors='ignore')[:200]}")

    # ------------------------------------------------------------------ destination
    def resolve_root(self) -> tuple[str | None, str]:
        """Parent folder: the configured one, or the account's home if it is the single writable option.
        Never guesses /volume1 or a share name."""
        par = self.cfg.get("parent_dir")
        if par:
            rc, out = self.sh(f"test -d {shlex.quote(par)} && test -w {shlex.quote(par)} && echo WRITABLE")
            if rc or "WRITABLE" not in out:
                return None, f"parent_dir {par} is not an existing writable folder for this account ({out[:120]})"
        else:
            rc, out = self.sh('cd ~ 2>/dev/null && test -w . && pwd')
            lines = [ln for ln in out.splitlines() if ln.startswith("/")]
            if rc or len(lines) != 1:
                return None, ("no unambiguous writable folder (home not available); set parent_dir in the config "
                              "to an authorized personal or project folder")
            par = lines[0]
        return f"{par.rstrip('/')}/{self.cfg['root_name']}", "ok"

    def check(self) -> int:
        rc, out = self.sh("echo VAL_SSH_OK")
        if rc or "VAL_SSH_OK" not in out:
            hint = " (unknown host key: connect once manually and verify the fingerprint)" if "host key" in out.lower() else ""
            print(f"FAIL non-interactive SSH (BatchMode=yes): rc {rc} {out[:200]}{hint}")
            return 1
        root, msg = self.resolve_root()
        if not root:
            print(f"FAIL destination: {msg}")
            return 1
        rc, out = self.sh(f"test -d {shlex.quote(root)} && echo EXISTS || echo MISSING")
        print(f"OK ssh non-interactive; destination root {root} ({'exists' if 'EXISTS' in out else 'run init to create'})")
        return 0

    def init(self) -> int:
        root, msg = self.resolve_root()
        if not root:
            print(f"FAIL {msg}")
            return 1
        rc, out = self.sh(f"mkdir -p {shlex.quote(root)} && test -w {shlex.quote(root)} && echo READY")
        print(f"{'OK' if 'READY' in out else 'FAIL'} {root} {out[:120] if rc else ''}")
        return 0 if "READY" in out else 1

    # ------------------------------------------------------------------ status records
    def record(self, label: str, data: dict) -> None:
        p = self.status_dir / f"{label}.json"
        hist = json.loads(p.read_text()).get("history", []) if p.exists() else []
        data["history"] = (hist + [{k: data[k] for k in ("state", "at", "remote_dir") if k in data}])[-20:]
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        os.replace(tmp, p)

    def latest_dir(self, root: str, label: str) -> str | None:
        rc, out = self.sh(f"cd {shlex.quote(root)} 2>/dev/null && ls -1d *_{shlex.quote(label)} *_{shlex.quote(label)}.partial 2>/dev/null")
        names = sorted(n for n in out.splitlines() if re.fullmatch(rf"\d{{8}}-\d{{6}}_{re.escape(label)}(\.partial)?", n))
        return f"{root}/{names[-1]}" if names else None

    # ------------------------------------------------------------------ push
    def push(self, label: str, sources: list[str]) -> int:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", label):
            print("FAIL label must be a plain name")
            return 1
        root, msg = self.resolve_root()
        if not root:
            print(f"FAIL {msg}")
            return 1
        try:
            files = self._collect(sources)
        except ValueError as exc:
            print(f"FAIL {exc}")   # rejected before anything is written to the destination
            return 1
        if not files:
            print("FAIL nothing to copy")
            return 1
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        final = f"{root}/{stamp}_{label}"
        partial = final + ".partial"
        rec = {"label": label, "remote_dir": partial, "state": "INCOMPLETE", "at": stamp, "files": len(files)}
        self.record(label, rec)
        manifest = {}
        for rel, src in files:
            dst = f"{partial}/{rel}"
            h = hashlib.sha256()
            p = subprocess.Popen(self.ssh_cmd(f"mkdir -p {shlex.quote(os.path.dirname(dst))} && "
                                              f"cat > {shlex.quote(dst + '.part')} && mv {shlex.quote(dst + '.part')} {shlex.quote(dst)}"),
                                 stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            try:
                with open(src, "rb") as fh:
                    for b in iter(lambda: fh.read(CHUNK), b""):
                        h.update(b)
                        p.stdin.write(b)
                p.stdin.close()
            except BrokenPipeError:
                pass
            if p.wait() != 0:
                print(f"FAIL upload {rel}: copy left INCOMPLETE at {partial}")
                return 1
            manifest[rel] = h.hexdigest()
        if len(manifest) != len(files):
            print(f"FAIL {len(files)} sources but {len(manifest)} manifest entries: copy left INCOMPLETE")
            return 1
        text = "".join(f"{v}  {k}\n" for k, v in sorted(manifest.items()))
        rc, out = self._put(partial + "/MANIFEST.sha256", text.encode())
        if rc:
            print(f"FAIL manifest upload: {out[:120]}")
            return 1
        rec.update(manifest_sha256=hashlib.sha256(text.encode()).hexdigest(), manifest=manifest)
        self.record(label, rec)
        state = self._verify_dir(partial, manifest, rec)
        if state != "VERIFIED":
            return 1
        rc, out = self.sh(f"mv {shlex.quote(partial)} {shlex.quote(final)} && "
                          f"printf '%s\\n' {shlex.quote(rec['manifest_sha256'])} > {shlex.quote(final + '/VERIFIED')}")
        if rc:
            rec["state"] = "INCOMPLETE"
            self.record(label, rec)
            print(f"FAIL finalize: {out[:120]}")
            return 1
        rec.update(remote_dir=final, state="VERIFIED")
        self.record(label, rec)
        print(f"VERIFIED {final} ({len(manifest)} files)")
        return 0

    def _put(self, dst: str, data: bytes) -> tuple[int, str]:
        p = subprocess.run(self.ssh_cmd(f"cat > {shlex.quote(dst)}"), input=data, capture_output=True)
        return p.returncode, (p.stdout + p.stderr).decode(errors="ignore")

    @staticmethod
    def _collect(sources: list[str]) -> list[tuple[str, str]]:
        out, roots = [], {}
        for s in sources:
            sp = Path(s).resolve()
            if sp.name in roots:   # same top-level name: files or folders would be merged or overwritten
                raise ValueError(f"destination path collision: '{sp.name}' <- {roots[sp.name]} and {sp} "
                                 "(rename or push them separately)")
            roots[sp.name] = sp
            if sp.is_file():
                out.append((sp.name, str(sp)))
            elif sp.is_dir():
                for f in sorted(sp.rglob("*")):
                    if f.is_file() and not f.is_symlink():
                        out.append((f"{sp.name}/{f.relative_to(sp)}", str(f)))
            else:
                raise SystemExit(f"source not found: {s}")
        seen, clash = {}, []
        for rel, src in out:   # two sources must never map to the same destination path
            if rel in seen:
                clash.append(f"{rel} <- {seen[rel]} and {src}")
            seen.setdefault(rel, src)
        if clash:
            raise ValueError("destination path collision (rename or push them separately): " + "; ".join(clash[:5]))
        return out

    # ------------------------------------------------------------------ verify / restore
    def _verify_dir(self, rdir: str, manifest: dict, rec: dict, restore: bool = True) -> str:
        """Read every file back from the destination and hash it; then restore-test in a temp dir."""
        bad = []
        tmp = Path(tempfile.mkdtemp(prefix="val-restore-"))
        try:
            for rel, want in sorted(manifest.items()):
                h, local = hashlib.sha256(), tmp / rel
                local.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with open(local, "wb") as fh:
                        for b in self.read_remote(f"{rdir}/{rel}"):
                            h.update(b)
                            fh.write(b)
                except RuntimeError as exc:
                    bad.append(f"{rel}: {exc}")
                    continue
                if h.hexdigest() != want:
                    bad.append(f"{rel}: hash mismatch")
            if bad:
                rec["state"], rec["errors"] = ("INCOMPLETE" if all("cannot read" in b for b in bad) else "HASH_MISMATCH"), bad[:20]
                self.record(rec["label"], rec)
                print(f"{rec['state']}: {bad[:3]}")
                return rec["state"]
            if restore:
                for rel in manifest:
                    if rel.endswith(".bundle"):
                        probe = tmp / (rel + ".probe")   # `git bundle verify` must run inside a repository
                        ok = subprocess.run(["git", "init", "-q", str(probe)], capture_output=True).returncode == 0 and \
                            subprocess.run(["git", "-C", str(probe), "bundle", "verify", str(tmp / rel)],
                                           capture_output=True).returncode == 0 and \
                            subprocess.run(["git", "clone", "-q", str(tmp / rel), str(tmp / (rel + ".clone"))],
                                           capture_output=True).returncode == 0
                        if not ok:
                            bad.append(f"{rel}: git bundle verify/clone failed")
                if bad:
                    rec["state"], rec["errors"] = "RESTORE_FAILED", bad
                    self.record(rec["label"], rec)
                    print(f"RESTORE_FAILED: {bad[:3]}")
                    return "RESTORE_FAILED"
            rec["state"], rec["verified_at"] = "VERIFIED", dt.datetime.now().isoformat(timespec="seconds")
            rec.pop("errors", None)
            self.record(rec["label"], rec)
            return "VERIFIED"
        finally:
            subprocess.run(["rm", "-rf", str(tmp)])

    def verify(self, label: str) -> int:
        root, msg = self.resolve_root()
        if not root:
            print(f"FAIL {msg}")
            return 1
        rdir = self.latest_dir(root, label)
        if not rdir:
            print(f"INCOMPLETE no copy for label {label}")
            return 1
        try:
            text = b"".join(self.read_remote(f"{rdir}/MANIFEST.sha256")).decode()
        except RuntimeError as exc:
            rec = {"label": label, "remote_dir": rdir, "state": "INCOMPLETE", "at": rdir.rsplit("/", 1)[1][:15]}
            self.record(label, rec)
            print(f"INCOMPLETE {exc}")
            return 1
        manifest = dict((ln.split("  ", 1)[1], ln.split("  ", 1)[0]) for ln in text.splitlines() if "  " in ln)
        local = self._status(label)
        rec = {**local, "label": label, "remote_dir": rdir}
        if local.get("manifest") and local["manifest"] != manifest:
            rec["state"] = "HASH_MISMATCH"
            self.record(label, rec)
            print("HASH_MISMATCH remote manifest differs from the local record")
            return 1
        state = self._verify_dir(rdir, manifest, rec)
        if state == "VERIFIED" and rdir.endswith(".partial"):
            rec["state"] = "INCOMPLETE"
            self.record(label, rec)
            print(f"INCOMPLETE content verified but the copy was never finalized ({rdir})")
            return 1
        print(f"{state} {rdir}")
        return 0 if state == "VERIFIED" else 1

    def _status(self, label: str) -> dict:
        p = self.status_dir / f"{label}.json"
        return json.loads(p.read_text()) if p.exists() else {}

    def status(self, label: str) -> int:
        rec = self._status(label)
        if rec.get("state") != "VERIFIED":
            print(f"{rec.get('state', 'NONE')} {label}: no verified copy")
            return 1
        rc, out = self.sh(f"cat {shlex.quote(rec['remote_dir'] + '/VERIFIED')}")
        if rc or out.strip() != rec.get("manifest_sha256"):
            print(f"INCOMPLETE {label}: destination marker missing or different")
            return 1
        print(f"VERIFIED {label} {rec['remote_dir']} at {rec.get('verified_at')}")
        return 0

    def restore(self, label: str, to: str) -> int:
        rec = self._status(label)
        if rec.get("state") != "VERIFIED":
            print(f"FAIL {label} has no verified copy")
            return 1
        dest = Path(to)
        if dest.exists() and any(dest.iterdir()):
            print(f"FAIL {dest} is not empty")
            return 1
        for rel, want in rec["manifest"].items():
            h, f = hashlib.sha256(), dest / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            with open(f, "wb") as fh:
                for b in self.read_remote(f"{rec['remote_dir']}/{rel}"):
                    h.update(b)
                    fh.write(b)
            if h.hexdigest() != want:
                print(f"HASH_MISMATCH {rel}")
                return 1
        print(f"RESTORED {len(rec['manifest'])} files into {dest}")
        return 0

    def list(self) -> int:
        root, msg = self.resolve_root()
        if not root:
            print(f"FAIL {msg}")
            return 1
        rc, out = self.sh(f"ls -1 {shlex.quote(root)} 2>/dev/null")
        print(out or "(empty)")
        return rc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("init")
    sub.add_parser("list")
    p = sub.add_parser("push")
    p.add_argument("--label", required=True)
    p.add_argument("paths", nargs="+")
    for name in ("verify", "status"):
        sub.add_parser(name).add_argument("--label", required=True)
    r = sub.add_parser("restore")
    r.add_argument("--label", required=True)
    r.add_argument("--to", required=True)
    a = ap.parse_args(argv)
    b = Backup(a.config)
    if a.cmd in ("check", "init", "list"):
        return getattr(b, a.cmd)()
    if a.cmd == "push":
        return b.push(a.label, a.paths)
    if a.cmd == "restore":
        return b.restore(a.label, a.to)
    return getattr(b, a.cmd)(a.label)


if __name__ == "__main__":
    sys.exit(main())
