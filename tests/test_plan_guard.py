import unittest

from scripts.plan_guard import check_plan


def plan(*actions):
    return {
        "complete": True,
        "errored": False,
        "resource_changes": [{"type": "cloudflare_dns_record", "change": {"actions": list(actions)}}],
    }


class PlanGuardTests(unittest.TestCase):
    def test_normal_actions(self):
        for action in ("read", "no-op", "create", "update"):
            check_plan(plan(action))

    def test_destructive_and_unknown_actions(self):
        for actions in (["delete"], ["delete", "create"], ["create", "delete"], ["forget"], ["other"]):
            with self.subTest(actions=actions), self.assertRaises(ValueError):
                check_plan(plan(*actions))

    def test_drift_and_incomplete_plans(self):
        for key, value in [("complete", False), ("errored", True), ("resource_drift", [{}]),
                           ("deferred_changes", [{}]), ("action_invocations", [{}])]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_plan({**plan("update"), key: value})

    def test_benign_zone_activation_drift(self):
        zone_drift = {
            "type": "cloudflare_zone",
            "change": {
                "actions": ["update"],
                "before": {"name": "example.com", "status": "pending", "activated_on": None, "paused": False},
                "after": {"name": "example.com", "status": "active", "activated_on": "2026-12-31T00:00:00Z", "paused": False},
            },
        }
        setting_meta_drift = {
            "type": "cloudflare_zone_setting",
            "change": {
                "actions": ["update"],
                "before": {"setting_id": "ssl", "value": "flexible", "modified_on": None},
                "after": {"setting_id": "ssl", "value": "flexible", "modified_on": "2026-12-31T00:00:00Z"},
            },
        }
        rum_snippet_drift = {
            "type": "cloudflare_web_analytics_site",
            "change": {
                "actions": ["update"],
                "before": {"auto_install": True, "snippet": "<script>a</script>"},
                "after": {"auto_install": True, "snippet": "<script>b</script>"},
            },
        }
        email_ready_drift = {
            "type": "cloudflare_email_routing_settings",
            "change": {
                "actions": ["update"],
                "before": {"status": None, "modified": "2026-12-31T00:00:00Z"},
                "after": {"status": "ready", "modified": "2026-12-31T00:00:03Z"},
            },
        }
        r2_status_drift = {
            "type": "cloudflare_r2_custom_domain",
            "change": {
                "actions": ["update"],
                "before": {"domain": "cdn.example.com", "status": {"ssl": "initializing", "ownership": "pending"}},
                "after": {"domain": "cdn.example.com", "status": {"ssl": "active", "ownership": "active"}},
            },
        }
        check_plan({**plan("create"), "resource_drift": [zone_drift, setting_meta_drift, rum_snippet_drift, email_ready_drift, r2_status_drift]})

        # Non-activation status transitions or value/config attribute drift must still fail.
        bad_status = {
            "type": "cloudflare_zone",
            "change": {
                "actions": ["update"],
                "before": {"name": "example.com", "status": "active"},
                "after": {"name": "example.com", "status": "moved"},
            },
        }
        bad_attr = {
            "type": "cloudflare_zone",
            "change": {
                "actions": ["update"],
                "before": {"name": "example.com", "paused": False},
                "after": {"name": "example.com", "paused": True},
            },
        }
        bad_setting_val = {
            "type": "cloudflare_zone_setting",
            "change": {
                "actions": ["update"],
                "before": {"setting_id": "ssl", "value": "flexible"},
                "after": {"setting_id": "ssl", "value": "off"},
            },
        }
        for drift in (bad_status, bad_attr, bad_setting_val):
            with self.subTest(drift=drift), self.assertRaises(ValueError):
                check_plan({**plan("no-op"), "resource_drift": [drift]})

    def test_import_only(self):
        data = plan("no-op")
        data["resource_changes"][0]["change"]["importing"] = {"id": "example"}
        check_plan(data)
        data["resource_changes"].extend(plan("update")["resource_changes"])
        with self.assertRaises(ValueError):
            check_plan(data)

    def test_zone_creation_is_separate(self):
        data = plan("create")
        data["resource_changes"][0]["type"] = "cloudflare_zone"
        data["resource_changes"].extend(plan("no-op")["resource_changes"])
        check_plan(data)
        for action in ("create", "update"):
            mixed = data["resource_changes"] + plan(action)["resource_changes"]
            with self.subTest(action=action), self.assertRaises(ValueError):
                check_plan({**data, "resource_changes": mixed})

    def test_nested_rules(self):
        data = plan("update")
        resource = data["resource_changes"][0]
        resource["type"] = "cloudflare_ruleset"
        rule = {"ref": "test", "enabled": True}
        resource["change"]["before"] = {"rules": [rule]}
        resource["change"]["after"] = {"rules": [rule, {"ref": "new", "enabled": True}]}
        check_plan(data)
        resource["change"]["before"] = {"rules": None}
        resource["change"]["after"] = {"rules": [rule]}
        check_plan(data)
        resource["change"]["before"] = {"rules": [rule]}
        for rules in ([], [rule, rule], [{"ref": "test", "enabled": False}], [{}], None):
            resource["change"]["after"] = {"rules": rules}
            with self.subTest(rules=rules), self.assertRaises(ValueError):
                check_plan(data)
