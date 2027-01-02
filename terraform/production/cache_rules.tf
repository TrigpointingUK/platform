# Cloudflare Cache Rules for Production Environment
# These rules control caching behavior for trigpointing.uk and www.trigpointing.uk
#
# NOTE: This manages the existing "default" cache ruleset for the zone.
# Imported with: terraform import cloudflare_ruleset.cache_rules zones/5a8a43d37aff74c0504bb729ed4f379e/b36366930c0045a8aa24b79b35d26cf6

resource "cloudflare_ruleset" "cache_rules" {
  zone_id     = data.cloudflare_zones.production.result[0].id
  name        = "default"
  description = ""
  kind        = "zone"
  phase       = "http_request_cache_settings"

  rules = [
    # Rule 1: API Export endpoints - short cache with revalidation
    # Combines /v1/trigs/export and /v1/trigs/geojson to save on rule limit
    {
      action      = "set_cache_settings"
      expression  = "(http.request.uri.path wildcard r\"/v1/trigs/export\") or (http.request.uri.path wildcard r\"/v1/trigs/geojson\")"
      description = "API Export endpoints - short cache, revalidates via ETag"
      enabled     = true

      action_parameters = {
        cache = true
        edge_ttl = {
          mode    = "override_origin"
          default = 300 # 5 minutes (API handles freshness with 60s checks)
        }
        browser_ttl = {
          mode = "respect_origin" # Respect the Cache-Control: max-age=60
        }
        serve_stale = {
          disable_stale_while_updating = false
        }
      }
    },

    # Rule 2: Respect origin cache headers for all other requests
    # This allows static assets with Cache-Control: immutable to be cached
    # while respecting no-cache headers from dynamic content
    {
      action      = "set_cache_settings"
      expression  = "http.host in {\"trigpointing.uk\" \"www.trigpointing.uk\"}"
      description = "Respect origin cache headers for all other resources"
      enabled     = true

      action_parameters = {
        cache                = true
        respect_strong_etags = true
        # This makes assets eligible for cache while respecting origin headers
        # Static assets with Cache-Control: immutable will be cached
        # API responses with no-cache will not be cached
      }
    },

    # Rule 3: Bypass cache for SPA routes (paths with no file extension)
    # Covers client-side routes like /trigs, /logs, /users and /map. Must come
    # after rule 2: when several rules match, the last one wins. nginx answers
    # some of these URLs differently for crawlers, so a cached copy could reach
    # the wrong visitors. Files outside /assets/ (logo, icons, maps) have an
    # extension and stay under rule 2.
    {
      action      = "set_cache_settings"
      expression  = "(http.host in {\"trigpointing.uk\" \"www.trigpointing.uk\"}) and not starts_with(http.request.uri.path, \"/assets/\") and not starts_with(http.request.uri.path, \"/app/assets/\") and not starts_with(http.request.uri.path, \"/v1/\") and http.request.uri.path.extension eq \"\""
      description = "Bypass cache for SPA routes (paths with no file extension)"
      enabled     = true

      action_parameters = {
        cache = false # Bypass cache entirely for SPA routes
      }
    },

    # Rule 4: Photo bucket - cache aggressively.
    # S3 sends no Cache-Control header, so without an explicit edge_ttl override
    # CloudFlare would fall back to a short default TTL and most views would still
    # reach S3 as billable egress. Photo object names carry a revision suffix
    # (P451921_r1.jpg), so a new upload or rotation produces a new key and the
    # cached copy never goes stale.
    # No other rule in this ruleset matches the photos.* host, so this rule is
    # order-independent and is appended to keep the diff on existing rules empty.
    {
      action      = "set_cache_settings"
      expression  = "(http.host eq \"photos.trigpointing.uk\")"
      description = "Cache photo bucket objects at the edge"
      enabled     = true

      action_parameters = {
        cache = true
        edge_ttl = {
          mode    = "override_origin"
          default = 2592000 # 30 days
        }
        browser_ttl = {
          mode    = "override_origin"
          default = 604800 # 7 days
        }
        respect_strong_etags = true
        serve_stale = {
          disable_stale_while_updating = false
        }
      }
    },

    # Rule 5: Wiki history-style pages and feeds, logged-out visitors only.
    # Expression and rationale in wiki_edge.tf. MediaWiki marks these responses
    # private, so the edge TTL overrides the origin; browsers still follow the
    # origin header and don't cache them. MediaWiki serves the mobile skin at
    # the same URLs, so phones and desktops are cached separately. Like rule 4,
    # this only matches its own host, so its position doesn't matter.
    {
      action      = "set_cache_settings"
      expression  = local.wiki_cache_expression
      description = "Cache wiki RecentChanges/history/diff pages and feeds for logged-out visitors"
      enabled     = true

      action_parameters = {
        cache = true
        edge_ttl = {
          mode    = "override_origin"
          default = 900 # 15 minutes: logged-out views of these pages may lag edits by this much
        }
        browser_ttl = {
          mode = "respect_origin"
        }
        cache_key = {
          cache_by_device_type = true
        }
      }
    },

    # Rule 6: API reference data and news - the same for every visitor.
    # The API sets how long with Cache-Control: s-maxage. Exact paths, so that
    # /v1/news/dismissals (per member) is never cached. Cloudflare keys its cache
    # on the Origin header too, so each site gets its own CORS headers.
    {
      action      = "set_cache_settings"
      expression  = "(http.host eq \"api.trigpointing.uk\") and (http.request.uri.path in {\"/v1/news\" \"/v1/conditions\" \"/v1/areas/types\"})"
      description = "API news and reference data - TTL set by the API"
      enabled     = true

      action_parameters = {
        cache = true
        edge_ttl = {
          mode = "respect_origin"
        }
        browser_ttl = {
          mode = "respect_origin"
        }
      }
    },

    # Rule 7: Avatars. Overwritten in place, so the API purges the URL when one
    # changes, and browsers only keep them briefly. Staging uses this host too.
    # See common/avatars-cdn.tf.
    {
      action      = "set_cache_settings"
      expression  = "(http.host eq \"avatars.trigpointing.uk\")"
      description = "Cache avatars at the edge"
      enabled     = true

      action_parameters = {
        cache = true
        edge_ttl = {
          mode    = "override_origin"
          default = 86400 # 1 day
        }
        browser_ttl = {
          mode    = "override_origin"
          default = 300 # 5 minutes
        }
      }
    }
  ]
}
