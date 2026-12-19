"""Secret-file policy and lane-aware tightening. Content-blind by design.

A file is secret if its SHA-256 is registered in config/protection.yaml, or its
name matches a registered pattern. The hash is the real control: renaming a file
changes the name, never the hash. The name patterns are a fallback for callers
that cannot hash (and are honest about that: a renamed file with no hash is not
caught).

Secret files are blocked unconditionally, whatever the user's risk. The
behavioural lane (AUTO_FLAG / ANALYST_REVIEW / MONITOR / SUPPRESSED) only
tightens the *rest* of the traffic: held external mail, blocked domains.

Only names, sizes, hashes and domains ever reach this module. engine/ must not
import from api/.
"""
from __future__ import annotations

import fnmatch
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import yaml

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "protection.yaml"
LANES = ("AUTO_FLAG", "ANALYST_REVIEW", "MONITOR", "SUPPRESSED")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class FileDecision:
    name: str
    sha256: str
    allowed: bool
    reason: str = ""
    rule: str = ""            # "hash" | "pattern" | "" (allowed)

    def as_dict(self) -> dict:
        return {"name": self.name, "allow": self.allowed, "reason": self.reason, "rule": self.rule}


@dataclass(frozen=True)
class Policy:
    hashes: dict[str, str]                 # sha256 -> label of the registered secret
    name_patterns: tuple[str, ...]
    raw: dict

    # ---------------------------------------------------------------- files
    def decide(self, name: str, sha256: str | None = None) -> FileDecision:
        digest = (sha256 or "").strip().lower()
        if digest and digest in self.hashes:
            label = self.hashes[digest]
            return FileDecision(name, digest, False,
                                f"Blocked: this file is registered as secret ({label}). Renaming does not change that.", "hash")
        base = (name or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
        for pat in self.name_patterns:
            if fnmatch.fnmatch(base, pat.lower()):
                return FileDecision(name, digest, False,
                                    f"Blocked: the file name matches the secret-file pattern '{pat}'.", "pattern")
        return FileDecision(name, digest, True)

    def decide_all(self, items: Iterable[tuple[str, str | None]]) -> list[FileDecision]:
        return [self.decide(n, h) for n, h in items]

    # -------------------------------------------------------- lane tightening
    def mail_action(self, lane: str | None) -> str:
        """'allow' | 'log' | 'hold' for EXTERNAL mail from a user currently in `lane`."""
        smtp = self.raw.get("smtp", {})
        if lane in smtp.get("hold_external_lanes", []):
            return "hold"
        if lane in smtp.get("log_external_lanes", []):
            return "log"
        return "allow"

    def blocked_categories(self, lane: str | None) -> list[str]:
        return list(self.raw.get("dns", {}).get("blocked_categories_by_lane", {}).get(lane or "", []))

    @property
    def internal_domains(self) -> tuple[str, ...]:
        return tuple(d.lower() for d in self.raw.get("internal_domains", ["dtaa.com"]))

    def is_external(self, address: str) -> bool:
        host = address.rsplit("@", 1)[-1].strip().lower().rstrip(">")
        return host not in self.internal_domains

    def user_for_sender(self, address: str) -> str | None:
        """Sender address -> demo employee id (explicit mapping, else '<ID>@internal' form)."""
        addr = address.strip().lower().strip("<>")
        mapping = {k.lower(): v for k, v in (self.raw.get("sender_map") or {}).items()}
        if addr in mapping:
            return mapping[addr]
        local, _, host = addr.partition("@")
        if host in self.internal_domains and local:
            return local.upper()
        return None

    def user_for_client_ip(self, ip: str) -> str | None:
        return (self.raw.get("client_ip_map") or {}).get(ip)


def load_policy(path: Path | str | None = None) -> Policy:
    p = Path(path) if path else DEFAULT_PATH
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    secrets = raw.get("secret_files", {}) or {}
    hashes = {str(h).lower(): str(label) for label, h in (secrets.get("hashes") or {}).items()}
    return Policy(hashes=hashes, name_patterns=tuple(secrets.get("name_patterns") or ()), raw=raw)
