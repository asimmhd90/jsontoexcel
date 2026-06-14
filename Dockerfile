FROM oven/bun:latest

# Set working directory
WORKDIR /app

# Copy package.json and lockfile
COPY package.json bun.lockb ./

# Install dependencies
RUN bun install --frozen-lockfile --production

# Copy source code
COPY . .

# Ensure non-root user for security
USER bun

# The default entrypoint is bun
ENTRYPOINT ["bun", "run", "src/index.ts"]

# Default CMD (can be overridden in K8s Deployment)
CMD ["--help"]
