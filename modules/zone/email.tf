variable "email_routing" {
  type    = bool
  default = false
}

variable "email_destinations" {
  type      = map(string)
  sensitive = true
  default   = {}
}

variable "email_catch_all" {
  type = object({
    enabled     = bool
    action      = string
    destination = optional(string)
  })
  default = null
  validation {
    condition = (
      var.email_catch_all == null ||
      (
        contains(["drop", "forward"], var.email_catch_all.action) &&
        (var.email_catch_all.action != "forward" || try(trimspace(var.email_catch_all.destination) != "", false))
      )
    )
    error_message = "Use action 'drop' or 'forward' with a nonempty destination alias for email_catch_all."
  }
}

locals {
  email_routing_active = var.email_routing && var.email_catch_all != null ? cloudflare_zone.this.status == "active" : false
}

resource "cloudflare_email_routing_dns" "this" {
  count = local.email_routing_active ? 1 : 0

  zone_id = cloudflare_zone.this.id
  name    = cloudflare_zone.this.name
}

resource "cloudflare_email_routing_settings" "this" {
  count = local.email_routing_active ? 1 : 0

  zone_id            = cloudflare_zone.this.id
  support_subaddress = false

  depends_on = [cloudflare_email_routing_dns.this]
}

resource "cloudflare_email_routing_catch_all" "this" {
  count = local.email_routing_active ? 1 : 0

  zone_id = cloudflare_zone.this.id
  enabled = var.email_catch_all.enabled
  matchers = [{
    type = "all"
  }]
  actions = [{
    type  = var.email_catch_all.action
    value = var.email_catch_all.action == "forward" ? [var.email_destinations[var.email_catch_all.destination]] : null
  }]

  depends_on = [
    cloudflare_email_routing_dns.this,
    cloudflare_email_routing_settings.this,
  ]
}
