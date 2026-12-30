variable "bot_fight_mode" {
  type    = bool
  default = null
}

resource "cloudflare_bot_management" "this" {
  count = var.bot_fight_mode == null ? 0 : 1

  zone_id    = cloudflare_zone.this.id
  fight_mode = var.bot_fight_mode
  enable_js  = var.bot_fight_mode
}

variable "custom_rules" {
  type = list(object({
    ref               = string
    description       = string
    enabled           = bool
    action            = string
    expression        = string
    action_parameters = optional(object({ ruleset = optional(string) }))
    logging           = optional(object({ enabled = bool }))
  }))
  default = []
  validation {
    condition = (
      length(distinct([for rule in var.custom_rules : rule.ref])) == length(var.custom_rules) &&
      alltrue([
        for rule in var.custom_rules :
        trimspace(rule.ref) != "" &&
        trimspace(rule.description) != "" &&
        trimspace(rule.expression) != "" &&
        contains(["block", "challenge", "js_challenge", "log", "managed_challenge", "skip"], rule.action)
      ])
    )
    error_message = "Each custom rule must have a unique ref, readable description, valid action and nonempty expression."
  }
}

variable "rate_limit_rules" {
  type = list(object({
    ref         = string
    description = string
    enabled     = bool
    action      = string
    expression  = string
  }))
  default = []
  validation {
    condition = (
      length(distinct([for rule in var.rate_limit_rules : rule.ref])) == length(var.rate_limit_rules) &&
      alltrue([
        for rule in var.rate_limit_rules :
        trimspace(rule.ref) != "" &&
        trimspace(rule.description) != "" &&
        trimspace(rule.expression) != "" &&
        contains(["block", "challenge", "js_challenge", "log", "managed_challenge"], rule.action)
      ])
    )
    error_message = "Each rate limit rule must have a unique ref, readable description, valid action and nonempty expression."
  }
}

variable "rule_expressions" {
  type    = map(string)
  default = {}
  validation {
    condition = alltrue([
      for key, expression in var.rule_expressions :
      trimspace(key) != "" && trimspace(expression) != ""
    ])
    error_message = "Each rule_expressions entry must have a nonempty rule ref key and expression."
  }
}

variable "rate_limit" {
  type = object({
    requests_per_period = number
    period              = number
    mitigation_timeout  = number
  })
}

locals {
  all_rule_refs = concat(
    [for rule in var.custom_rules : rule.ref],
    [for rule in var.rate_limit_rules : rule.ref]
  )
  rulesets = merge(
    length(var.custom_rules) > 0 ? {
      http_request_firewall_custom = {
        name  = "default"
        phase = "http_request_firewall_custom"
        rules = [
          for rule in var.custom_rules : {
            ref               = rule.ref
            description       = rule.description
            enabled           = rule.enabled
            action            = rule.action
            action_parameters = rule.action_parameters
            logging           = rule.logging
            expression        = lookup(var.rule_expressions, rule.ref, rule.expression)
            ratelimit         = null
          }
        ]
      }
    } : {},
    length(var.rate_limit_rules) > 0 ? {
      http_ratelimit = {
        name  = "default"
        phase = "http_ratelimit"
        rules = [
          for rule in var.rate_limit_rules : {
            ref               = rule.ref
            description       = rule.description
            enabled           = rule.enabled
            action            = rule.action
            action_parameters = null
            logging           = null
            expression        = lookup(var.rule_expressions, rule.ref, rule.expression)
            ratelimit = merge(var.rate_limit, {
              characteristics = ["ip.src", "cf.colo.id"]
            })
          }
        ]
      }
    } : {}
  )
}

resource "cloudflare_ruleset" "protection" {
  for_each = local.rulesets

  zone_id = cloudflare_zone.this.id
  kind    = "zone"
  name    = each.value.name
  phase   = each.value.phase
  rules   = each.value.rules

  lifecycle {
    ignore_changes = [name]
    precondition {
      condition = alltrue([
        for ref in keys(var.rule_expressions) :
        contains(local.all_rule_refs, ref)
      ])
      error_message = "Every key in rule_expressions must match a rule ref in custom_rules or rate_limit_rules."
    }
  }
}
