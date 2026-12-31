# Cloudflare Zone Infrastructure

Modular Terraform and GitHub Actions automation for provisioning and managing Cloudflare zones from declarative JSON configuration.

## Features

- **Declarative JSON config (`config/`):** Add a domain to `config/domains.json` and push to `main` to provision it automatically.
- **Layered inheritance:** Settings, DNS records, WAF rules, and features inherit in order: `defaults` → `presets` → `templates.<name>` → `overrides` (omitting `template` uses `"default"`).
- **Universal DNS & WAF:** Supports `A`, `AAAA`, `CNAME` (local labels or external FQDNs), `TXT`, and `MX` records with optional TTL/priority, plus per-domain WAF expression overrides for any rule `ref`.
- **Safe two-stage onboarding:** Automatically creates new zones first, outputs assigned nameservers, then applies DNS, zone settings, Bot Fight Mode, custom WAF rules, and rate limiting.
- **Activation-gated features:** Web Analytics (RUM auto-install), Email Routing (MX/SPF/DKIM + catch-all forwarding), DMARC Management (`_dmarc` TXT + reporting), and R2 Custom Domains (`cdn.<domain>` → `web-assets`) activate automatically once a zone's nameservers are delegated and Cloudflare marks the zone `active`.
- **Plan guardrails:** Every `apply` runs through `scripts/plan_guard.py` via `scripts/terraform`, blocking destructive actions, unexpected drift, incomplete plans, mixed imports, and accidental WAF rule removals or disables.
- **Remote state on Cloudflare R2:** Uses Terraform's native S3 backend with lockfile support (`use_lockfile = true`) and serialized GitHub Actions concurrency.

## Repository Structure

```text
.
├── config/
│   ├── domains.json          # Managed domains, optional template and overrides
│   ├── servers.json          # Named IPv4 origin/target map
│   └── templates.json        # Shared defaults and reusable zone templates
├── modules/zone/
│   ├── main.tf               # Zone resource and nameserver output
│   ├── dns.tf                # DNS record management and validation
│   ├── r2.tf                 # Activation-gated R2 custom domains (e.g. cdn.<domain>)
│   ├── settings.tf           # Zone settings + activation-gated Web Analytics (RUM)
│   ├── waf.tf                # Bot Fight Mode, custom WAF rules, rate limiting
│   └── email.tf              # Activation-gated Email Routing (DNS, settings, catch-all)
├── scripts/
│   ├── common.py             # Shared .env loader and Cloudflare API helper
│   ├── terraform             # Safe Terraform launcher (loads env, runs plan_guard)
│   ├── plan_guard.py         # Policy checker for saved Terraform plans
│   ├── validate_inputs.py    # Strict JSON validator (duplicate keys, schema, refs, WAF rules)
│   └── deploy.py             # Staged plan/apply orchestrator with summary output
├── tests/                    # Unit tests for plan_guard and input validation
├── .github/workflows/
│   ├── pr-preview.yml        # PR validation, tests, and read-only plan preview
│   └── deploy.yml            # Auto-deploy on push to main (+ manual dispatch)
├── backend.tf                # R2 S3 backend configuration
├── main.tf                   # Root module wiring
└── .env.example              # Required environment variable names
```

## Quick Start

### 1. Prerequisites

- **Terraform** `>= 1.10, < 2.0` (workflows pin `1.17.3`)
- **Python** `3.11+` (standard library only, no third-party packages required)
- **Cloudflare R2 bucket** for Terraform state (configured in `backend.tf`, default bucket `terraform`, key `zones/terraform.tfstate`) with public access disabled

### 2. Cloudflare API Token Permissions

Create a scoped Cloudflare API token with:

- **Account**
  - `Account Settings`: **Read**, **Edit** *(required by Cloudflare for Web Analytics / RUM)*
  - `Workers R2 Storage`: **Read**, **Edit** *(required for R2 Custom Domains)*
- **Zone**
  - `Zone`: **Read**, **Edit**
  - `Zone Settings`: **Read**, **Edit**
  - `DNS`: **Read**, **Edit**
  - `Firewall Services`: **Read**, **Edit**
  - `Bot Management`: **Read**, **Edit**
  - `Email Routing Rules`: **Read**, **Edit**

### 3. Environment Variables & GitHub Secrets

Copy `.env.example` to `.env` for local runs, and add the same 6 keys under **GitHub → Settings → Secrets and variables → Actions**:

| Variable | Description |
| --- | --- |
| `CLOUDFLARE_API_TOKEN` | Scoped Cloudflare API token |
| `TF_VAR_ACCOUNT_ID` | 32-character hex Cloudflare Account ID |
| `TF_VAR_EMAIL_DESTINATIONS` | JSON map of email alias → verified destination address (e.g. `{"primary":"ops@example.com"}`) |
| `R2_ENDPOINT_URL_S3` | R2 S3 endpoint (`https://<account_id>.r2.cloudflarestorage.com`) |
| `R2_ACCESS_KEY_ID` | Bucket-scoped R2 S3 access key ID |
| `R2_SECRET_ACCESS_KEY` | Bucket-scoped R2 S3 secret access key |

Keep `.env`, state backups, and saved plans out of Git (already excluded in `.gitignore`).

## Day-to-Day Workflow

### Adding a New Domain

Add an entry to `config/domains.json`:

```json
{
  "example.com": {},
  "example.net": { "template": "firebase-web" },
  "example.org": {
    "template": "firebase-www",
    "overrides": {
      "email_routing": false,
      "settings": { "ssl": "strict" },
      "rule_expressions": {
        "registration_challenge": "(starts_with(http.request.uri.path, \"/register\"))"
      },
      "records": {
        "www": { "proxied": false }
      }
    }
  }
}
```

1. **Commit and push to `main`** (or open a PR first to preview changes via `PR Preview`).
2. **`Deploy Cloudflare Zones`** validates inputs, runs tests, creates any new zone(s) in Stage 1, applies DNS/settings/WAF/Bot Fight Mode in Stage 2, and prints the assigned nameservers in the workflow summary.
3. **Update nameservers at your registrar** to the assigned Cloudflare nameservers.
4. Once Cloudflare marks the domain **Active**, run **Actions → Deploy Cloudflare Zones → Run workflow** to automatically enable **Web Analytics (RUM)**, **Email Routing**, and **DMARC Management**.

*(Keep new zone additions in a separate commit from config edits to existing zones so Stage 1 zone creation stays isolated.)*

### Updating Shared Origins or Defaults

- Edit `config/servers.json` to update an origin IP across all domains referencing that server name.
- Edit `config/templates.json` to adjust shared settings, templates, WAF rules, or rate limits.

## Local Usage

Always use `./scripts/terraform` instead of calling `terraform` directly so `.env` credentials are mapped properly and `plan_guard.py` checks every `apply`:

```bash
# Validate JSON configs and run unit tests
python3 -B scripts/validate_inputs.py
python3 -B -m unittest discover -s tests -v

# Initialize Terraform backend
./scripts/terraform init

# Preview changes without applying
python3 -B scripts/deploy.py --plan-only

# Run staged deploy locally
python3 -B scripts/deploy.py
```

## Safety Guardrails

- **No destructive applies:** `scripts/terraform` disables `destroy`, requires a saved plan for `apply`, and rejects deletions, replacements, unexpected drift, incomplete plans, or removing/disabling existing WAF rules via `scripts/plan_guard.py`.
- **No accidental overwrites of unmanaged zones:** `scripts/deploy.py` checks Cloudflare before creating a new zone and aborts if the domain already exists outside Terraform state.
- **Zone protection:** `cloudflare_zone` uses `prevent_destroy = true`.
- **Serialized CI writes:** `deploy.yml` uses the `cloudflare-terraform` concurrency group (`cancel-in-progress: false`).
