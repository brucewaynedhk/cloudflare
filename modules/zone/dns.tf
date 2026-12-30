variable "records" {
  type = map(object({
    name     = string
    type     = string
    content  = string
    proxied  = bool
    ttl      = optional(number, 1)
    priority = optional(number)
  }))
  validation {
    condition = alltrue([
      for label, record in var.records :
      contains(["A", "AAAA", "CNAME", "TXT", "MX"], record.type) &&
      (contains(["TXT", "MX"], record.type) || record.name == label) &&
      (contains(["@", "*"], record.name) || can(regex("^(\\*\\.)?[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?(\\.[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?)*$", record.name))) &&
      (record.ttl == 1 || (record.ttl >= 60 && record.ttl <= 86400))
    ])
    error_message = "Use a supported record type (A, AAAA, CNAME, TXT, MX), valid name, and TTL (1 or 60..86400)."
  }
  validation {
    condition = alltrue([
      for label, record in var.records :
      record.type == "A" ? can(cidrnetmask("${record.content}/32")) :
      record.type == "AAAA" ? (can(cidrhost("${record.content}/128", 0)) && strcontains(record.content, ":")) :
      record.type == "TXT" ? (!record.proxied && length(record.content) > 0) :
      record.type == "MX" ? (!record.proxied && record.priority != null && record.priority >= 0 && record.priority <= 65535 && can(regex("^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$", record.content))) : (
        record.type == "CNAME" && record.content != "*" && record.content != label && (
          contains(keys(var.records), record.content) ||
          can(regex("^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$", record.content))
        )
      )
    ])
    error_message = "Check record content: IPv4 for A, IPv6 for AAAA, unproxied text for TXT, unproxied host+priority for MX, or local label/FQDN for CNAME."
  }
}

locals {
  hostnames = { for label, record in var.records : label => record.name == "@" ? var.name : "${record.name}.${var.name}" }
}

resource "cloudflare_dns_record" "this" {
  for_each = var.records

  zone_id = cloudflare_zone.this.id
  name    = local.hostnames[each.key]
  type    = each.value.type
  content = (
    each.value.type == "CNAME" ? lookup(local.hostnames, each.value.content, each.value.content) :
    each.value.type == "TXT" ? jsonencode(each.value.content) : each.value.content
  )
  proxied  = each.value.proxied
  ttl      = each.value.ttl
  priority = each.value.type == "MX" ? each.value.priority : null
}
