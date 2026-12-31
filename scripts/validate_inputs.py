#!/usr/bin/env python3
from __future__ import annotations

import ipaddress
import json
import re
import sys
from pathlib import Path

DOMAIN_RE = re.compile(r"^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
LABEL_RE = re.compile(r"^(\*\.)?[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?)*$")
ALLOWED_TOP_KEYS = {"defaults", "presets", "templates"}
ALLOWED_DOMAIN_KEYS = {"template", "presets", "zone_only", "overrides"}
ALLOWED_OVERRIDE_KEYS = {
    "records",
    "r2_domains",
    "settings",
    "rate_limit",
    "rule_expressions",
    "custom_rules",
    "rate_limit_rules",
    "bot_fight_mode",
    "web_analytics",
    "email_routing",
    "dmarc_management",
    "email",
}
BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
ALLOWED_MIN_TLS = {"1.0", "1.1", "1.2", "1.3"}
ALLOWED_SETTINGS = {
    "ssl",
    "always_use_https",
    "automatic_https_rewrites",
    "cache_level",
    "browser_cache_ttl",
    "edge_cache_ttl",
    "always_online",
    "brotli",
    "http3",
    "early_hints",
    "rocket_loader",
    "0rtt",
    "fonts",
    "speed_brain",
}
ALLOWED_CUSTOM_ACTIONS = {"block", "challenge", "js_challenge", "log", "managed_challenge", "skip"}
ALLOWED_RATELIMIT_ACTIONS = {"block", "challenge", "js_challenge", "log", "managed_challenge"}


def load_json_strict(path: Path):
    def no_dups(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError(f"Duplicate JSON key '{k}' in {path.name}")
            obj[k] = v
        return obj

    return json.loads(path.read_text(), object_pairs_hook=no_dups)


def validate_rules(rules, allowed_actions: set[str], label: str, max_count: int | None = None) -> set[str]:
    if not isinstance(rules, list):
        raise ValueError(f"{label} must be a list.")
    if max_count is not None and len(rules) > max_count:
        raise ValueError(f"{label} has {len(rules)} rules (exceeds limit of {max_count}).")
    refs = set()
    for idx, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise ValueError(f"{label}[{idx}] must be an object.")
        ref = rule.get("ref")
        desc = rule.get("description")
        action = rule.get("action")
        expr = rule.get("expression")
        enabled = rule.get("enabled")
        if not isinstance(ref, str) or not ref.strip() or ref in refs:
            raise ValueError(f"{label}[{idx}] must have a unique nonempty ref.")
        if not isinstance(desc, str) or not desc.strip():
            raise ValueError(f"{label}[{idx}] ('{ref}') must have a readable description.")
        if action not in allowed_actions:
            raise ValueError(f"{label}[{idx}] ('{ref}') has invalid action '{action}'.")
        if not isinstance(expr, str) or not expr.strip():
            raise ValueError(f"{label}[{idx}] ('{ref}') must have a nonempty expression.")
        if not isinstance(enabled, bool):
            raise ValueError(f"{label}[{idx}] ('{ref}') enabled must be boolean.")
        refs.add(ref)
    return refs


def validate_rate_limit(rl: dict, label: str):
    if not isinstance(rl, dict):
        raise ValueError(f"{label} must be an object.")
    for field in ("requests_per_period", "period", "mitigation_timeout"):
        val = rl.get(field)
        if not isinstance(val, int) or isinstance(val, bool) or val <= 0:
            raise ValueError(f"{label}.{field} must be a positive integer.")


def validate_all(root: Path):
    config_dir = root / "config"
    servers = load_json_strict(config_dir / "servers.json")
    templates_doc = load_json_strict(config_dir / "templates.json")
    domains = load_json_strict(config_dir / "domains.json")

    if not isinstance(servers, dict) or not servers:
        raise ValueError("servers.json must be a nonempty object.")
    for name, ip in servers.items():
        if not isinstance(ip, str):
            raise ValueError(f"Server '{name}' address must be a string.")
        ipaddress.ip_address(ip)

    if not isinstance(templates_doc, dict) or not set(templates_doc).issubset(ALLOWED_TOP_KEYS):
        raise ValueError("templates.json may only contain 'defaults', 'presets' and 'templates'.")
    if "defaults" not in templates_doc or "templates" not in templates_doc:
        raise ValueError("templates.json must contain 'defaults' and 'templates'.")
    defaults = templates_doc["defaults"]
    presets = templates_doc.get("presets", {})
    templates = templates_doc["templates"]
    if not isinstance(defaults, dict) or not isinstance(presets, dict) or not isinstance(templates, dict) or not templates:
        raise ValueError("templates.json defaults, presets and templates must be objects.")

    for key in defaults.get("settings", {}):
        if key not in ALLOWED_SETTINGS:
            raise ValueError(f"Unsupported default setting '{key}'.")
    default_custom_refs = validate_rules(defaults.get("custom_rules", []), ALLOWED_CUSTOM_ACTIONS, "defaults.custom_rules", max_count=5)
    default_rl_refs = validate_rules(defaults.get("rate_limit_rules", []), ALLOWED_RATELIMIT_ACTIONS, "defaults.rate_limit_rules", max_count=1)
    validate_rate_limit(defaults.get("rate_limit", {}), "defaults.rate_limit")

    for pname, preset in presets.items():
        if not isinstance(preset, dict):
            raise ValueError(f"Preset '{pname}' must be an object.")
        for key in preset.get("settings", {}):
            if key not in ALLOWED_SETTINGS:
                raise ValueError(f"Preset '{pname}' has unsupported setting '{key}'.")

    for tname, tpl in templates.items():
        if not isinstance(tpl, dict):
            raise ValueError(f"Template '{tname}' must be an object.")
        for p in tpl.get("presets", []):
            if p not in presets:
                raise ValueError(f"Template '{tname}' references unknown preset '{p}'.")
        for key in tpl.get("settings", {}):
            if key not in ALLOWED_SETTINGS:
                raise ValueError(f"Template '{tname}' has unsupported setting '{key}'.")

    if not isinstance(domains, dict):
        raise ValueError("domains.json must be a JSON object.")
    for domain, cfg in domains.items():
        if len(domain) > 253 or not DOMAIN_RE.match(domain):
            raise ValueError(f"Invalid domain name '{domain}'.")
        if not isinstance(cfg, dict):
            raise ValueError(f"Domain '{domain}' entry must be an object.")
        extra = set(cfg) - ALLOWED_DOMAIN_KEYS
        if extra:
            raise ValueError(f"Domain '{domain}' has unknown keys: {sorted(extra)}")
        if "template" in cfg and not isinstance(cfg["template"], str):
            raise ValueError(f"Domain '{domain}' template must be a string.")
        template_name = cfg.get("template", "default")
        if template_name not in templates:
            raise ValueError(f"Domain '{domain}' references unknown template '{template_name}'.")
        if "zone_only" in cfg and not isinstance(cfg["zone_only"], bool):
            raise ValueError(f"Domain '{domain}' zone_only must be boolean.")

        domain_preset_names = list(templates[template_name].get("presets", []))
        if "presets" in cfg:
            if not isinstance(cfg["presets"], list):
                raise ValueError(f"Domain '{domain}' presets must be a list.")
            for p in cfg["presets"]:
                if p not in presets:
                    raise ValueError(f"Domain '{domain}' references unknown preset '{p}'.")
                domain_preset_names.append(p)

        overrides = cfg.get("overrides", {})
        if not isinstance(overrides, dict):
            raise ValueError(f"Domain '{domain}' overrides must be an object.")
        extra_ov = set(overrides) - ALLOWED_OVERRIDE_KEYS
        if extra_ov:
            raise ValueError(f"Domain '{domain}' has unknown override keys: {sorted(extra_ov)}")

        for flag in ("bot_fight_mode", "web_analytics", "email_routing", "dmarc_management"):
            if flag in overrides and not isinstance(overrides[flag], bool):
                raise ValueError(f"Domain '{domain}' override '{flag}' must be boolean.")

        for key in overrides.get("settings", {}):
            if key not in ALLOWED_SETTINGS:
                raise ValueError(f"Domain '{domain}' has unsupported setting '{key}'.")

        custom_rules = overrides.get("custom_rules", templates[template_name].get("custom_rules", defaults.get("custom_rules", [])))
        rl_rules = overrides.get("rate_limit_rules", templates[template_name].get("rate_limit_rules", defaults.get("rate_limit_rules", [])))
        valid_refs = (
            validate_rules(custom_rules, ALLOWED_CUSTOM_ACTIONS, f"{domain}.custom_rules", max_count=5)
            | validate_rules(rl_rules, ALLOWED_RATELIMIT_ACTIONS, f"{domain}.rate_limit_rules", max_count=1)
        )
        if "rate_limit" in overrides:
            merged_rl = {**defaults.get("rate_limit", {}), **templates[template_name].get("rate_limit", {}), **overrides["rate_limit"]}
            validate_rate_limit(merged_rl, f"{domain}.rate_limit")

        merged_exprs = {
            **defaults.get("rule_expressions", {}),
            **templates[template_name].get("rule_expressions", {}),
            **overrides.get("rule_expressions", {}),
        }
        for ref, expr in merged_exprs.items():
            if ref not in valid_refs or not isinstance(expr, str) or not expr.strip():
                raise ValueError(f"Domain '{domain}' has invalid rule_expressions entry '{ref}'.")

        merged_records = {}
        sources = [defaults.get("records", {})]
        for p in domain_preset_names:
            sources.append(presets[p].get("records", {}))
        sources.append(templates[template_name].get("records", {}))
        for src in sources:
            for label, rec in src.items():
                merged_records[label] = dict(rec)
        for label, rec in overrides.get("records", {}).items():
            if not isinstance(rec, dict):
                raise ValueError(f"Domain '{domain}' record override '{label}' must be an object.")
            merged_records[label] = {**merged_records.get(label, {}), **rec}

        for label, rec in merged_records.items():
            rtype = rec.get("type")
            name = rec.get("name", label)
            ttl = rec.get("ttl", 1)
            if name not in ("@", "*") and not LABEL_RE.match(name):
                raise ValueError(f"Domain '{domain}' record '{label}' has invalid name '{name}'.")
            if not isinstance(ttl, int) or isinstance(ttl, bool) or (ttl != 1 and not (60 <= ttl <= 86400)):
                raise ValueError(f"Domain '{domain}' record '{label}' has invalid TTL '{ttl}'.")
            if rtype == "A":
                addr = servers.get(rec["server"]) if "server" in rec else rec.get("content")
                if not isinstance(addr, str):
                    raise ValueError(f"Domain '{domain}' record '{label}' references unknown server or missing content.")
                ipaddress.IPv4Address(addr)
            elif rtype == "AAAA":
                addr = servers.get(rec["server"]) if "server" in rec else rec.get("content")
                if not isinstance(addr, str):
                    raise ValueError(f"Domain '{domain}' record '{label}' references unknown server or missing content.")
                ipaddress.IPv6Address(addr)
            elif rtype == "CNAME":
                target = rec.get("target")
                is_local = target in merged_records and target != label and target != "*"
                is_fqdn = isinstance(target, str) and bool(DOMAIN_RE.match(target))
                if not (is_local or is_fqdn):
                    raise ValueError(f"Domain '{domain}' record '{label}' has invalid CNAME target '{target}'.")
            elif rtype == "TXT":
                if rec.get("proxied", False) is not False or not rec.get("content"):
                    raise ValueError(f"Domain '{domain}' TXT record '{label}' must be unproxied with nonempty content.")
            elif rtype == "MX":
                priority = rec.get("priority")
                content = rec.get("content")
                if (
                    rec.get("proxied", False) is not False
                    or not isinstance(priority, int)
                    or isinstance(priority, bool)
                    or not (0 <= priority <= 65535)
                    or not isinstance(content, str)
                    or not DOMAIN_RE.match(content)
                ):
                    raise ValueError(f"Domain '{domain}' MX record '{label}' must be unproxied with valid host and priority.")
            else:
                raise ValueError(f"Domain '{domain}' record '{label}' has unsupported type '{rtype}'.")

        merged_r2 = {}
        r2_sources = [defaults.get("r2_domains", {})]
        for p in domain_preset_names:
            r2_sources.append(presets[p].get("r2_domains", {}))
        r2_sources.append(templates[template_name].get("r2_domains", {}))
        for src in r2_sources:
            for label, r2cfg in src.items():
                merged_r2[label] = dict(r2cfg)
        for label, r2cfg in overrides.get("r2_domains", {}).items():
            if not isinstance(r2cfg, dict):
                raise ValueError(f"Domain '{domain}' r2_domains override '{label}' must be an object.")
            merged_r2[label] = {**merged_r2.get(label, {}), **r2cfg}

        for label, r2cfg in merged_r2.items():
            if label != "@" and (label.startswith("*") or not LABEL_RE.match(label)):
                raise ValueError(f"Domain '{domain}' r2_domains label '{label}' is invalid.")
            bucket = r2cfg.get("bucket")
            if not isinstance(bucket, str) or not BUCKET_RE.match(bucket):
                raise ValueError(f"Domain '{domain}' r2_domains '{label}' has invalid bucket '{bucket}'.")
            if "enabled" in r2cfg and not isinstance(r2cfg["enabled"], bool):
                raise ValueError(f"Domain '{domain}' r2_domains '{label}' enabled must be boolean.")
            if "min_tls" in r2cfg and r2cfg["min_tls"] is not None and r2cfg["min_tls"] not in ALLOWED_MIN_TLS:
                raise ValueError(f"Domain '{domain}' r2_domains '{label}' has invalid min_tls '{r2cfg['min_tls']}'.")

    return domains


def main():
    root = Path(__file__).resolve().parents[1]
    domains = validate_all(root)
    print(f"Validated {len(domains)} domain(s) in config/domains.json.")


if __name__ == "__main__":
    try:
        main()
    except ValueError as err:
        sys.exit(f"Input validation failed: {err}")
