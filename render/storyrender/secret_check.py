"""A check for secret-shaped text, run before captured output is attached to a beat and before anything is drawn from it (v246).

A terminal clip shows whatever text it is given, so a token that was pasted into a captured output would be drawn into a film. Masking belongs where the
output is captured; this is the net under it. It is a pure function of the text (no Marvin, no files), so the terminal worker carries an identical copy
(`terminalcast/secret_check.py`) and both have the same tests.

It looks for the shapes a secret takes, not for secrets: a private-key block, an `Authorization` or bearer value, a JWT (`eyJ...`), a 32-character-or-longer
run of hex or base64, `password=` / `token=` / `secret=` / `api_key=` followed by a value, an AWS or Google access key, and, only when the story lists
them in `mask_words`, the names that must never appear (an internal host, a customer). It never reports the text it matched, only the line and the
kind, so a refusal message is safe to show and to keep in a log.

Let through on purpose, because every `describe` and every GitOps status prints them: a hex digest or container id that comes right after `sha256:` (and the other
digest names), `containerd://` and `docker://`; a 40-character commit id after `commit`, `revision`, `rev`, `sha`, `checkout`, `cherry-pick` or `show`; and a path (a run
that starts with `/` or has four or more of them). A masked value (`****`, `<redacted>`, `${TOKEN}`, `<none>`) is not a secret either.
It is a net, not a scanner: a secret in a shape not listed here gets through, so mask at the source.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

MAX_LISTED = 5  # findings named per file in a message; the rest are counted


@dataclass(frozen=True)
class Finding:
    line: int  # 1 is the first line of the text
    kind: str  # what it looks like, in words: never the text itself


_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
_AUTHORIZATION = re.compile(r"""(?i)\bauthorization\b["']?\s*[:=]\s*["']?(?:(?:bearer|basic|token|digest|negotiate)\s+)?([^\s"',;]+)""")
_BEARER = re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/=-]{8,})")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}")
_ASSIGNED = re.compile(r"""(?i)\b(?:pass(?:word|wd)?|token|secret|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret|auth[_-]?token)\b["']?\s*[=:]\s*(?:"([^"]*)"|'([^']*)'|([^\s"',;&)]+))""")
_CLOUD_KEY = re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA)[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_-]{35}\b")
_HEX = re.compile(r"(?<![0-9A-Za-z])[0-9a-fA-F]{32,}(?![0-9A-Za-z])")
_BASE64 = re.compile(r"(?<![A-Za-z0-9+/_=-])[A-Za-z0-9+/_-]{32,}={0,2}(?![A-Za-z0-9+/_=-])")
_REVISION_BEFORE = re.compile(r"(?i)\b(?:revision|rev|commit|sha1?|checkout|cherry-pick|show)\b[:= ]*$")  # a git commit id (40 hex characters) a GitOps tool or `git log` prints
_DIGEST_BEFORE = re.compile(r"(?i)(?:\bsha(?:1|224|256|384|512)|\bmd5)\s*[:=]\s*$|\b(?:containerd|docker|cri-o|crio|podman)://$|\bcommit\s+$")
_MASKED = re.compile(
    r"""(?ix)^(?: \*+ | x+ | \.{2,} | [-–—_]+ | <[^>]*> | \[[^\]]*\] | \{[^}]*\} | \$.* | `.* | %[A-Za-z_]+% | \*\*\*.*
       | redacted | masked | hidden | removed | none | null | nil | true | false | yes | no | empty | unset | n/a | bearer | basic | token | digest | negotiate )$"""
)
_MIN_VALUE = 4  # characters: `password=1` is not a secret anyone leaks


def _masked(value: str) -> bool:
    return len(value.strip()) < _MIN_VALUE or bool(_MASKED.fullmatch(value.strip()))


def _random_looking(run: str) -> bool:
    """A base64 run is a secret's shape only when it mixes lower case, upper case and digits: a pod name, a path or a UUID does not."""
    return any(c.islower() for c in run) and any(c.isupper() for c in run) and any(c.isdigit() for c in run)


def words_of(story: dict) -> list[str]:
    """The names a story refuses to show (its `mask_words` field: one per line, or separated by commas), without blanks."""
    raw = str((story or {}).get("mask_words") or "")
    return [w.strip() for w in re.split(r"[\n,]", raw) if w.strip()]


def scan(text: str, mask_words: Iterable[str] = ()) -> list[Finding]:
    """Where `text` holds something shaped like a secret, line by line, once per kind and line. Never carries the matched text."""
    refused = [w.lower() for w in mask_words if w and w.strip()]
    found: list[Finding] = []
    seen: set[tuple[int, str]] = set()

    def add(number: int, kind: str) -> None:
        if (number, kind) not in seen:
            seen.add((number, kind))
            found.append(Finding(number, kind))

    for number, line in enumerate(str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        if _PRIVATE_KEY.search(line):
            add(number, "a private key")
        if any(not _masked(m.group(1)) for m in _AUTHORIZATION.finditer(line)):
            add(number, "an Authorization header value")
        if any(not _masked(m.group(1)) for m in _BEARER.finditer(line)):
            add(number, "a bearer token")
        if _JWT.search(line):
            add(number, "a JWT-style token (eyJ...)")
        if any(not _masked(next((g for g in m.groups() if g is not None), "")) for m in _ASSIGNED.finditer(line)):
            add(number, "a value after password, token, secret or api key")
        if _CLOUD_KEY.search(line):
            add(number, "a cloud access key (AWS or Google)")
        for m in _HEX.finditer(line):
            before = line[: m.start()]
            if not _DIGEST_BEFORE.search(before) and not (len(m.group(0)) == 40 and _REVISION_BEFORE.search(before)):
                add(number, "a long hex or base64 string (32 or more characters)")
        for m in _BASE64.finditer(line):
            run = m.group(0)
            if _random_looking(run) and not run.startswith("/") and run.count("/") < 4 and not _DIGEST_BEFORE.search(line[: m.start()]):  # (a path is not a key)
                add(number, "a long hex or base64 string (32 or more characters)")
        lowered = line.lower()
        if any(word in lowered for word in refused):
            add(number, "a word on this story's Mask words list")
    return found


def refusal(label: str, found: list[Finding], *, lines: bool = True) -> str:
    """One plain sentence for a text that failed: its name, the line and what it looked like, never the text. `lines` False is for one-line text (a typed command)."""
    shown = found[:MAX_LISTED]
    parts = [f"{f.kind}{f' on line {f.line}' if lines else ''}" for f in shown]
    more = f" and {len(found) - len(shown)} more" if len(found) > len(shown) else ""
    return f"{label}: looks like it holds {'; '.join(parts)}{more}"


def check(texts: dict[str, str], mask_words: Iterable[str] = (), *, one_line: Iterable[str] = ()) -> list[str]:
    """`scan` for several named texts at once: one message for each that fails, in the order given. `one_line` names the texts that are a single line (a
    command, a name's value), whose message leaves the line number out."""
    words = list(mask_words)
    single = set(one_line)
    out = []
    for label, text in texts.items():
        if found := scan(text, words):
            out.append(refusal(label, found, lines=label not in single))
    return out


MASK_ADVICE = "Mask the value where the output was captured and upload it again; nothing is attached or drawn from a text that fails this check."
