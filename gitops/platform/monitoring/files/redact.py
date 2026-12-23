#!/usr/bin/env python3
"""Removes secrets and personal data. Used by the alert bridge on evidence, and by
.github/workflows/agent.yml to check what the model wrote before it becomes public.

    redact.py check plan  < text     exit 1 if anything sensitive is in the text
    redact.py check diff  < patch    the same, for the lines a patch adds
"""
import ipaddress
import re
import sys

# Unambiguous secrets and identifiers: redacted in evidence, refused in model output.
STRICT = [
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"),
    ("jwt", r"eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*"),
    ("aws key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("github token", r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    ("api key", r"\bsk-[A-Za-z0-9_-]{16,}"),
    ("password hash", r"SCRAM-SHA-256\$[^\s\"']+"),
    ("url password", r"(?<=://)[^\s:/@\"']*:[^\s/\"']+@"),
    ("email", r"[A-Za-z0-9._%+-]+(?:@|%40)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
    ("arn", r"arn:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:\d{12}:[^\s\"']*"),
    ("account id", r"(?<![\w.])(?!000000000000)\d{12}(?![\w.])"),
    ("aws host", r"\b[A-Za-z0-9._-]+\.(?:amazonaws\.com|compute\.internal|ec2\.internal)\b"),
    ("node name", r"\bip-\d{1,3}-\d{1,3}-\d{1,3}-\d{1,3}\b"),
]
# Looser patterns, for logs and prose: in source code they would match ordinary lines.
LOOSE = [
    r"(?i)\b(bearer|token|basic)(\s+)([A-Za-z0-9._~+/=-]{12,})",
    r"(?i)(password|passwd|secret|token|api[_-]?key|secret[_-]?access[_-]?key|authorization|cookie)"
    r"((?:\\*[\"'])?\s*[:=]\s*(?:\\*[\"'])?)((?:\\[^\s\"']|[^\s\"',;&}\\]){3,})",
    r"(?i)\b(password|passwd|secret)(\s+\\*[\"'])([^\"'\\]{3,})",
]
PLACEHOLDER = re.compile(r"[<$*({]")  # <redacted>, ${NAME}, ***
IPV4 = re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])")
IPV6 = re.compile(r"(?<![\w:])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![\w:])")
# Addresses that already appear in this repository and identify nobody.
PUBLIC_IPS = ("0.0.0.0", "127.0.0.1", "169.254.170.23", "10.10.0.0", "10.20.0.0")
EXAMPLE_MAIL = re.compile(r"(?:@|%40)(?:example\.(?:com|org|test)|users\.noreply\.github\.com)$|^git@github\.com$")


def _is_ipv6(text):
    try:
        return len(text) > 3 and ipaddress.ip_address(text).version == 6
    except ValueError:
        return False


def redact(text):
    for name, pattern in STRICT:
        text = re.sub(pattern, f"<{name}>", text)
    for pattern in LOOSE:
        text = re.sub(pattern, r"\1\2<redacted>", text)
    text = IPV4.sub("<ip>", text)
    return IPV6.sub(lambda m: "<ip>" if _is_ipv6(m[0]) else m[0], text)


def findings(text, loose=False):
    """Names of the kinds of sensitive data in text; never the values. loose: text that is
    not source code."""
    found = set()
    for pattern in LOOSE if loose else ():
        if any(not PLACEHOLDER.match(m[3]) for m in re.finditer(pattern, text)):
            found.add("credential")
    for name, pattern in STRICT:
        for match in re.finditer(pattern, text):
            if not (name == "email" and EXAMPLE_MAIL.search(match[0])):
                found.add(name)
    if any(m[0] not in PUBLIC_IPS for m in IPV4.finditer(text)) or any(_is_ipv6(m[0]) for m in IPV6.finditer(text)):
        found.add("ip address")
    return sorted(found)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "check" or sys.argv[2] not in ("plan", "diff"):
        sys.exit(__doc__)
    data = sys.stdin.read()
    if sys.argv[2] == "diff":
        data = "\n".join(line[1:] for line in data.splitlines() if line.startswith("+") and not line.startswith("+++ "))
    kinds = findings(data, loose=sys.argv[2] == "plan")
    if kinds:
        print(", ".join(kinds))
        sys.exit(1)
