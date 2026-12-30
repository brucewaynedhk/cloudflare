terraform {
  required_providers {
    cloudflare = {
      source = "cloudflare/cloudflare"
    }
  }
}

variable "account_id" {
  type      = string
  sensitive = true
}

variable "name" {
  type = string
  validation {
    condition     = length(var.name) <= 253 && can(regex("^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$", var.name))
    error_message = "Use a lowercase domain name without a scheme or trailing dot."
  }
}

resource "cloudflare_zone" "this" {
  account = { id = var.account_id }
  name    = var.name
  type    = "full"

  lifecycle {
    prevent_destroy = true
  }
}

output "nameservers" {
  value = cloudflare_zone.this.name_servers
}
