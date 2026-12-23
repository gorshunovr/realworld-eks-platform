FROM --platform=$BUILDPLATFORM docker.io/library/node:24-alpine@sha256:deb5d6677935319519001805859a80efb24b45a7e9e291f574809f3b938eba6f AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY . .
RUN npm run build
ARG VERSION=dev
RUN printf '{"version":"%s"}\n' "$VERSION" > dist/angular-conduit/browser/version.json

FROM docker.io/nginxinc/nginx-unprivileged:mainline-alpine-slim@sha256:a8cb0f33d51fa107c96fd2bd3a71aaf564ec131e9d2bdf8700944f0ed8b170d7
# The base image can lag behind Alpine's security fixes.
USER root
RUN apk --no-cache upgrade
COPY nginx/default.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist/angular-conduit/browser /usr/share/nginx/html
# Skip the image's entrypoint scripts: they try to edit the configuration,
# which is read-only here. nginx writes only to /tmp.
ENTRYPOINT ["nginx", "-g", "daemon off;"]
USER 101
EXPOSE 8080
