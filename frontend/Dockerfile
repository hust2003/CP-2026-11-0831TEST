# ── ThermaNexus Frontend Dockerfile ────────────────────────────────
# Based on Node 22 Alpine, runs Next.js 16 dev server
# Target: frontend service (:3000)

FROM node:22-alpine AS base

# ── System dependencies ──────────────────────────────────────────
# libc6-compat: required by some native modules (e.g., ONNX Runtime Web)
RUN apk add --no-cache libc6-compat

# ── Working directory ────────────────────────────────────────────
WORKDIR /app

# ── Dependency layer (cached unless package.json / lockfile change)
# ──────────────────────────────────────────────────────────────
COPY package.json package-lock.json ./

# Install all dependencies (including devDependencies for dev mode)
RUN npm ci

# ── Copy source code ────────────────────────────────────────────
COPY . .

# ── Environment ─────────────────────────────────────────────────
ENV NEXT_PUBLIC_API_URL=http://localhost:8002 \
    NODE_ENV=development \
    NEXT_TELEMETRY_DISABLED=1

# ── Expose Next.js dev port ─────────────────────────────────────
EXPOSE 3000

# ── Health check ────────────────────────────────────────────────
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD wget --no-verbose --tries=1 --spider http://localhost:3000 || exit 1

# ── Start command ───────────────────────────────────────────────
CMD ["npm", "run", "dev"]
