terraform {
  required_version = ">= 1.10, < 2.0"
  required_providers {
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "= 5.30.0"
    }
  }
}

variable "account_id" {
  type      = string
  sensitive = true
  validation {
    condition     = can(regex("^[a-f0-9]{32}$", var.account_id))
    error_message = "Provide a valid Cloudflare account ID."
  }
}

variable "email_destinations" {
  type      = map(string)
  sensitive = true
  validation {
    condition = alltrue([
      for alias, address in var.email_destinations :
      can(regex("^[a-z0-9_-]+$", alias)) &&
      can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", address))
    ])
    error_message = "Provide valid email alias names and destination addresses."
  }
}

variable "zone_only_domains" {
  type    = set(string)
  default = []
}

variable "exclude_domains" {
  type    = set(string)
  default = []
}

locals {
  raw_domains = jsondecode(file("${path.root}/config/domains.json"))
  domains     = { for name, cfg in local.raw_domains : name => cfg if !contains(var.exclude_domains, name) }
  config      = jsondecode(file("${path.root}/config/templates.json"))
  servers     = jsondecode(file("${path.root}/config/servers.json"))
  presets     = try(local.config.presets, {})

  domain_templates = {
    for name, domain in local.domains :
    name => try(domain.template, "default")
  }
  domain_presets = {
    for name, domain in local.domains :
    name => concat(
      try(local.config.templates[local.domain_templates[name]].presets, []),
      try(domain.presets, [])
    )
  }
  zone_only = {
    for name, domain in local.domains :
    name => try(domain.zone_only, false) || contains(var.zone_only_domains, name)
  }
  preset_records = {
    for name, names in local.domain_presets :
    name => merge([for p in names : try(local.presets[p].records, {})]...)
  }
  preset_settings = {
    for name, names in local.domain_presets :
    name => merge([for p in names : try(local.presets[p].settings, {})]...)
  }
  preset_r2_domains = {
    for name, names in local.domain_presets :
    name => merge([for p in names : try(local.presets[p].r2_domains, {})]...)
  }
  r2_domains = {
    for name, domain in local.domains : name => {
      for label, cfg in merge(
        try(local.config.defaults.r2_domains, {}),
        local.preset_r2_domains[name],
        try(local.config.templates[local.domain_templates[name]].r2_domains, {})
      ) :
      label => merge(cfg, try(domain.overrides.r2_domains[label], {}))
    }
  }
  extra_r2_domains = {
    for name, domain in local.domains : name => {
      for label, cfg in try(domain.overrides.r2_domains, {}) :
      label => cfg if !contains(keys(local.r2_domains[name]), label)
    }
  }
  all_r2_domains = {
    for name in keys(local.domains) :
    name => merge(local.r2_domains[name], local.extra_r2_domains[name])
  }
  records = {
    for name, domain in local.domains : name => {
      for label, record in merge(
        local.config.defaults.records,
        local.preset_records[name],
        try(local.config.templates[local.domain_templates[name]].records, {})
      ) :
      label => merge(record, try(domain.overrides.records[label], {}))
    }
  }
  extra_records = {
    for name, domain in local.domains : name => {
      for label, record in try(domain.overrides.records, {}) :
      label => record if !contains(keys(local.records[name]), label)
    }
  }
  all_records = {
    for name in keys(local.domains) :
    name => merge(local.records[name], local.extra_records[name])
  }
}

module "zone" {
  source   = "./modules/zone"
  for_each = local.domains

  name       = each.key
  account_id = var.account_id
  bot_fight_mode = local.zone_only[each.key] ? null : try(
    each.value.overrides.bot_fight_mode,
    local.config.templates[local.domain_templates[each.key]].bot_fight_mode,
    local.config.defaults.bot_fight_mode,
    null
  )
  web_analytics = local.zone_only[each.key] ? false : try(
    each.value.overrides.web_analytics,
    local.config.templates[local.domain_templates[each.key]].web_analytics,
    local.config.defaults.web_analytics,
    false
  )
  email_routing = local.zone_only[each.key] ? false : try(
    each.value.overrides.email_routing,
    local.config.templates[local.domain_templates[each.key]].email_routing,
    local.config.defaults.email_routing,
    false
  )
  email_destinations = var.email_destinations
  email_catch_all = local.zone_only[each.key] ? null : merge(
    local.config.defaults.email.catch_all,
    try(local.config.templates[local.domain_templates[each.key]].email.catch_all, {}),
    try(each.value.overrides.email.catch_all, {})
  )
  custom_rules = [
    for rule in try(
      each.value.overrides.custom_rules,
      local.config.templates[local.domain_templates[each.key]].custom_rules,
      local.config.defaults.custom_rules
      ) : {
      ref               = rule.ref
      description       = rule.description
      enabled           = rule.enabled
      action            = rule.action
      expression        = rule.expression
      action_parameters = try(rule.action_parameters, null)
      logging           = try(rule.logging, null)
    } if !local.zone_only[each.key]
  ]
  rate_limit_rules = [
    for rule in try(
      each.value.overrides.rate_limit_rules,
      local.config.templates[local.domain_templates[each.key]].rate_limit_rules,
      local.config.defaults.rate_limit_rules
      ) : {
      ref         = rule.ref
      description = rule.description
      enabled     = rule.enabled
      action      = rule.action
      expression  = rule.expression
    } if !local.zone_only[each.key]
  ]
  rule_expressions = local.zone_only[each.key] ? {} : merge(
    try(local.config.defaults.rule_expressions, {}),
    try(local.config.templates[local.domain_templates[each.key]].rule_expressions, {}),
    try(each.value.overrides.rule_expressions, {})
  )
  rate_limit = merge(
    local.config.defaults.rate_limit,
    try(local.config.templates[local.domain_templates[each.key]].rate_limit, {}),
    try(each.value.overrides.rate_limit, {})
  )
  settings = {
    for key, value in merge(
      local.config.defaults.settings,
      local.preset_settings[each.key],
      try(local.config.templates[local.domain_templates[each.key]].settings, {}),
      try(each.value.overrides.settings, {})
    ) : key => value if !local.zone_only[each.key]
  }
  records = {
    for label, record in local.all_records[each.key] : label => {
      name     = try(record.name, label)
      type     = record.type
      content  = contains(["A", "AAAA"], record.type) ? (try(record.server, null) != null ? local.servers[record.server] : record.content) : record.type == "CNAME" ? record.target : record.content
      proxied  = try(record.proxied, false)
      ttl      = try(record.ttl, 1)
      priority = try(record.priority, null)
    } if !local.zone_only[each.key]
  }
  r2_domains = {
    for label, cfg in local.all_r2_domains[each.key] : label => {
      bucket  = cfg.bucket
      enabled = try(cfg.enabled, true)
      min_tls = try(cfg.min_tls, "1.0")
    } if !local.zone_only[each.key]
  }
}

output "nameservers" {
  value = { for name, zone in module.zone : name => zone.nameservers }
}
