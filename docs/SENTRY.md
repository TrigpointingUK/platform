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
masked replays for errors only. It skips initialization on Android and
Auth0 callback loads. Both SDKs restrict request data and use explicit
Sentry logs. Keep personal data and credentials out of exception messages
and log arguments.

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
