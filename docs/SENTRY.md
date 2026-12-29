# Sentry monitoring

The React app reports to `trigpointinguk/platform-web` and FastAPI reports to
`trigpointinguk/platform-api`. Each SDK stays inactive without its DSN.
The API can also export OpenTelemetry to Grafana Cloud, which is switched off.

## Local development

Use the public client keys from the corresponding project's Sentry settings.
For the API, put `SENTRY_DSN` in the ignored root file `.env.sentry`, activate
the virtual environment and run
`uvicorn api.main:app --env-file .env.sentry --reload`. Keeping this file
separate from `.env` prevents ordinary pytest runs from sending events.
For the browser, put `VITE_SENTRY_DSN` in `web/.env.development.local`
and run `npm run dev` from `web/`. Restart each process after changes.

## Staging and production

Both environments use the same two Sentry projects. Filter events by
environment and use the commit SHA to identify the release. The image
builds select GitHub Actions repository variables by branch.

| Branch | Environment | API DSN | Web DSN |
| --- | --- | --- | --- |
| `develop` | `staging` | `SENTRY_API_DSN_STAGING` | `SENTRY_WEB_DSN_STAGING` |
| `main` | `production` | `SENTRY_API_DSN_PRODUCTION` | `SENTRY_WEB_DSN_PRODUCTION` |

Clear the corresponding variable and rebuild that image to disable
reporting for one environment. An empty DSN disables that SDK.

For ordinary traffic, development samples all new traces. Other environments
sample 10% of new traces.
The web app propagates trace headers only to API paths that always carry a
sign-in token, such as `/v1/users/me` and `/v1/lists`. On public requests the
headers would force a CORS preflight, so browser and API traces for those are
separate. WebDriver sessions send them everywhere (see Automated traffic).
The browser skips initialization on Android and Auth0 callback loads.
Both SDKs restrict request data and use explicit Sentry logs. Keep personal data and credentials out of exception messages
and log arguments.

### API 404s

FastAPI skips Sentry tracing for unknown paths such as `/v1/config`, even
when the caller sampled the trace. For registered routes the response
determines whether to keep the spans. A 404 discards the server span and
its child spans. CloudWatch access logs, Sentry metrics and exception
reporting remain enabled under their usual rules.

The Python SDK streams spans as they finish. The API holds up to 1,000
child spans per sampled request that finish before response headers.
Additional spans finished before headers are discarded. When upgrading
`sentry-sdk`, run `api/tests/test_sentry.py` to verify the SDK's internal
span capture hook still filters 404s before export.

## Session Replay

Replay is disabled in every environment to preserve the monthly quota.
Both sample rates are zero and the web app loads neither the session nor
canvas recorder. Errors still reach Sentry. Already open tabs running older
builds can continue sending recordings until they reload.

Keep `data-sentry-block` on private UI. Before enabling recordings again,
restore input masking, draft and private content blocking, disabled network
body capture, and buffer disposal on account changes and logout. Review
canvas privacy separately because individual pixels cannot be masked.

## Member identity

After sign-in, the browser matches the current Auth0 subject against
`/v1/users/me` before setting Sentry's user. FastAPI uses the member
resolved by its authentication dependencies for the current request.
Both use the numeric TrigpointingUK ID and username. A username containing
`@` or `|` is omitted to avoid sending email addresses or provider IDs.
Automatic user collection stays off.

### Comparing member and anonymous performance

In Explore → Traces, select `platform-web` and the environment. Filter to
`span.op:pageload transaction:"/trigs/:trigId"`, chart
`p75(measurements.ttfb)` and group by `visitor.type`. Add `!has:bot.reason`
to exclude suspected crawlers. Compare this with the unfiltered chart to
see their impact. Use `visitor.type:member` or `visitor.type:anonymous`
to inspect one group. Check sample sizes before comparing percentiles.

Both projects set `visitor.type` on errors, spans and metrics. The browser
uses `member` for a verified profile and `anonymous` once Auth0 confirms
the visitor is signed out. Unresolved sessions and mismatched profiles
remain `unknown`. The page-view counter waits up to five seconds for a
decision, flushing sooner on navigation or page hide. Spans use the
classification available when they finish.

API requests start as `anonymous` and become `member` when a dependency
verifies the member. Public requests without authentication can therefore
appear anonymous even when a member is browsing. Earlier measurements
retain the classification they had when recorded.

After Auth0 consumes a successful web callback, the app removes callback
parameters and reloads once so monitoring starts in a clean document.

## Metrics

In Sentry Explore, select Metrics, the appropriate project and environment.
The API and web app keep all activity counters, including bot counters.
In staging and production, the API randomly samples 10% of SQL timings,
HTTP timings, cache operations and tile requests. Development keeps all
measurements. Metric sampling is independent of trace sampling.

Each cache operation keeps its duration and size together. Each sampled tile
request includes all recorded stages. Use distributions for percentiles and
ratios. Their sample counts represent only the selected operations. Use the
sum of the relevant counter for activity totals.

Check organisation-wide application metric bytes in Sentry Stats after
deployment. With a 5 GB monthly budget, aim for under 160 MB per day across
all projects. Adjust `_DISTRIBUTION_SAMPLE_RATE` in `api/core/sentry.py` if
traffic changes.

| Project | Metric | Measurement |
| --- | --- | --- |
| Web | `trigpointing.page_views` | Initial page and each pathname change, grouped by route template |
| Web | `trigpointing.bot_page_views` | Automated page views, grouped by route template and `bot.reason` |
| API | `trigpointing.bot_requests` | Automated requests seen by the access middleware, grouped by route name and `bot.reason`, including failures |
| API | `trigpointing.trigs.searched` | Successful trig listing, location, unified and trig-specific search requests, including pagination |
| API | `trigpointing.logs.submitted` | New published logs and published drafts, excluding duplicate retries |
| API | `trigpointing.photos.uploaded` | Photos saved after both the file and thumbnail uploads succeed |
| API | `http.server.request.duration` | Milliseconds to response headers, grouped by route name, status and optional `cache.status`, excluding health checks |
| API | `trigpointing.cache.duration` | Milliseconds per response-cache get or set, including JSON decoding or encoding |
| API | `trigpointing.cache.item_size` | Bytes of serialised JSON including cache metadata, on hits and successful writes |
| API | `trigpointing.tile.duration` | Milliseconds per [tile request stage](infrastructure/TILE_PROXY.md#tile-latency-in-sentry) |
| API | `db.query.duration` | Milliseconds per successful SQLAlchemy cursor execution, including health-check queries |

Search counts measure requests, so a single search interaction can contribute
multiple requests. Metric labels exclude search strings, URL parameters,
record IDs and SQL.

### Redis response cache

In Explore → Metrics, select `platform-api` and one environment.

1. Count `trigpointing.cache.duration` samples filtered to `cache.operation:get`.
   Group by `cache.family` and `cache.outcome`. Calculate hit rate as
   `hits / (hits + misses)`, excluding errors. A lookup that fails to decode
   is an error. Disabled caches and bypassed lookups produce no samples.
2. Compare p95 duration and item size by family and operation (`get` or `set`).
   Writes report `stored` or `error`. Export and GeoJSON metadata use
   separate families ending in `.meta`. One request can make multiple lookups.
3. To measure the effect on visitors, compare p95 `http.server.request.duration`
   for the same route by `cache.status`. This reflects the response's
   `X-Cache-Status`, including bypasses and revalidation. A response marked
   `MISS` can also follow a failed lookup. Use the operation metric for Redis
   hit rates.

These measurements use the application metrics quota independently of trace
sampling. They add no cache spans or extra Redis commands. When introducing
cache families, update the allowed names in `api/services/cache_service.py`.

## Automated traffic

In Explore → Metrics, select the **sum** of either bot counter and group by
`bot.reason` or `route`. For example, filter the web counter to
`route:"/profile/:userId"` to monitor automated profile loads. The web counter
requires JavaScript and counts one view per pathname change. A page can make
several API requests. The counters measure different things and should be
charted separately. Neither estimates unique visitors.

Both apps use [shared rules](../res/sentry_bots.json). The first matching
reason wins.

| `bot.reason` | Signal |
| --- | --- |
| `suspected_crawler` | Exact Linux Chrome user agent observed repeatedly loading public profiles |
| `headless_chrome` | Explicit HeadlessChrome browser token |
| `known_crawler` | Recognised crawler token in the user agent |
| `webdriver` | Browser reports WebDriver control. The web SDK passes this hint in Sentry baggage to the API. |

The signals above get zero trace sampling and separate counters in place of ordinary Sentry metrics.
Errors remain enabled with a `bot.reason` tag, subject to project inbound
filters. The one exception is failed chunk loads, which the web app drops for
these signals: crawlers often abandon files that exist. Historical data is unchanged. Keep the exact browser match narrow
and review it if the crawling pattern changes. These signals are spoofable
and apply only to monitoring. They don't affect access or rate limits.

Two further exact Linux user agents are under observation. Both projects
set `bot.reason` to `suspected_linux_chrome_150` or
`suspected_linux_chrome_152` when no stronger rule matches. These signatures
keep ordinary sampling and visitor counters. Group spans or
`trigpointing.page_views` by `bot.reason` to review them separately.
An exact match is a hint and can include real visitors.

## CPU profiles

Profiling has been off in both SDKs since December 2026, to remove its
overhead from page loads and from the single API process. Tracing is
unaffected. Pyroscope is off too.

To profile the API again, pass `profile_lifecycle="trace"` and
`profile_session_sample_rate=1.0` to `sentry_sdk.init`. The SDK decides once
per process, so a lower rate could exclude the single API task for its whole
lifetime. For the browser, add `browserProfilingIntegration()`,
`profileLifecycle: "trace"` and a `profileSessionSampleRate`. It also needs
the `Document-Policy: js-profiling` response header on the app HTML. Think
twice before restoring that: the header alone, without the profiler, delays
reloads in proportion to the tab's JavaScript heap. With about 250 MB in use,
the first script request started 300 to 400 ms late, against 10 ms without it.

## Browser source maps

The web Docker build for both environments injects debug IDs into the final JavaScript and
source maps. To automate upload, configure a Sentry build token as the
GitHub Actions secret `SENTRY_AUTH_TOKEN`. The build reads it through a
BuildKit secret mount. Never give it a `VITE_` prefix.

Without that secret, extract `/usr/share/nginx/html/assets` from the
exact deployed web image and run the following with an authenticated CLI.

```sh
sentry sourcemaps upload trigpointinguk/platform-web ./assets --wait
```

A rebuild can generate different IDs. Check a fresh event after upload.
