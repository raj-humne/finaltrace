"""Private DNS layer: forwards queries, sinkholes risky categories according to the querying
employee's current lane, and raises a basic DNS-tunnelling signal.

    python -m api.dns_filter [--host 127.0.0.1] [--port 5353] [--api http://127.0.0.1:8000]

Content-blind: only domain names and timestamps are used. A secret-file policy is NOT this
layer's job: DNS sees domains only, never files.

Honest limits:
- Only clients configured to use this resolver are covered, and only client IPs listed in
  config/protection.yaml `client_ip_map` are attributed to an employee. Other clients are
  forwarded untouched and nothing is logged for them.
- DNS-over-HTTPS / DNS-over-TLS bypasses it. So do hard-coded IP addresses, hosts files,
  and answers already cached by the client.
- If the API cannot report a lane, the client library answers MONITOR, so nothing is
  blocked (fail open).
- `registered_domain` is "last two labels". It is NOT public-suffix-list aware, so for names
  like `a.example.co.uk` it returns `co.uk`.
- The tunnelling signal is a length + entropy heuristic. Encodings with short or low-entropy
  labels evade it, and some CDN or anti-spam names could trigger it. Flagging only logs an
  event; it does not block.
"""
from __future__ import annotations

import argparse
import logging
import math
import queue
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Callable

import yaml
from dnslib import QTYPE, RCODE, RR, A, DNSRecord
from dnslib.server import BaseResolver, DNSLogger, DNSServer

from api.prevention_client import PreventionClient
from engine.protect import Policy, load_policy
from engine.protect.policy import LANES

log = logging.getLogger("sentinel.dns")

CATEGORIES_PATH = Path(__file__).resolve().parents[1] / "config" / "domain_categories.yaml"
SINKHOLE_TTL = 10              # short, so a lane change takes effect quickly
DEDUPE_SECONDS = 60.0
DEFAULT_WINDOW_SECONDS = 60.0  # used when dns.tunnelling.window_seconds is not configured
UPSTREAM_TIMEOUT = 3.0
LANE_TIMEOUT = 2.0             # a slow API must not stall a lookup for long


# ---------------------------------------------------------------- names
def normalise(name: str) -> str:
    return str(name).strip().rstrip(".").lower()


def registered_domain(name: str) -> str:
    """Last two labels. Not public-suffix-list aware (see the module docstring)."""
    return ".".join(normalise(name).split(".")[-2:])


def shannon_entropy(label: str) -> float:
    """Shannon entropy of the characters in `label`, in bits per character."""
    if not label:
        return 0.0
    n = len(label)
    return -sum(c / n * math.log2(c / n) for c in Counter(label).values())


class DomainCategories:
    """domain -> categories. A listed domain also matches all of its subdomains."""

    def __init__(self, categories: dict[str, list[str]]):
        self.domains: dict[str, set[str]] = {}
        for category, entries in (categories or {}).items():
            for entry in entries or []:
                host = str(entry).split("://")[-1].split("/")[0]   # "linkedin.com/jobs" -> host only
                host = normalise(host).lstrip(".")
                if host:
                    self.domains.setdefault(host, set()).add(category)

    @classmethod
    def load(cls, path: Path | str = CATEGORIES_PATH) -> "DomainCategories":
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls(raw.get("categories") or {})

    def categories_for(self, name: str) -> set[str]:
        labels = normalise(name).split(".")
        found: set[str] = set()
        for i in range(len(labels)):
            found |= self.domains.get(".".join(labels[i:]), set())
        return found


# ---------------------------------------------------------------- tunnelling
class TunnelDetector:
    """Counts *distinct* names with a long, high-entropy first label per (client, registered
    domain) in a sliding window. Distinct, so that retries and A+AAAA pairs count once."""

    def __init__(self, min_queries: int, min_label_length: int, min_entropy_bits: float,
                 window_seconds: float = DEFAULT_WINDOW_SECONDS,
                 clock: Callable[[], float] = time.monotonic):
        self.min_queries = min_queries
        self.min_label_length = min_label_length
        self.min_entropy_bits = min_entropy_bits
        self.window = window_seconds
        self.clock = clock
        self._seen: dict[tuple[str, str], dict[str, float]] = {}
        self._flagged: dict[tuple[str, str], float] = {}
        self._next_sweep = 0.0
        self._lock = threading.Lock()

    def suspicious(self, name: str) -> bool:
        labels = normalise(name).split(".")
        return (len(labels) > 2 and len(labels[0]) >= self.min_label_length
                and shannon_entropy(labels[0]) >= self.min_entropy_bits)

    def observe(self, client: str, name: str) -> str | None:
        """Returns the registered domain when this query newly crosses the threshold."""
        if not self.suspicious(name):
            return None
        name = normalise(name)
        domain = registered_domain(name)
        key = (client, domain)
        with self._lock:
            now = self.clock()
            self._sweep(now)
            seen = self._seen.setdefault(key, {})
            seen[name] = now
            for old in [n for n, t in seen.items() if now - t >= self.window]:
                del seen[old]
            # only the newest min_queries names matter; this bounds memory during a flood
            while len(seen) > self.min_queries:
                del seen[min(seen, key=seen.get)]
            if len(seen) < self.min_queries:
                return None
            last = self._flagged.get(key)
            if last is not None and now - last < self.window:
                return None
            self._flagged[key] = now
            return domain

    def _sweep(self, now: float) -> None:
        if now < self._next_sweep:
            return
        self._next_sweep = now + self.window
        self._seen = {k: v for k, v in self._seen.items() if any(now - t < self.window for t in v.values())}
        self._flagged = {k: t for k, t in self._flagged.items() if now - t < self.window}


# ---------------------------------------------------------------- events
class EventReporter:
    """Posts web_visit events from a background thread so DNS answers never wait on the API."""

    def __init__(self, client, clock: Callable[[], float] = time.monotonic,
                 dedupe_seconds: float = DEDUPE_SECONDS, maxsize: int = 1000):
        self.client = client
        self.clock = clock
        self.dedupe_seconds = dedupe_seconds
        self._recent: dict[tuple[str, str], float] = {}
        self._lock = threading.Lock()
        self._queue: queue.Queue = queue.Queue(maxsize)
        threading.Thread(target=self._run, name="dns-events", daemon=True).start()

    def report(self, user: str, domain: str) -> None:
        key = (user, domain)
        with self._lock:
            now = self.clock()
            if key in self._recent and now - self._recent[key] < self.dedupe_seconds:
                return
            self._recent = {k: t for k, t in self._recent.items() if now - t < self.dedupe_seconds}
            self._recent[key] = now
        try:
            self._queue.put_nowait(key)
        except queue.Full:
            self._forget(key)
            log.warning("event queue full; dropped event for %s (%s)", user, domain)

    def flush(self) -> None:
        """Wait until everything queued has been attempted (used by tests and shutdown)."""
        self._queue.join()

    def _forget(self, key: tuple[str, str]) -> None:
        with self._lock:
            self._recent.pop(key, None)

    def _run(self) -> None:
        while True:
            user, domain = key = self._queue.get()
            try:
                self.client.post_events(user, [{"kind": "web_visit", "url": f"http://{domain}/", "via": "dns"}],
                                        pc_role="own")
            except Exception as exc:  # the API being down must never affect DNS
                self._forget(key)     # let the next query try again
                log.warning("could not post DNS event for %s (%s): %s", user, domain, exc)
            finally:
                self._queue.task_done()


# ---------------------------------------------------------------- decisions
class DnsFilter:
    def __init__(self, policy: Policy, categories: DomainCategories, client, reporter: EventReporter,
                 detector: TunnelDetector | None = None):
        dns = policy.raw.get("dns", {})
        if detector is None:
            t = dns["tunnelling"]
            detector = TunnelDetector(t["min_queries"], t["min_label_length"], t["min_entropy_bits"],
                                      t.get("window_seconds", DEFAULT_WINDOW_SECONDS))
        self.policy, self.categories, self.client = policy, categories, client
        self.reporter, self.detector = reporter, detector
        self.sinkhole_ip = str(dns["sinkhole_ip"])
        # categories that any lane blocks; other names never need a lane lookup
        self.blockable = {c for lane in LANES for c in policy.blocked_categories(lane)}

    def should_sinkhole(self, client_ip: str, name: str) -> bool:
        """Decide for one query, and record whatever events it calls for."""
        user = self.policy.user_for_client_ip(client_ip)
        if not user:
            return False
        name = normalise(name)
        tunnel = self.detector.observe(client_ip, name)
        if tunnel:
            log.warning("possible DNS tunnelling by %s to %s", user, tunnel)
            self.reporter.report(user, tunnel)
        hit = self.categories.categories_for(name) & self.blockable
        if not hit:
            return False
        try:
            lane = self.client.lane(user)
        except Exception as exc:
            log.warning("lane lookup failed for %s: %s", user, exc)
            return False
        if not hit & set(self.policy.blocked_categories(lane)):
            return False
        self.reporter.report(user, name)
        return True

    def sinkhole_reply(self, request: DNSRecord) -> DNSRecord:
        """A -> sinkhole IP; every other type (AAAA, HTTPS, ...) -> empty NOERROR."""
        reply = request.reply()
        if request.q.qtype == QTYPE.A:
            reply.add_answer(RR(request.q.qname, QTYPE.A, rdata=A(self.sinkhole_ip), ttl=SINKHOLE_TTL))
        return reply


# ---------------------------------------------------------------- server
class UpstreamReply:
    """The upstream's answer, relayed byte for byte."""

    def __init__(self, raw: bytes):
        self.raw = raw

    def pack(self) -> bytes:
        return self.raw

    def truncate(self) -> DNSRecord:
        return DNSRecord.parse(self.raw).truncate()


class SentinelResolver(BaseResolver):
    def __init__(self, dns_filter: DnsFilter, upstream: str, upstream_port: int = 53,
                 timeout: float = UPSTREAM_TIMEOUT):
        self.filter = dns_filter
        self.upstream, self.upstream_port, self.timeout = upstream, int(upstream_port), timeout

    def resolve(self, request, handler):
        if request.questions:
            try:
                if self.filter.should_sinkhole(handler.client_address[0], str(request.q.qname)):
                    return self.filter.sinkhole_reply(request)
            except Exception:
                log.exception("filtering failed; forwarding the query")
        try:
            return UpstreamReply(request.send(self.upstream, self.upstream_port,
                                              tcp=handler.protocol == "tcp", timeout=self.timeout))
        except OSError as exc:
            log.warning("upstream %s:%s failed: %s", self.upstream, self.upstream_port, exc)
            reply = request.reply()
            reply.header.rcode = RCODE.SERVFAIL
            return reply


def make_server(resolver: SentinelResolver, host: str, port: int, tcp: bool = False) -> DNSServer:
    return DNSServer(resolver, address=host, port=port, tcp=tcp, logger=DNSLogger("error", prefix=False))


def main(argv: list[str] | None = None) -> None:
    policy = load_policy()
    cfg = policy.raw.get("dns", {})
    ap = argparse.ArgumentParser(description="SentinelTrace private DNS filter")
    ap.add_argument("--host", default=cfg.get("host", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=cfg.get("port", 5353))
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    lanes = PreventionClient.from_env(args.api)
    lanes.timeout = LANE_TIMEOUT
    poster = PreventionClient.from_env(args.api)   # separate session: posting may be slow
    if not (lanes.username and lanes.password):
        log.warning("SENTINEL_AGENT_USER / SENTINEL_AGENT_PASSWORD not set: every lane reads as "
                    "MONITOR (nothing is blocked) and events cannot be posted")

    dns_filter = DnsFilter(policy, DomainCategories.load(), lanes, EventReporter(poster))
    resolver = SentinelResolver(dns_filter, cfg.get("upstream", "1.1.1.1"), cfg.get("upstream_port", 53))
    servers = [make_server(resolver, args.host, args.port, tcp) for tcp in (False, True)]
    for s in servers:
        s.start_thread()
    log.info("DNS filter on %s:%s (UDP+TCP), upstream %s:%s, API %s",
             args.host, args.port, resolver.upstream, resolver.upstream_port, args.api)
    try:
        while all(s.isAlive() for s in servers):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for s in servers:
            s.stop()


if __name__ == "__main__":
    main()
