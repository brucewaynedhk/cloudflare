#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TF_LAUNCHER = [sys.executable, str(ROOT / "scripts/terraform")]

sys.path.insert(0, str(ROOT / "scripts"))
from common import cf_get, cf_get_zone, cf_patch, get_env  # noqa: E402
from plan_guard import check_plan  # noqa: E402
from validate_inputs import load_json_strict, validate_all  # noqa: E402


def run_tf(args, capture=False, check=True):
    return subprocess.run(
        [*TF_LAUNCHER, *args],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        check=check,
    )


def state_zone_domains() -> set[str]:
    res = run_tf(["state", "list"], capture=True, check=False)
    if res.returncode != 0:
        return set()
    found = set()
    pattern = re.compile(r'^module\.zone\["([^"]+)"\]\.cloudflare_zone\.this$')
    for line in res.stdout.splitlines():
        m = pattern.match(line.strip())
        if m:
            found.add(m.group(1))
    return found


def inspect_plan(plan_path: Path) -> dict:
    res = run_tf(["show", "-json", str(plan_path)], capture=True)
    return json.loads(res.stdout)


def summarize_plan(plan: dict) -> dict[str, int]:
    counts: dict[str, int] = {}
    for rc in plan.get("resource_changes", []):
        action = ",".join(rc["change"]["actions"])
        if action in ("no-op", "read"):
            continue
        counts[action] = counts.get(action, 0) + 1
    return counts


def write_summary(lines: list[str]):
    text = "\n".join(lines) + "\n"
    print(text)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(text)


def plan_and_optionally_apply(plan_path: Path, extra_args: list[str], apply: bool) -> dict:
    res = run_tf(["plan", "-detailed-exitcode", *extra_args, f"-out={plan_path}"], check=False)
    if res.returncode == 1:
        raise RuntimeError("terraform plan failed.")
    plan = inspect_plan(plan_path)
    check_plan(plan)
    if res.returncode == 2 and apply:
        run_tf(["apply", str(plan_path)])
    return plan


def resolve_domain_flag(cfg: dict, templates_doc: dict, key: str, fallback: bool = False) -> bool:
    ov = cfg.get("overrides", {})
    if key in ov:
        return bool(ov[key])
    tpl = templates_doc["templates"][cfg.get("template", "default")]
    if key in tpl:
        return bool(tpl[key])
    defaults = templates_doc["defaults"]
    if key in defaults:
        return bool(defaults[key])
    return fallback


def sync_dmarc_management(token: str, domains: dict, templates_doc: dict, apply: bool) -> list[str]:
    changed = []
    for domain, cfg in sorted(domains.items()):
        if cfg.get("zone_only", False) or not resolve_domain_flag(cfg, templates_doc, "dmarc_management", False):
            continue
        z = cf_get_zone(token, domain)
        if not z or z.get("status") != "active":
            continue
        zid = z["id"]
        status = cf_get(token, f"zones/{zid}/email/auth/dmarc-reports")
        if not status.get("enabled"):
            if apply:
                cf_patch(token, f"zones/{zid}/email/auth/dmarc-reports", {"enabled": True, "skip_wizard": False})
                print(f"Enabled DMARC Management for {domain}.")
            changed.append(domain)
    return changed


def main():
    parser = argparse.ArgumentParser(description="Safe staged Terraform deploy for Cloudflare zones.")
    parser.add_argument("--plan-only", action="store_true", help="Preview and guard plans without applying.")
    args = parser.parse_args()

    domains = validate_all(ROOT)
    templates_doc = load_json_strict(ROOT / "config/templates.json")
    token = get_env("CLOUDFLARE_API_TOKEN", ROOT)
    managed = state_zone_domains()
    new_domains = sorted(d for d in domains if d not in managed)

    # Guard against recreating an existing unmanaged zone in Cloudflare.
    for domain in new_domains:
        existing = cf_get_zone(token, domain)
        if existing is not None:
            sys.exit(
                f"Refusing to create '{domain}': zone already exists in Cloudflare "
                f"(id={existing['id']}, status={existing['status']}). Adopt/import it first."
            )

    summary = ["## Cloudflare Terraform Summary", ""]
    plan_only_stage1_exit = False

    try:
        with tempfile.TemporaryDirectory(prefix="cf-deploy-") as tmpdir:
            tmp = Path(tmpdir)

            if new_domains and managed:
                stage0_plan_path = tmp / "stage0-existing.tfplan"
                exclude_arg = f"-var=exclude_domains={json.dumps(new_domains)}"
                print("Stage 0: syncing existing managed zone(s) before creating new zones...")
                stage0 = plan_and_optionally_apply(stage0_plan_path, [exclude_arg], apply=not args.plan_only)
                counts0 = summarize_plan(stage0)
                if counts0:
                    mode_label = "planned" if args.plan_only else "applied"
                    summary.append(f"- **Stage 0 (existing zones {mode_label}):** `{counts0}`")
                    if args.plan_only:
                        summary.append(f"- *(Plan-only mode: Stage 1 new zone creation for {', '.join(new_domains)} will run automatically after Stage 0 applies on `main`.)*")
                        plan_only_stage1_exit = True
                        return

            if new_domains:
                stage1_plan_path = tmp / "stage1-zones.tfplan"
                var_arg = f"-var=zone_only_domains={json.dumps(new_domains)}"
                print(f"Stage 1: onboarding new zone(s): {', '.join(new_domains)}")
                stage1 = plan_and_optionally_apply(stage1_plan_path, [var_arg], apply=not args.plan_only)
                counts = summarize_plan(stage1)
                summary.append(f"- **Stage 1 (new zones):** {', '.join(new_domains)} — changes: `{counts or 'none'}`")
                if args.plan_only:
                    summary.append("- *(Plan-only mode: Stage 2 DNS/settings/WAF will run automatically after Stage 1 applies on `main`.)*")
                    plan_only_stage1_exit = True
                    return

            stage2_plan_path = tmp / "stage2-config.tfplan"
            print("Stage 2: planning full zone configuration...")
            stage2 = plan_and_optionally_apply(stage2_plan_path, [], apply=not args.plan_only)
            counts2 = summarize_plan(stage2)
            mode_label = "planned" if args.plan_only else "applied"
            summary.append(f"- **Full configuration ({mode_label}):** `{counts2 or 'no changes'}`")

            dmarc_changed = sync_dmarc_management(token, domains, templates_doc, apply=not args.plan_only)
            if dmarc_changed:
                dmarc_label = "would enable" if args.plan_only else "enabled"
                summary.append(f"- **DMARC Management ({dmarc_label}):** {', '.join(dmarc_changed)}")
    finally:
        if not plan_only_stage1_exit:
            summary.extend(["", "| Domain | Status | Nameservers | Post-activation (RUM + Email + DMARC + R2) |", "| --- | --- | --- | --- |"])
            for domain in sorted(domains):
                try:
                    z = cf_get_zone(token, domain)
                except Exception:
                    z = None
                if not z:
                    summary.append(f"| `{domain}` | not created yet | — | pending creation |")
                    continue
                ns = ", ".join(f"`{n}`" for n in z.get("name_servers", []))
                status = z.get("status", "unknown")
                post = "active / enabled" if status == "active" else "waiting for nameserver delegation"
                summary.append(f"| `{domain}` | `{status}` | {ns} | {post} |")
        write_summary(summary)


if __name__ == "__main__":
    main()
