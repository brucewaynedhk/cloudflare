variable "settings" {
  type = any
  validation {
    condition = alltrue([
      for key in keys(var.settings) : contains([
        "ssl", "always_use_https", "automatic_https_rewrites",
        "cache_level", "browser_cache_ttl", "edge_cache_ttl", "always_online",
        "brotli", "http3", "early_hints", "rocket_loader",
        "0rtt", "fonts", "speed_brain"
      ], key)
    ])
    error_message = "Unsupported zone setting. Check the settings in config/templates.json and config/domains.json."
  }
}

resource "cloudflare_zone_setting" "this" {
  for_each = var.settings

  zone_id    = cloudflare_zone.this.id
  setting_id = each.key
  value      = each.value
}

variable "web_analytics" {
  type    = bool
  default = false
}

resource "cloudflare_web_analytics_site" "this" {
  count = var.web_analytics ? (cloudflare_zone.this.status == "active" ? 1 : 0) : 0

  account_id   = var.account_id
  zone_tag     = cloudflare_zone.this.id
  auto_install = true
}
