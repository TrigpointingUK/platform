# Zone-level WAF rulesets for trigpointing.uk (all hosts in the zone).
#
# Both were made in the Cloudflare dashboard and adopted with the import blocks
# below. The zone is on the Free plan: at most 5 custom rules and 1 rate
# limiting rule, and no regex operator in expressions.

import {
  to = cloudflare_ruleset.firewall_custom
  id = "zones/5a8a43d37aff74c0504bb729ed4f379e/a85fad31f3624a7292811f1889e9bf69"
}

import {
  to = cloudflare_ruleset.rate_limit
  id = "zones/5a8a43d37aff74c0504bb729ed4f379e/c9c960bce26e4a1286469f1655aeb8eb"
}

# The skip rules let trusted traffic past rate limiting, the managed WAF, Super
# Bot Fight Mode and the rest of this ruleset, so they must stay first.
resource "cloudflare_ruleset" "firewall_custom" {
  zone_id     = data.cloudflare_zones.production.result[0].id
  name        = "default"
  description = ""
  kind        = "zone"
  phase       = "http_request_firewall_custom"

  rules = [
    {
      action      = "skip"
      description = "Allow auth0"
      enabled     = true
      expression  = "(http.request.uri.path eq \"/v1/users\" and http.request.method eq \"POST\" and any(http.request.headers[\"x-auth0-webhook\"][*] eq \"post-user-registration\"))"
      action_parameters = {
        phases   = ["http_ratelimit", "http_request_firewall_managed", "http_request_sbfm"]
        products = ["zoneLockdown", "uaBlock", "bic", "hot", "securityLevel", "rateLimit", "waf"]
        ruleset  = "current"
      }
      logging = {
        enabled = true
      }
    },
    {
      action      = "skip"
      description = "Whitelist internal TrigpointingUK addresses"
      enabled     = true
      expression  = "(ip.src in {${join(" ", var.waf_skip_ips)}}) or (http.user_agent contains \"Trigpointing\") or (http.user_agent contains \"PillarPoint\") or (len(http.request.headers[\"x-auth0-webhook\"]) > 0) or (http.request.uri.path wildcard r\"/users/*\")"
      action_parameters = {
        phases   = ["http_ratelimit", "http_request_firewall_managed", "http_request_sbfm"]
        products = ["zoneLockdown", "uaBlock", "bic", "securityLevel", "hot", "rateLimit", "waf"]
        ruleset  = "current"
      }
      logging = {
        enabled = true
      }
    },
    # See wiki_edge.tf.
    {
      action      = "managed_challenge"
      description = "Challenge logged-out wiki history/diff/RecentChanges requests with extra parameters"
      enabled     = true
      expression  = local.wiki_challenge_expression
    },
  ]
}

# The Free plan's one rate limiting rule: it can match only on the URL path (no
# host, query or cookie), counts per IP and data centre over 10 seconds, and its
# only action is to block that IP for 10 seconds (the API rejects
# managed_challenge as "not entitled").
#
# It covers paths that only the wiki uses for page views, plus /index.php,
# which the forum shares for its board index; nobody loads either ten times in
# ten seconds. api.php and load.php are left out: one page view fetches several
# load.php resources, and VisualEditor calls the API constantly.
#
# This replaces a rule from when the wiki lived under /w/ and /wiki/ on the main
# site (those paths now redirect before this phase), which also blocked every
# verified bot, such as search engines, across the whole zone.
resource "cloudflare_ruleset" "rate_limit" {
  zone_id     = data.cloudflare_zones.production.result[0].id
  name        = "default"
  description = ""
  kind        = "zone"
  phase       = "http_ratelimit"

  rules = [
    {
      action      = "block"
      description = "Wiki rate limit"
      enabled     = true
      expression  = "(http.request.uri.path wildcard r\"/Special:*\") or (http.request.uri.path wildcard r\"/Special%3A*\") or (http.request.uri.path eq \"/index.php\")"
      ratelimit = {
        characteristics     = ["ip.src", "cf.colo.id"]
        period              = 10
        requests_per_period = 10
        mitigation_timeout  = 10
      }
    },
  ]
}
