import json
import tempfile
import unittest
from pathlib import Path

from scripts.validate_inputs import validate_all


class ValidateInputsTests(unittest.TestCase):
    def _copy_base(self, tmp_path: Path) -> Path:
        root = Path(__file__).resolve().parents[1]
        cfg = tmp_path / "config"
        cfg.mkdir()
        for name in ("servers.json", "templates.json"):
            (cfg / name).write_text((root / "config" / name).read_text())
        return cfg

    def test_workspace_inputs_valid(self):
        root = Path(__file__).resolve().parents[1]
        domains = validate_all(root)
        self.assertIn("metaupay.com", domains)

    def test_templates_presets_dns_types_and_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = self._copy_base(tmp_path)
            (cfg / "domains.json").write_text(
                json.dumps(
                    {
                        "a.com": {},
                        "b.com": {"template": "firebase-web"},
                        "c.com": {
                            "template": "firebase-www",
                            "overrides": {
                                "email_routing": False,
                                "web_analytics": False,
                                "dmarc_management": False,
                                "r2_domains": {"cdn": {"enabled": False}, "assets": {"bucket": "web-assets", "min_tls": "1.2"}},
                            },
                        },
                        "d.com": {
                            "presets": ["firebase"],
                            "overrides": {
                                "rule_expressions": {"android_bd_http_version": '(ip.src.country ne "US")'},
                                "records": {
                                    "ipv6": {"type": "AAAA", "content": "2001:db8::1", "proxied": False, "ttl": 300},
                                    "ext": {"type": "CNAME", "target": "app.example.net", "proxied": False},
                                    "mx1": {"type": "MX", "name": "@", "content": "mail.example.net", "priority": 10},
                                },
                            },
                        },
                    }
                )
            )
            domains = validate_all(tmp_path)
            self.assertEqual(len(domains), 4)

    def test_rejects_invalid_inputs_and_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = self._copy_base(tmp_path)

            invalid_cases = [
                '{"a.com": {"template": "default"}, "a.com": {"template": "default"}}',
                json.dumps({"a.com": {"template": None}}),
                json.dumps({"a.com": {"template": "missing"}}),
                json.dumps({"a.com": {"presets": ["missing"]}}),
                json.dumps({"a.com": {"template": "default", "bogus": 1}}),
                json.dumps({"a.com": {"overrides": {"email_routing": "yes"}}}),
                json.dumps({"a.com": {"overrides": {"rule_expressions": {"unknown_ref": "(true)"}}}}),
                json.dumps({"a.com": {"overrides": {"records": {"mx1": {"type": "MX", "name": "@", "content": "mail.example.net"}}}}}),
                json.dumps({"a.com": {"overrides": {"records": {"bad_ttl": {"type": "A", "content": "1.2.3.4", "ttl": 30}}}}}),
                json.dumps({"a.com": {"overrides": {"r2_domains": {"cdn": {"bucket": "INVALID_BUCKET"}}}}}),
                json.dumps({"a.com": {"overrides": {"r2_domains": {"cdn": {"min_tls": "1.4"}}}}}),
                json.dumps(
                    {
                        "a.com": {
                            "overrides": {
                                "custom_rules": [
                                    {"ref": f"r{i}", "description": f"Rule {i}", "enabled": True, "action": "block", "expression": "(true)"}
                                    for i in range(6)
                                ]
                            }
                        }
                    }
                ),
            ]
            for payload in invalid_cases:
                (cfg / "domains.json").write_text(payload)
                with self.subTest(payload=payload[:80]), self.assertRaises(ValueError):
                    validate_all(tmp_path)
