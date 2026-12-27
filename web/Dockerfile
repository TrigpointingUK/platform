# Multi-stage build for React SPA with nginx

# Build stage
FROM node:24-alpine AS builder

WORKDIR /app

# Copy package files
COPY web/package.json web/package-lock.json* ./

# Install dependencies
RUN npm ci

# Copy requirements files for attribution generation
# These are needed by generate-attributions.mjs during prebuild
COPY requirements.txt requirements-dev.txt ./parent/

# Copy source code
COPY web/ .
# Keep the same relative path as the shared API and browser telemetry rules.
COPY res/sentry_bots.json /res/sentry_bots.json

# Build arguments for environment-specific builds
ARG VITE_ENVIRONMENT
ARG VITE_AUTH0_DOMAIN
ARG VITE_AUTH0_CLIENT_ID
ARG VITE_AUTH0_AUDIENCE
ARG VITE_API_BASE
ARG VITE_SENTRY_DSN
ARG VITE_SENTRY_RELEASE

# Set environment variables for build
ENV VITE_ENVIRONMENT=${VITE_ENVIRONMENT}
ENV VITE_AUTH0_DOMAIN=${VITE_AUTH0_DOMAIN}
ENV VITE_AUTH0_CLIENT_ID=${VITE_AUTH0_CLIENT_ID}
ENV VITE_AUTH0_AUDIENCE=${VITE_AUTH0_AUDIENCE}
ENV VITE_API_BASE=${VITE_API_BASE}

# Build the application
RUN npm run build
# Inject IDs into the actual assets even when uploads are done separately.
RUN --mount=type=secret,id=SENTRY_AUTH_TOKEN \
    if [ -n "$VITE_SENTRY_DSN" ]; then \
      node_modules/.bin/sentry sourcemaps inject dist && \
      if [ -s /run/secrets/SENTRY_AUTH_TOKEN ]; then \
        SENTRY_AUTH_TOKEN="$(cat /run/secrets/SENTRY_AUTH_TOKEN)" \
          node_modules/.bin/sentry sourcemaps upload trigpointinguk/platform-web dist; \
      fi; \
    fi

# Built files on their own, so CI can archive them before the image is published
FROM scratch AS dist
COPY --from=builder /app/dist /

# Production stage - nginx
FROM nginx:alpine

# Copy built assets from builder
COPY --from=builder /app/dist /usr/share/nginx/html

# Copy nginx configuration
COPY web/nginx.conf /etc/nginx/conf.d/default.conf

# Expose port 80
EXPOSE 80

# Health check
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD wget --no-verbose --tries=1 --spider http://localhost/ || exit 1

# Start nginx
CMD ["nginx", "-g", "daemon off;"]

