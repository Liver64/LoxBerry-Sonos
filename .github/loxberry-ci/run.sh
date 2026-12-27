#!/usr/bin/env bash
set -euo pipefail

container=loxberry-sonos-ci
logs="${RUNNER_TEMP:?}/loxberry-sonos-logs"
mkdir -p "$logs"
scratch=$(mktemp -d)
cleanup() {
    docker logs "$container" > "$logs/container.log" 2>&1 || true
    docker cp "$container:/opt/loxberry/log/system_tmpfs/plugininstall/." "$logs" 2>/dev/null || true
    docker rm --force "$container" >/dev/null 2>&1 || true
    rm -rf "$scratch"
}
trap cleanup EXIT

# Keep the original issue package for the parser comparison and start the
# update from the first released archive with corrected sudoers syntax.
curl --fail --silent --show-error --location --retry 3 \
    https://codeload.github.com/Liver64/LoxBerry-Sonos/zip/refs/tags/v7.2.2 \
    -o "$scratch/old.zip"
curl --fail --silent --show-error --location --retry 3 \
    https://codeload.github.com/Liver64/LoxBerry-Sonos/zip/refs/tags/v7.2.3 \
    -o "$scratch/baseline.zip"
git archive --format=zip --prefix=LoxBerry-Sonos-candidate/ HEAD > "$scratch/candidate.zip"

docker run --detach --name "$container" --privileged --cgroupns=private \
    --tmpfs /run --tmpfs /run/lock --hostname loxberry-ci loxberry-sonos-ci
timeout 60s bash -c 'until docker exec "$1" systemctl is-active --quiet apache2 2>/dev/null; do sleep 1; done' _ "$container"
# Trixie mounts /tmp as tmpfs. Docker's archive copy must use a regular directory.
docker exec "$container" mkdir -p /ci
docker cp "$scratch/." "$container:/ci/"
docker exec "$container" chmod 0755 /ci
docker cp .github/loxberry-ci/check.sh "$container:/ci/check-sonos.sh"

{
    printf '### Debian %s (%s) · LoxBerry %s\n\n' "$DEBIAN_VERSION" "$DEBIAN_CODENAME" "$LOXBERRY_VERSION"
    printf '| Prüfung | Ergebnis |\n| --- | --- |\n'
} >> "$GITHUB_STEP_SUMMARY"
set +e
docker exec "$container" bash /ci/check-sonos.sh "$DEBIAN_VERSION" | tee "$logs/test.log"
result=${PIPESTATUS[0]}
set -e
awk '/^\| /' "$logs/test.log" >> "$GITHUB_STEP_SUMMARY"
exit "$result"
