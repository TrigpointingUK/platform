# Edge handling for the wiki's history-style pages: RecentChanges (and
# RecentChangesLinked), Special:Log, page histories, diffs and old revisions.
#
# Crawlers that ignore robots.txt walk these pages with every combination of
# parameters (days, limit, from, hidebots, target...). In one week in Dec 2026
# that was about 320k requests over 266k distinct URLs, so caching them by URL
# can't help, and at peak they used several times the wiki's CPU. Instead:
#
# - Logged-out requests for the plain form of a page (only the parameters
#   MediaWiki's own links use) and for feeds are cached briefly at the edge:
#   see the wiki rule in cache_rules.tf.
# - Logged-out requests carrying any other parameter get a Managed Challenge
#   (http_request_firewall_custom). Most people pass it without noticing;
#   crawlers don't. Feeds are never challenged, since feed readers can't solve
#   one, and neither are the RecentChanges filter UI's background fetches.
#
# Logged-in members (a mediawiki_session cookie) bypass both. MediaWiki also
# sets that cookie when someone opens the login page.
#
# The Free plan has no regex operator, so these use contains/starts_with and
# the argument-name array. Path and query are URL-decoded and lower-cased
# because crawlers send both Special:RecentChanges and Special%3ARecentChanges.

locals {
  wiki_logged_out = "http.host eq \"wiki.trigpointing.uk\" and not http.cookie contains \"mediawiki_session=\""

  # Special:Log is matched exactly (or with a /subpage) so the Special:Login
  # alias of the login page doesn't match.
  wiki_history_page = "(${join(" or ", [
    "starts_with(lower(url_decode(http.request.uri.path)), \"/special:recentchanges\")",
    "lower(url_decode(http.request.uri.path)) eq \"/special:log\"",
    "starts_with(lower(url_decode(http.request.uri.path)), \"/special:log/\")",
    "lower(url_decode(http.request.uri.query)) contains \"title=special:recentchanges\"",
    "lower(url_decode(http.request.uri.query)) contains \"title=special:log&\"",
    "lower(url_decode(http.request.uri.query)) contains \"title=special:log/\"",
    "ends_with(lower(url_decode(http.request.uri.query)), \"title=special:log\")",
    "lower(http.request.uri.query) contains \"action=history\"",
    "any(http.request.uri.args.names[*] in {\"diff\" \"oldid\"})",
  ])})"

  # Plain form: no query string, or only the parameters MediaWiki's own links
  # use for these pages.
  wiki_plain_query = "(http.request.uri.query eq \"\" or all(http.request.uri.args.names[*] in {\"title\" \"action\" \"diff\" \"oldid\" \"curid\"}))"

  # RecentChanges/contributions feeds, from index.php (feed=atom) or api.php
  # (action=feedrecentchanges).
  wiki_feed = "(any(http.request.uri.args.names[*] eq \"feed\") or lower(http.request.uri.query) contains \"action=feed\")"

  # The RecentChanges filter UI fetches results in the background
  # (resources/src/mediawiki.rcfilters/Controller.js _queryChangesList): always
  # with action=render, via jQuery, which adds X-Requested-With. A background
  # fetch can't show or pass a challenge, so challenging it just blanks the
  # results. MediaWiki never links action=render URLs, so a crawler would have
  # to forge both on purpose to get through.
  wiki_filter_ui_fetch = "(lower(http.request.uri.query) contains \"action=render\" and any(http.request.headers[\"x-requested-with\"][*] eq \"XMLHttpRequest\"))"

  wiki_cache_expression     = "(${local.wiki_logged_out}) and ((${local.wiki_history_page} and ${local.wiki_plain_query}) or ${local.wiki_feed})"
  wiki_challenge_expression = "(${local.wiki_logged_out}) and ${local.wiki_history_page} and not ${local.wiki_plain_query} and not ${local.wiki_feed} and not ${local.wiki_filter_ui_fetch}"
}
