# ==============================================================================
# ATC Vision — Frontend Dockerfile (Multi-Stage Build)
# ==============================================================================

# Stage 1: Build static assets
FROM node:22-alpine AS builder

WORKDIR /app

# Install dependencies with lockfile cache
COPY package.json package-lock.json ./
RUN npm ci

# Copy source code and build
COPY . .

ARG VITE_APP_VERSION=1.1.0
ARG BUILD_COMMIT=local
ARG BUILD_DATE=
ENV VITE_APP_VERSION=$VITE_APP_VERSION \
    VITE_BUILD_COMMIT=$BUILD_COMMIT \
    VITE_BUILD_DATE=$BUILD_DATE

RUN npm run build

# Stage 2: Serve with lightweight Nginx
FROM nginx:1.27-alpine AS runner

# Ensure Nginx serves .mjs as application/javascript in mime.types
RUN sed -i 's/application\/javascript\s*js;/application\/javascript js mjs;/g' /etc/nginx/mime.types 2>/dev/null || true

# Remove default nginx configs
RUN rm -rf /etc/nginx/conf.d/* /usr/share/nginx/html/*

# Copy custom Nginx configuration
COPY security_headers.conf /etc/nginx/security_headers.conf
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Copy compiled assets from builder
COPY --from=builder /app/dist /usr/share/nginx/html

# Expose internal port 8080 (Docker Compose maps this to 8085 on the host)
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD wget --quiet --tries=1 --spider http://127.0.0.1:8080/healthz || exit 1

CMD ["nginx", "-g", "daemon off;"]
