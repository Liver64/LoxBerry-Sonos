#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
set -a
source /etc/environment
set +a
source /etc/os-release
test "$VERSION_ID" = "$1"

pin=SonosCI1
plugin_db="$LBSDATA/plugindatabase.json"
config="$LBPCONFIG/sonos4lox/s4lox_config.json"

check_sudo() {
    # LoxBerry writes plugin drop-ins with mode 0644. Check the same syntax
    # the runtime sudo invocation uses without requiring visudo's 0440 mode.
    visudo -cf /etc/sudoers
    runuser -u loxberry -- sudo -n /bin/date >/dev/null
}

package_version() {
    unzip -p "$1" '*/plugin.cfg' | awk -F= '/^VERSION=/ { sub(/\r$/, "", $2); print $2 }'
}

install_plugin() {
    local package=$1 version=$2
    runuser -u loxberry -- sudo -n "$LBSSBIN/plugininstall.pl" "action=install" \
        "file=$package" "pin=$pin" >&2
    jq -e --arg version "$version" \
        'any(.plugins[]; .folder == "sonos4lox" and .version == $version)' "$plugin_db" >/dev/null
    test -f "$LBPHTML/sonos4lox/Sonos.php"
}

check_sudo
sudo_version=$(dpkg-query -W -f='${Version}' sudo)
unzip -p /tmp/old.zip '*/sudoers/sudoers' > /tmp/old-sonos-sudoers
if visudo -cf /tmp/old-sonos-sudoers; then
    old_status=akzeptiert
    test "$VERSION_ID" != 10
else
    old_status=abgelehnt
    test "$VERSION_ID" = 10
fi
printf '| sudo %s · Datei aus v7.2.2 | %s (wie erwartet) |\n' "$sudo_version" "$old_status"

baseline_version=$(package_version /tmp/baseline.zip)
candidate_version=$(package_version /tmp/candidate.zip)
dpkg --compare-versions "$candidate_version" gt "$baseline_version"
install_plugin /tmp/baseline.zip "$baseline_version"
test -s /etc/sudoers.d/Sonos
check_sudo
printf '| sudo nach Installation von v7.2.3 | OK |\n'

# Seed user settings after the initial install. Select the same fields after
# upgrading so migrations may add defaults without changing user values.
install -o loxberry -g loxberry -m 0640 /dev/stdin "$config" <<'JSON'
{
  "sonoszonen": {},
  "TTS": { "language": "de-DE", "presence": "false", "rampto": "SLEEP_TIMER_RAMP_TYPE" },
  "VARIOUS": { "tvmon": "false", "starttime": "07:15", "endtime": "21:45" }
}
JSON
settings_filter='{ TTS: (.TTS | {language, presence, rampto}), VARIOUS: (.VARIOUS | {tvmon, starttime, endtime}) }'
jq -S "$settings_filter" "$config" > /tmp/sonos-settings-before.json

install_plugin /tmp/candidate.zip "$candidate_version"
check_sudo
printf '| sudo nach Plugin-Update auf %s | OK |\n' "$candidate_version"
grep -F 'Postupgrade restore finished.' "$LBSLOG/plugininstall/Sonos.log"
runuser -u loxberry -- test -w "$config"
jq -S "$settings_filter" "$config" > /tmp/sonos-settings-after.json
diff -u /tmp/sonos-settings-before.json /tmp/sonos-settings-after.json
printf '| TTS- und Zeit-Einstellungen nach dem Update | unverändert |\n'
