#!/usr/bin/env python3
"""Stop private details from entering this public repo.

Looks only at what a change adds: lines in the diff, and commit messages.
Blocks specific 192.168.x.x addresses, public IPv4 addresses and Claude
session links. General ranges and well-known resolvers are fine.

  check-private-info.py --staged            pre-commit hook
  check-private-info.py --message FILE      commit-msg hook
  check-private-info.py --range BASE..HEAD  CI: every commit in the range

For a false positive, such as a version number or a test value, put
"allow-ip" in a comment on the same line.
"""
import ipaddress
import re
import subprocess
import sys

IPV4 = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(/\d{1,2})?(?!\w|\.\d)")
SESSION = re.compile(r"claude\.ai/code/session|Claude-Session\s*:", re.I)
SKIP = ("clusters/homelab/flux-system/gotk-components.yaml",)
RESOLVERS = {"1.1.1.1", "1.0.0.1", "8.8.8.8", "8.8.4.4", "9.9.9.9"}
LAN = ipaddress.ip_network("192.168.0.0/16")


def problems(text):
    if SESSION.search(text):
        yield "Claude session link"
    if "allow-ip" in text:
        return
    for m in IPV4.finditer(text):
        try:
            ip = ipaddress.ip_address(m[1])
        except ValueError:
            continue
        if m[0] == str(LAN) or m[1] in RESOLVERS:
            continue
        if ip in LAN:
            yield f"LAN address {m[0]}"
        elif ip.is_global and not ip.is_multicast:
            yield f"public address {m[0]}"


def git(*args):
    return subprocess.run(
        ["git", *args], check=True, capture_output=True
    ).stdout.decode(errors="replace")


def scan_diff(diff, where=""):
    path, line, in_hunk = "", 0, False
    for raw in diff.split("\n"):
        if raw.startswith("diff --git "):
            in_hunk = False
        elif not in_hunk and raw.startswith("+++ "):
            path = raw[4:].removeprefix("b/").rstrip("\t")
        elif m := re.match(r"@@ -\S+ \+(\d+)", raw):
            line, in_hunk = int(m[1]), True
        elif in_hunk and raw.startswith("+"):
            if path not in SKIP:
                for p in problems(raw[1:]):
                    yield f"{where}{path}:{line}: {p}"
            line += 1


def scan_message(text, where):
    for line in text.split("\n"):
        if line.startswith("# ------------------------ >8"):
            break
        if not line.startswith("#"):
            for p in problems(line):
                yield f"{where}: {p}"


DIFF = ("--unified=0", "--no-color", "--no-ext-diff", "--no-textconv",
        "--src-prefix=a/", "--dst-prefix=b/")


def main(argv):
    if argv == ["--staged"]:
        found = list(scan_diff(git("diff", "--cached", *DIFF)))
    elif len(argv) == 2 and argv[0] == "--message":
        with open(argv[1], errors="replace") as f:
            found = list(scan_message(f.read(), "commit message"))
    elif len(argv) == 2 and argv[0] == "--range":
        found = []
        for c in git("rev-list", "--reverse", argv[1]).split():
            found += scan_message(git("show", "-s", "--format=%B", c), f"{c[:8]} message")
            found += scan_diff(git("show", "-m", "--format=", *DIFF, c), f"{c[:8]} ")
    else:
        sys.exit(__doc__)
    if found:
        print("Private details found (this repo is public):", file=sys.stderr)
        for f in found:
            print("  " + f, file=sys.stderr)
        print("Use ${VIP_PREFIX}.<n> or ${LAN_CIDR}, or an HSM secret. For a false"
              ' positive, add "allow-ip" in a comment on that line.', file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
