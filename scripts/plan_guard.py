ZONE_COMPUTED_DRIFT_FIELDS = {
    "status",
    "activated_on",
    "activation_failure_reason",
    "modified_on",
    "observed_name_servers",
    "original_name_servers",
    "original_registrar",
    "original_dnshost",
    "verification_key",
    "meta",
    "permissions",
}
SETTING_COMPUTED_DRIFT_FIELDS = {"modified_on", "editable", "time_remaining"}
WEB_ANALYTICS_COMPUTED_DRIFT_FIELDS = {"snippet", "rules", "ruleset", "created"}
EMAIL_ROUTING_COMPUTED_DRIFT_FIELDS = {"modified", "status"}
R2_CUSTOM_DOMAIN_COMPUTED_DRIFT_FIELDS = {"status", "zone_name", "jurisdiction"}


def is_benign_drift(item):
    if not isinstance(item, dict):
        return False
    rtype = item.get("type")
    change = item.get("change")
    if not isinstance(change, dict) or change.get("actions") != ["update"]:
        return False
    before = change.get("before")
    after = change.get("after")
    if not isinstance(before, dict) or not isinstance(after, dict):
        return False
    changed_keys = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    if not changed_keys:
        return False
    if rtype == "cloudflare_zone":
        if not changed_keys.issubset(ZONE_COMPUTED_DRIFT_FIELDS):
            return False
        if "status" in changed_keys:
            return before.get("status") == "pending" and after.get("status") == "active"
        return True
    if rtype == "cloudflare_zone_setting":
        return changed_keys.issubset(SETTING_COMPUTED_DRIFT_FIELDS)
    if rtype == "cloudflare_web_analytics_site":
        return changed_keys.issubset(WEB_ANALYTICS_COMPUTED_DRIFT_FIELDS)
    if rtype in ("cloudflare_email_routing_settings", "cloudflare_email_routing_dns"):
        if not changed_keys.issubset(EMAIL_ROUTING_COMPUTED_DRIFT_FIELDS):
            return False
        if "status" in changed_keys:
            return after.get("status") == "ready"
        return True
    if rtype == "cloudflare_r2_custom_domain":
        return changed_keys.issubset(R2_CUSTOM_DOMAIN_COMPUTED_DRIFT_FIELDS)
    return False


def rule_states(rules):
    if not isinstance(rules, list):
        raise ValueError("Cannot compare rules.")
    states = {}
    for rule in rules:
        ref = rule.get("ref")
        if not ref or ref in states or not isinstance(rule.get("enabled"), bool):
            raise ValueError("Missing or ambiguous rule reference or enabled state.")
        states[ref] = rule["enabled"]
    return states


def check_plan(plan):
    if plan.get("complete") is not True or plan.get("errored") is not False:
        raise ValueError("Incomplete or failed plan.")
    drift = plan.get("resource_drift") or []
    if (
        not isinstance(drift, list)
        or any(not is_benign_drift(item) for item in drift)
        or plan.get("deferred_changes")
        or plan.get("action_invocations")
    ):
        raise ValueError("Unexpected drift, deferred changes or action invocations.")
    resources = plan["resource_changes"]
    if not isinstance(resources, list):
        raise ValueError("Missing resource change list.")
    creating_zone = any(
        r["type"] == "cloudflare_zone" and r["change"]["actions"] == ["create"]
        for r in resources
    )
    importing = any(r["change"].get("importing") is not None for r in resources)
    for resource in resources:
        change = resource["change"]
        actions = change["actions"]
        if actions not in (["no-op"], ["read"], ["create"], ["update"]):
            raise ValueError("Destructive or unsupported resource action.")
        if importing and actions not in (["no-op"], ["read"]):
            raise ValueError("Import plans must not modify infrastructure.")
        if creating_zone and actions not in (["no-op"], ["read"]):
            if resource["type"] != "cloudflare_zone" or actions != ["create"]:
                raise ValueError("Review zone creation separately from configuration changes.")
        if resource["type"] == "cloudflare_ruleset" and actions == ["update"]:
            before_rules = change["before"].get("rules")
            before = {} if before_rules is None else rule_states(before_rules)
            after = rule_states(change["after"].get("rules"))
            if any(ref not in after or (enabled and not after[ref]) for ref, enabled in before.items()):
                raise ValueError("Removing or disabling an existing rule requires review.")
