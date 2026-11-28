from __future__ import annotations

import re
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import xberg_allowlist as allowlist  # noqa: E402

REPO = SCRIPTS.parent


def destinations(*entries: dict) -> tuple[allowlist.Destination, ...]:
    return allowlist.parse_destinations({"destination": list(entries)})


class XbergAllowlistTests(unittest.TestCase):
    def test_committed_files_match_the_source(self) -> None:
        self.assertEqual(allowlist.drift_failures(REPO), [])

    def test_every_layer_gets_the_same_semantics(self) -> None:
        rendered = allowlist.render(
            destinations(
                {"host": "docs.example.org"},
                {"host": "example.net", "subdomains": True, "dns_aliases": ["cdn.example-cdn.com"]},
            )
        )
        ssrf = tomllib.loads(rendered[allowlist.SSRF_CONFIG])
        self.assertIs(ssrf["url"]["allow_local_file_inputs"], False)
        self.assertIs(ssrf["url"]["allow_file_uris"], False)
        self.assertEqual(
            ssrf["url"]["crawl"]["ssrf"]["allowlist"],
            [
                {"type": "exact", "value": "docs.example.org"},
                {"type": "suffix", "value": ".example.net"},
            ],
        )
        proxy = [
            line
            for line in rendered[allowlist.PROXY_ALLOWLIST].splitlines()
            if line and not line.startswith("#")
        ]
        self.assertEqual(proxy, ["docs.example.org", ".example.net"])

        zones = re.findall(r'zone "([^"]+)" \{\s*type forward;', rendered[allowlist.DNS_ZONES])
        delegated = re.findall(r"^(\S+)\.\s+IN NS", rendered[allowlist.DNS_ROOT_ZONE], re.MULTILINE)
        # A forward zone without its root delegation still answers NXDOMAIN.
        self.assertEqual(zones, ["docs.example.org", "example.net", "cdn.example-cdn.com"])
        self.assertEqual(delegated, zones)

    def test_dns_zones_skip_names_a_broader_zone_covers(self) -> None:
        rendered = allowlist.render(
            destinations(
                {"host": "example.net", "subdomains": True},
                {"host": "api.example.org"},
                {"host": "example.org"},
            )
        )
        zones = re.findall(r'zone "([^"]+)" \{\s*type forward;', rendered[allowlist.DNS_ZONES])
        self.assertEqual(zones, ["example.net", "example.org"])

    def test_rejects_names_that_could_inject_configuration(self) -> None:
        for host in (
            'evil.example"; };\nzone "." {',
            "example.com\nevil.test",
            "https://example.com",
            "example.com:443",
            "example.com/path",
            "*.example.com",
            ".example.com",
            "Example.com",
            "localhost",
            "192.168.0.1",
            "example.com.",
            "-bad.example.com",
            "",
        ):
            with self.subTest(host=host), self.assertRaises(allowlist.DestinationError):
                destinations({"host": host})
        with self.assertRaises(allowlist.DestinationError):
            destinations({"host": "example.com", "dns_aliases": ['x.test"; };']})

    def test_rejects_typos_duplicates_and_overlaps(self) -> None:
        cases = (
            ({"destination": [{"host": "example.com", "subdomain": True}]}, "unknown keys"),
            ({"destination": [{"host": "example.com", "subdomains": "yes"}]}, "true or false"),
            ({"destination": [{"host": "example.com"}, {"host": "example.com"}]}, "listed twice"),
            (
                {"destination": [{"host": "example.com", "subdomains": True}, {"host": "api.example.com"}]},
                "already covered",
            ),
            ({"destination": []}, "at least one"),
            ({"destinations": [{"host": "example.com"}]}, "unknown top-level"),
        )
        for data, message in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(allowlist.DestinationError, message):
                    allowlist.parse_destinations(data)

    def test_host_allowed_matches_squid_and_xberg(self) -> None:
        items = destinations({"host": "docs.example.org"}, {"host": "example.net", "subdomains": True})
        self.assertTrue(allowlist.host_allowed(items, "docs.example.org"))
        self.assertFalse(allowlist.host_allowed(items, "sub.docs.example.org"))
        self.assertTrue(allowlist.host_allowed(items, "example.net"))
        self.assertTrue(allowlist.host_allowed(items, "a.b.example.net"))
        self.assertFalse(allowlist.host_allowed(items, "badexample.net"))

    def test_drift_and_render_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "security").mkdir()
            (root / allowlist.SOURCE).write_text(
                '[[destination]]\nhost = "example.org"\n', encoding="utf-8"
            )
            self.assertIn("differ from", allowlist.drift_failures(root)[0])
            self.assertEqual(len(allowlist.write_rendered(root)), len(allowlist.GENERATED_FILES))
            self.assertEqual(allowlist.drift_failures(root), [])
            self.assertEqual(allowlist.write_rendered(root), [])

            (root / allowlist.SOURCE).write_text(
                '[[destination]]\nhost = "example.org"\nsubdomains = true\n', encoding="utf-8"
            )
            self.assertTrue(allowlist.drift_failures(root))

            (root / allowlist.SOURCE).write_text("not toml [", encoding="utf-8")
            self.assertIn("not valid TOML", allowlist.drift_failures(root)[0])


def policy(**data) -> allowlist.Policy:
    return allowlist.parse_policy(data)


NSFW = {
    "name": "nsfw", "category": "adult content", "format": "rpz", "licence": "GPL-3.0",
    "url": "https://lists.example.test/nsfw.txt", "min_entries": 2,
}
GAMES = {
    "name": "games", "category": "computer gaming", "format": "domains", "licence": "CC BY-SA 4.0",
    "url": "https://lists.example.test/games", "min_entries": 2,
}


class XbergDenylistTests(unittest.TestCase):
    def test_denylist_is_the_default_mode(self) -> None:
        self.assertEqual(policy().mode, "denylist")
        self.assertEqual(allowlist.load_policy(REPO).mode, "denylist")
        names = {item.name for item in allowlist.load_policy(REPO).deny_lists}
        self.assertEqual(names, {"hagezi-nsfw", "ut1-games"})

    def test_denylist_mode_renders_response_policy_zones_and_squid_rules(self) -> None:
        rendered = allowlist.render(policy(deny=[{"host": "casino.example.org"}], deny_list=[NSFW]))
        self.assertIn('zone "xberg-deny-manual";', rendered[allowlist.DNS_OPTIONS])
        self.assertIn('zone "xberg-deny-lists";', rendered[allowlist.DNS_OPTIONS])
        self.assertIn('include "/etc/bind/denylists/lists.conf";', rendered[allowlist.DNS_ZONES])
        self.assertNotIn('zone "."', rendered[allowlist.DNS_ZONES])
        self.assertIn("casino.example.org CNAME .\n*.casino.example.org CNAME .\n", rendered[allowlist.DNS_DENY_MANUAL])
        self.assertIn(".casino.example.org\n", rendered[allowlist.PROXY_DENYLIST])
        self.assertIn("http_access deny xberg_denied", rendered[allowlist.PROXY_POLICY])
        self.assertIn("http_access deny xberg_ip_literal", rendered[allowlist.PROXY_POLICY])
        ssrf = tomllib.loads(rendered[allowlist.SSRF_CONFIG])
        self.assertEqual(ssrf["url"]["crawl"]["ssrf"]["scheme_allowlist"], ["https"])
        self.assertIs(ssrf["url"]["allow_file_uris"], False)

    def test_allowlist_mode_keeps_the_deny_by_default_resolver(self) -> None:
        rendered = allowlist.render(policy(mode="allowlist", destination=[{"host": "docs.example.org"}]))
        self.assertIn('zone "." {', rendered[allowlist.DNS_ZONES])
        self.assertNotIn("response-policy", rendered[allowlist.DNS_OPTIONS])
        self.assertIn("http_access deny !xberg_allowed", rendered[allowlist.PROXY_POLICY])
        with self.assertRaisesRegex(allowlist.DestinationError, "at least one"):
            policy(mode="allowlist")

    def test_host_allowed_follows_the_mode(self) -> None:
        deny = policy(deny=[{"host": "example.org"}])
        self.assertFalse(allowlist.host_allowed(deny, "example.org"))
        self.assertFalse(allowlist.host_allowed(deny, "a.b.example.org"))
        self.assertTrue(allowlist.host_allowed(deny, "badexample.org"))
        allow = policy(mode="allowlist", destination=[{"host": "docs.example.org"}])
        self.assertTrue(allowlist.host_allowed(allow, "docs.example.org"))
        self.assertFalse(allowlist.host_allowed(allow, "example.org"))

    def test_rejects_bad_modes_entries_and_lists(self) -> None:
        cases = (
            ({"mode": "open"}, "mode must be one of"),
            ({"deny": [{"host": 'x.test"; };'}]}, "not a lowercase DNS name"),
            ({"deny": [{"host": "example.org"}, {"host": "example.org"}]}, "listed twice"),
            ({"deny": [{"host": "example.org"}, {"host": "a.example.org"}]}, "already covered"),
            ({"deny": [{"host": "example.org", "subdomains": False}]}, "unknown keys"),
            ({"deny_list": [{**NSFW, "url": "http://lists.example.test/x"}]}, "https:// URL"),
            ({"deny_list": [{**NSFW, "format": "hosts"}]}, "format must be one of"),
            ({"deny_list": [{**NSFW, "min_entries": 0}]}, "positive integer"),
            ({"deny_list": [{"name": "x"}]}, "is missing"),
            ({"deny_list": [NSFW, NSFW]}, "listed twice"),
        )
        for data, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(allowlist.DestinationError, message):
                allowlist.parse_policy(data)

    def test_parse_list_validates_every_name(self) -> None:
        rpz = (
            "$TTL 300\n@ IN SOA localhost. x. 1 1 1 1 1\n; comment\n"
            "adult.example CNAME .\n*.adult.example CNAME .\nMIXED.Example CNAME .\n"
            'evil.test"; }; CNAME .\nip.example A 1.2.3.4\n'
        )
        names, rejected = allowlist.parse_list(rpz, "rpz")
        self.assertEqual(names, ["adult.example", "mixed.example"])
        self.assertEqual(rejected, 1)
        names, rejected = allowlist.parse_list("game.example\n# c\n10.0.0.1\nbad_name.example\nGAME.example\n", "domains")
        self.assertEqual(names, ["game.example"])
        self.assertEqual(rejected, 2)

    def test_build_list_zone_merges_and_refuses_short_lists(self) -> None:
        data = {
            NSFW["url"]: b"a.example CNAME .\nb.example CNAME .\nwww.a.example CNAME .\n",
            GAMES["url"]: b"game.example\nplay.example\n",
        }
        zone, manifest = allowlist.build_list_zone(policy(deny_list=[NSFW, GAMES]), fetch=data.__getitem__)
        self.assertEqual(manifest["entries"], 4)  # www.a.example is covered by a.example
        self.assertIn("*.game.example CNAME .", zone)
        self.assertNotIn("www.a.example", zone.split("@  IN NS")[1])
        self.assertEqual([item["name"] for item in manifest["lists"]], ["nsfw", "games"])
        short = {**data, GAMES["url"]: b"game.example\n"}
        with self.assertRaisesRegex(allowlist.DestinationError, "fewer than min_entries"):
            allowlist.build_list_zone(policy(deny_list=[NSFW, GAMES]), fetch=short.__getitem__)

    def test_write_list_zone_writes_the_declaration_last(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "security").mkdir()
            self.assertIsNone(allowlist.list_zone_status(root))
            allowlist.write_list_zone(root, "zone\n", {"entries": 1, "lists": []})
            self.assertEqual((root / allowlist.DENYLIST_ZONE_CONF).read_text(), allowlist.LIST_ZONE_CONF)
            self.assertEqual(allowlist.list_zone_status(root), {"entries": 1, "lists": []})
            (root / allowlist.DENYLIST_ZONE_CONF).unlink()
            self.assertIsNone(allowlist.list_zone_status(root))


if __name__ == "__main__":
    unittest.main()
