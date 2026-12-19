"""Private DNS layer. Real policy and real domain_categories.yaml; only the upstream resolver
(a local dnslib server) and the API client are fakes."""
from __future__ import annotations

import base64
import hashlib
import threading

import pytest
from dnslib import QTYPE, RCODE, RR, A, DNSRecord
from dnslib.server import BaseResolver, DNSLogger, DNSServer

from api.dns_filter import (DnsFilter, DomainCategories, EventReporter, SentinelResolver, TunnelDetector,
                            make_server, registered_domain, shannon_entropy)
from engine.protect import load_policy

LOCAL = "127.0.0.1"          # mapped to a demo employee in config/protection.yaml
UNMAPPED = "10.9.9.9"
UPSTREAM_IP = "203.0.113.7"  # documentation range: what the fake upstream always answers


class FakeClient:
    def __init__(self, lane="MONITOR", fail=False):
        self.current, self.fail = lane, fail
        self.lookups, self.posted = [], []

    def lane(self, user_id):
        self.lookups.append(user_id)
        return self.current

    def post_events(self, user_id, events, pc_role="own"):
        if self.fail:
            raise OSError("API down")
        self.posted.append((user_id, events, pc_role))
        return {}


class FixedUpstream(BaseResolver):
    def resolve(self, request, handler):
        reply = request.reply()
        if request.q.qtype == QTYPE.A:
            reply.add_answer(RR(request.q.qname, QTYPE.A, rdata=A(UPSTREAM_IP), ttl=60))
        return reply


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture(scope="module")
def upstream_port():
    """Fake upstream answering UDP and TCP on the same ephemeral port."""
    quiet = DNSLogger("error", prefix=False)
    udp = DNSServer(FixedUpstream(), address=LOCAL, port=0, logger=quiet)
    port = udp.server.server_address[1]
    servers = [udp, DNSServer(FixedUpstream(), address=LOCAL, port=port, tcp=True, logger=quiet)]
    for server in servers:
        server.start_thread()
    yield port
    for server in servers:
        server.stop()
        server.server.server_close()


@pytest.fixture
def stack(upstream_port):
    """A running resolver on an ephemeral port; returns (client, ask, reporter)."""
    running = []

    def build(lane="MONITOR", fail=False, tcp=False):
        client = FakeClient(lane, fail)
        reporter = EventReporter(client)
        dns_filter = DnsFilter(load_policy(), DomainCategories.load(), client, reporter)
        server = make_server(SentinelResolver(dns_filter, LOCAL, upstream_port), LOCAL, 0, tcp)
        server.start_thread()
        running.append(server)
        port = server.server.server_address[1]

        def ask(name, qtype="A"):
            return DNSRecord.parse(DNSRecord.question(name, qtype).send(LOCAL, port, tcp=tcp, timeout=5))

        return client, ask, reporter

    yield build
    for server in running:
        server.stop()
        server.server.server_close()


def ips(reply):
    return [str(rr.rdata) for rr in reply.rr]


def user():
    return load_policy().user_for_client_ip(LOCAL)


def sinkhole():
    return load_policy().raw["dns"]["sinkhole_ip"]


def event(domain):
    return (user(), [{"kind": "web_visit", "url": f"http://{domain}/", "via": "dns"}], "own")


# ------------------------------------------------------------------ lane-aware blocking (end to end)
@pytest.mark.parametrize("tcp", [False, True])
def test_monitor_user_is_forwarded_with_no_event(stack, tcp):
    client, ask, reporter = stack("MONITOR", tcp=tcp)
    assert ips(ask("pastebin.com")) == [UPSTREAM_IP]
    assert ips(ask("dropbox.com")) == [UPSTREAM_IP]
    reporter.flush()
    assert client.posted == []


def test_analyst_review_blocks_leak_platforms_only(stack):
    client, ask, reporter = stack("ANALYST_REVIEW")
    assert ips(ask("pastebin.com")) == [sinkhole()]
    assert ips(ask("dropbox.com")) == [UPSTREAM_IP]
    reporter.flush()
    assert client.posted == [event("pastebin.com")]


def test_auto_flag_blocks_leak_platforms_and_cloud_storage(stack):
    client, ask, reporter = stack("AUTO_FLAG")
    assert ips(ask("pastebin.com")) == [sinkhole()]
    assert ips(ask("dropbox.com")) == [sinkhole()]
    reporter.flush()
    assert client.posted == [event("pastebin.com"), event("dropbox.com")]


def test_unrelated_domain_is_forwarded_without_a_lane_lookup(stack):
    client, ask, reporter = stack("AUTO_FLAG")
    assert ips(ask("example.org")) == [UPSTREAM_IP]
    assert ips(ask("notpastebin.com")) == [UPSTREAM_IP]   # suffix match is on whole labels
    reporter.flush()
    assert client.posted == [] and client.lookups == []


def test_sinkholed_query_posts_exactly_one_event(stack):
    client, ask, reporter = stack("AUTO_FLAG")
    for qtype in ("A", "A", "AAAA", "HTTPS"):
        ask("pastebin.com", qtype)
    reporter.flush()
    assert client.posted == [event("pastebin.com")]


def test_subdomain_is_blocked_and_aaaa_is_empty_noerror(stack):
    client, ask, reporter = stack("ANALYST_REVIEW")
    a = ask("Raw.PasteBin.com.")
    assert ips(a) == [sinkhole()] and a.rr[0].ttl <= 30
    aaaa = ask("raw.pastebin.com", "AAAA")
    assert aaaa.rr == [] and aaaa.header.rcode == RCODE.NOERROR
    reporter.flush()
    assert client.posted == [event("raw.pastebin.com")]


def test_api_failure_does_not_break_answers(stack):
    client, ask, reporter = stack("AUTO_FLAG", fail=True)
    assert ips(ask("pastebin.com")) == [sinkhole()]
    reporter.flush()
    assert ips(ask("pastebin.com")) == [sinkhole()]


def test_slow_posting_does_not_delay_answers(stack):
    client, ask, reporter = stack("AUTO_FLAG")
    release = threading.Event()
    client.post_events = lambda *a, **k: release.wait(30)
    try:
        assert ips(ask("pastebin.com")) == [sinkhole()]   # ask() times out after 5 s
        assert ips(ask("dropbox.com")) == [sinkhole()]
    finally:
        release.set()


def test_unreachable_upstream_gives_servfail():
    client = FakeClient()
    dns_filter = DnsFilter(load_policy(), DomainCategories.load(), client, EventReporter(client))
    resolver = SentinelResolver(dns_filter, LOCAL, 9, timeout=0.2)
    handler = type("H", (), {"client_address": (LOCAL, 1), "protocol": "udp"})()
    assert resolver.resolve(DNSRecord.question("example.org"), handler).header.rcode == RCODE.SERVFAIL


def test_unmapped_client_is_never_blocked_or_logged():
    client = FakeClient("AUTO_FLAG")
    reporter = EventReporter(client)
    dns_filter = DnsFilter(load_policy(), DomainCategories.load(), client, reporter)
    assert not dns_filter.should_sinkhole(UNMAPPED, "pastebin.com")
    for name in random_names(20):
        assert not dns_filter.should_sinkhole(UNMAPPED, name)
    reporter.flush()
    assert client.posted == [] and client.lookups == []


# ------------------------------------------------------------------ categories
def test_path_style_entries_match_on_the_host():
    cats = DomainCategories.load()
    assert "job_search" in cats.categories_for("linkedin.com")
    assert "job_search" in cats.categories_for("WWW.LinkedIn.com.")
    assert cats.categories_for("yahoo.com") == set()           # only mail.yahoo.com is listed
    assert cats.categories_for("pastebin.com.evil.example") == set()
    assert DomainCategories({"x": [".example.net", "http://a.test/p"]}).domains == {
        "example.net": {"x"}, "a.test": {"x"}}


# ------------------------------------------------------------------ tunnelling
def random_names(n, domain="exfil-test.com"):
    return [base64.b32encode(hashlib.sha256(str(i).encode()).digest()).decode().lower()[:40] + "." + domain
            for i in range(n)]


def detector(clock):
    t = load_policy().raw["dns"]["tunnelling"]
    return TunnelDetector(t["min_queries"], t["min_label_length"], t["min_entropy_bits"],
                          window_seconds=60, clock=clock)


def test_entropy_and_registered_domain():
    assert shannon_entropy("") == 0.0
    assert shannon_entropy("aaaaaaaa") == 0.0
    assert shannon_entropy("abab") == pytest.approx(1.0)
    assert shannon_entropy("abcdefgh") == pytest.approx(3.0)
    assert registered_domain("a.b.Example.com.") == "example.com"


def test_long_random_labels_flag_once_per_window():
    clock = Clock()
    d = detector(clock)
    names = random_names(3 * d.min_queries)
    flags = [d.observe(LOCAL, n) for n in names]
    assert [f for f in flags if f] == ["exfil-test.com"]
    assert flags.index("exfil-test.com") == d.min_queries - 1
    clock.now = 61
    again = [d.observe(LOCAL, n) for n in names]
    assert [f for f in again if f] == ["exfil-test.com"]


def test_normal_names_repeats_and_slow_queries_do_not_flag():
    clock = Clock()
    d = detector(clock)
    for i in range(50):
        assert d.observe(LOCAL, f"www{i}.example.com") is None
        assert d.observe(LOCAL, "a" * 40 + f".host{i}.com") is None      # long but low entropy
    assert not any(d.observe(LOCAL, random_names(1)[0]) for _ in range(50))  # same name repeated
    for name in random_names(30, "slow.com"):
        clock.now += 30                                                      # never enough in one window
        assert d.observe(LOCAL, name) is None


def test_tunnelling_posts_one_event_and_does_not_block(stack):
    client, ask, reporter = stack("MONITOR")
    for name in random_names(20):
        assert ips(ask(name)) == [UPSTREAM_IP]
    reporter.flush()
    assert client.posted == [event("exfil-test.com")]
