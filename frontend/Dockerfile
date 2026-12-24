# Stage 1 builds the app and needs Node and hundreds of packages.
# It always runs on this computer's own processor type: its output is the same
# for every type, and emulating another one is slow.
FROM --platform=$BUILDPLATFORM node:26-alpine AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npx ng build

# Stage 2 is what we ship: only the built files and a small web server that
# does not run as root.
FROM nginxinc/nginx-unprivileged:alpine
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /src/dist/frontend/browser /usr/share/nginx/html
