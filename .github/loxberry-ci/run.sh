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

docker run --detach --name "$container" --privileged --cgroupns=private --publish 127.0.0.1:8080:80 \
    --tmpfs /run --tmpfs /run/lock --hostname loxberry-ci loxberry-sonos-ci
timeout 60s bash -c 'until docker exec "$1" systemctl is-active --quiet apache2 2>/dev/null; do sleep 1; done' _ "$container"
# Trixie mounts /tmp as tmpfs. Docker's archive copy must use a regular directory.
docker exec "$container" mkdir -p /ci
docker cp "$scratch/." "$container:/ci/"
docker exec "$container" chmod 0755 /ci
docker cp .github/loxberry-ci/check.sh "$container:/ci/check-sonos.sh"
docker cp .github/loxberry-ci/seed-ui.sh "$container:/ci/seed-ui.sh"

minimum=$(sed -n 's/^LB_MINIMUM=\([0-9.]*\).*/\1/p' plugin.cfg)
support=supported
if dpkg --compare-versions "$LOXBERRY_VERSION" lt "$minimum"; then
    support=unsupported
fi

{
    printf '### Debian %s (%s) · LoxBerry %s\n\n' "$DEBIAN_VERSION" "$DEBIAN_CODENAME" "$LOXBERRY_VERSION"
    printf '| Prüfung | Ergebnis |\n| --- | --- |\n'
} >> "$GITHUB_STEP_SUMMARY"
set +e
docker exec "$container" bash /ci/check-sonos.sh "$DEBIAN_VERSION" "${PHP_VERSION:-}" "$support" | tee "$logs/test.log"
result=${PIPESTATUS[0]}
if [ "$support" = unsupported ]; then
    awk '/^\| /' "$logs/test.log" >> "$GITHUB_STEP_SUMMARY"
    exit "$result"
fi

# Open the installed pages in the Chrome of the runner, also after a failed check.
mkdir -p "$logs/screenshots"
UI_PASSWORD=$(openssl rand -hex 16)
export UI_PASSWORD
{
    docker exec --env UI_PASSWORD "$container" bash /ci/seed-ui.sh \
        && cp .github/loxberry-ci/ui-test.mjs "$scratch/" \
        && npm install --prefix "$scratch" --no-save --no-audit --no-fund playwright-core@1.66.1 \
        && node "$scratch/ui-test.mjs" http://127.0.0.1:8080 "$logs/screenshots"
} 2>&1 | tee -a "$logs/test.log"
ui_result=${PIPESTATUS[0]}
docker cp "$container:/var/log/apache2/error.log" "$logs/apache-error.log" 2>/dev/null
docker cp "$container:/opt/loxberry/log/plugins/sonos4lox/sonos.log" "$logs/plugin-ui.log" 2>/dev/null
set -e
[ "$result" -ne 0 ] || result=$ui_result
awk '/^\| /' "$logs/test.log" >> "$GITHUB_STEP_SUMMARY"
exit "$result"
