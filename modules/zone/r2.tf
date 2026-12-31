variable "r2_domains" {
  type = map(object({
    bucket  = string
    enabled = optional(bool, true)
    min_tls = optional(string, "1.0")
  }))
  default = {}
  validation {
    condition = alltrue([
      for label, cfg in var.r2_domains :
      (label == "@" || can(regex("^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$", label))) &&
      can(regex("^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$", cfg.bucket)) &&
      (cfg.min_tls == null || contains(["1.0", "1.1", "1.2", "1.3"], cfg.min_tls))
    ])
    error_message = "Each R2 custom domain needs a valid subdomain label (or @), bucket name, and optional min_tls (1.0-1.3)."
  }
}

locals {
  active_r2_domains = length(var.r2_domains) > 0 ? (
    cloudflare_zone.this.status == "active" ? {
      for label, cfg in var.r2_domains : label => cfg if cfg.enabled
    } : {}
  ) : {}
}

resource "cloudflare_r2_custom_domain" "this" {
  for_each = local.active_r2_domains

  account_id  = var.account_id
  bucket_name = each.value.bucket
  domain      = each.key == "@" ? var.name : "${each.key}.${var.name}"
  enabled     = true
  zone_id     = cloudflare_zone.this.id
  min_tls     = each.value.min_tls
}
