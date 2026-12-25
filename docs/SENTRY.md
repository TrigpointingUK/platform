# Sentry monitoring

The React app reports to `trigpointinguk/platform-web` and FastAPI reports to
`trigpointinguk/platform-api`. Each SDK stays inactive without its DSN.
The API keeps its existing OpenTelemetry pipeline.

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

Development samples all traces. Other environments sample 10% of new traces.
The web app propagates trace headers to the configured API and buffers
replays for errors only. Page text and media are visible. Form values
stay masked, and rich text drafts, chat messages and private account details
are blocked. Mark new private UI sections with `data-sentry-block`.
The browser skips initialization on Android and Auth0 callback loads.
Both SDKs restrict request data and use explicit Sentry logs. Keep personal data and credentials out of exception messages
and log arguments.

## Canvas recording

The web app uses `Sentry.replayCanvasIntegration()` to capture canvas content
such as Leaflet heatmaps and animated maps in error replays. Sentry cannot
mask individual pixels. Wrap any canvas that displays private data in a
`data-sentry-block` container and verify the recording before release.
See [Sentry's canvas recording guide](https://docs.sentry.io/platforms/javascript/session-replay/#canvas-recording)
for WebGL performance considerations.

## Member identity

After sign-in, the browser matches the current Auth0 subject against
`/v1/users/me` before setting Sentry's user. FastAPI uses the member
resolved by its authentication dependencies for the current request.
Both use the numeric TrigpointingUK ID and username. A username containing
`@` or `|` is omitted to avoid sending email addresses or provider IDs.
Automatic user collection stays off. Unauthenticated traffic and activity
before the member lookup completes can appear anonymous.

After Auth0 consumes a successful web callback, the app removes callback
parameters and reloads once so monitoring starts in a clean document.
Replay buffers are discarded when accounts change or sign out. A full
page reload starts a separate recording. Existing replays retain their
original identity.

## Metrics

In Sentry Explore, select Metrics, the appropriate project and environment.
Counters record application activity independently of trace sampling.

| Project | Metric | Measurement |
| --- | --- | --- |
| Web | `trigpointing.page_views` | Initial page and each pathname change, grouped by route template |
| API | `trigpointing.trigs.searched` | Successful trig listing, location, unified and trig-specific search requests, including pagination |
| API | `trigpointing.logs.submitted` | New published logs and published drafts, excluding duplicate retries |
| API | `trigpointing.photos.uploaded` | Photos saved after both the file and thumbnail uploads succeed |
| API | `http.server.request.duration` | Milliseconds to response headers, grouped by route name and status, excluding health checks |
| API | `db.query.duration` | Milliseconds per successful SQLAlchemy cursor execution, including health-check queries |

Search counts measure requests, so a single search interaction can contribute
multiple requests. Metric labels exclude search strings, URL parameters,
record IDs and SQL.

## CPU profiles

Both SDKs use the trace lifecycle. Every process or browser session is
eligible, and profiling runs during sampled root spans. The Python SDK
decides eligibility once per process. A low session rate could exclude
the single API task for its entire lifetime. Existing OpenTelemetry and
Pyroscope exports continue independently.

Browser profiling requires a browser supporting the JS Self-Profiling API
and the `Document-Policy: js-profiling` response header. Vite and Nginx
set the header on the app HTML. Verify both the root and deep links after
changes to the reverse proxy. Very short requests may have no CPU samples.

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
