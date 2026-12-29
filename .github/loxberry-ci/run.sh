#!/usr/bin/env bash
set -euo pipefail

container=loxberry-sonos-ci
logs="${RUNNER_TEMP:?}/loxberry-sonos-logs"
mkdir -p "$logs"
scratch=$(mktemp -d)
browser_tools=$(mktemp -d)
read -ra extra_browsers <<< "${EXTRA_BROWSERS:-}"
cleanup() {
    docker logs "$container" > "$logs/container.log" 2>&1 || true
    docker cp "$container:/opt/loxberry/log/system_tmpfs/plugininstall/." "$logs" 2>/dev/null || true
    docker rm --force "$container" "${extra_browsers[@]/#/$container-}" >/dev/null 2>&1 || true
    rm -rf "$scratch" "$browser_tools"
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

# Usage: start_container <name> <port> <image>
start_container() {
    docker run --detach --name "$1" --privileged --cgroupns=private --publish "127.0.0.1:$2:80" \
        --tmpfs /run --tmpfs /run/lock --hostname loxberry-ci "$3" \
        && timeout 60s bash -c 'until docker exec "$1" systemctl is-active --quiet apache2 2>/dev/null; do sleep 1; done' _ "$1"
}

# Fetch the additional browsers while the plugin is being checked.
npm install --prefix "$browser_tools" --no-save --no-audit --no-fund playwright-core@1.66.1
if [ "${#extra_browsers[@]}" -gt 0 ]; then
    node "$browser_tools/node_modules/playwright-core/cli.js" install --with-deps "${extra_browsers[@]}" \
        > "$logs/browser-install.log" 2>&1 &
    browser_install=$!
fi

start_container "$container" 8080 loxberry-sonos-ci
# Trixie mounts /tmp as tmpfs. Docker's archive copy must use a regular directory.
docker exec "$container" mkdir -p /ci
docker cp "$scratch/." "$container:/ci/"
docker exec "$container" chmod 0755 /ci
docker cp .github/loxberry-ci/check.sh "$container:/ci/check-sonos.sh"
docker cp .github/loxberry-ci/fake_sonos.py "$container:/ci/fake_sonos.py"
docker cp .github/loxberry-ci/check-actions.py "$container:/ci/check-actions.py"
docker cp .github/loxberry-ci/seed-ui.sh "$container:/ci/seed-ui.sh"
docker cp .github/loxberry-ci/check-uninstall.sh "$container:/ci/check-uninstall.sh"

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

# Send the URL commands of the plugin to simulated players.
docker exec "$container" bash -c 'set -a; source /etc/environment; exec python3 -u /ci/check-actions.py' 2>&1 \
    | tee -a "$logs/test.log"
actions_result=${PIPESTATUS[0]}
docker cp "$container:/opt/loxberry/log/plugins/sonos4lox/sonos.log" "$logs/plugin-actions.log" 2>/dev/null

# Usage: ui_test <browser> <port>
ui_test() {
    mkdir -p "$logs/screenshots/$1"
    node "$browser_tools/ui-test.mjs" "http://127.0.0.1:$2" "$logs/screenshots/$1" "$1"
}

# The test saves settings, so every additional browser gets its own copy of the
# prepared LoxBerry. A copy does not include the memory file system of the plugin.
# Usage: ui_test_in_copy <browser> <port>
ui_test_in_copy() {
    local copy="$container-$1" copy_result
    start_container "$copy" "$2" loxberry-sonos-ci-prepared \
        && docker exec --interactive "$copy" tar -C /dev/shm -xpf - < "$browser_tools/shm.tar" \
        && ui_test "$1" "$2"
    copy_result=$?
    docker cp "$copy:/var/log/apache2/error.log" "$logs/apache-error-$1.log" 2>/dev/null
    return "$copy_result"
}

# Open the installed pages in the browsers, also after a failed check.
UI_PASSWORD=$(openssl rand -hex 16)
export UI_PASSWORD
cp .github/loxberry-ci/ui-test.mjs "$browser_tools/"
docker exec --env UI_PASSWORD "$container" bash /ci/seed-ui.sh 2>&1 | tee -a "$logs/test.log"
ui_result=${PIPESTATUS[0]}
if [ "$ui_result" -eq 0 ]; then
    copies=()
    if [ "${#extra_browsers[@]}" -gt 0 ]; then
        if wait "$browser_install" \
            && docker commit "$container" loxberry-sonos-ci-prepared \
            && docker exec "$container" tar -C /dev/shm -cf - . > "$browser_tools/shm.tar"; then
            port=8081
            for browser in "${extra_browsers[@]}"; do
                ui_test_in_copy "$browser" "$port" > "$logs/test-$browser.log" 2>&1 &
                copies+=("$!")
                port=$((port + 1))
            done
        else
            tail -n 30 "$logs/browser-install.log"
            printf '| Weitere Browser vorbereiten | FEHLER |\n' | tee -a "$logs/test.log"
            ui_result=1
        fi
    fi
    ui_test chrome 8080 2>&1 | tee -a "$logs/test.log"
    [ "${PIPESTATUS[0]}" -eq 0 ] || ui_result=1
    for index in "${!copies[@]}"; do
        if ! wait "${copies[$index]}"; then
            ui_result=1
            printf '| %s: Browser-Test | FEHLER |\n' "${extra_browsers[$index]}" >> "$logs/test-${extra_browsers[$index]}.log"
        fi
        tee -a "$logs/test.log" < "$logs/test-${extra_browsers[$index]}.log"
    done
fi
docker cp "$container:/var/log/apache2/error.log" "$logs/apache-error.log" 2>/dev/null
docker cp "$container:/opt/loxberry/log/plugins/sonos4lox/sonos.log" "$logs/plugin-ui.log" 2>/dev/null
docker exec "$container" bash /ci/check-uninstall.sh 2>&1 | tee -a "$logs/test.log"
[ "${PIPESTATUS[0]}" -eq 0 ] || ui_result=1
set -e
[ "$result" -ne 0 ] || result=$actions_result
[ "$result" -ne 0 ] || result=$ui_result
awk '/^\| /' "$logs/test.log" >> "$GITHUB_STEP_SUMMARY"
exit "$result"
