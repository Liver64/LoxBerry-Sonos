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

run_installer() {
    runuser -u loxberry -- sudo -n "$LBSSBIN/plugininstall.pl" "action=install" "file=$1" "pin=$pin"
}

install_plugin() {
    local package=$1 version=$2
    run_installer "$package" >&2
    jq -e --arg version "$version" \
        'any(.plugins[]; .folder == "sonos4lox" and .version == $version)' "$plugin_db" >/dev/null
    test -f "$LBPHTML/sonos4lox/Sonos.php"
}

check_sudo
sudo_version=$(dpkg-query -W -f='${Version}' sudo)
unzip -p /ci/old.zip '*/sudoers/sudoers' > /tmp/old-sonos-sudoers
if visudo -cf /tmp/old-sonos-sudoers; then
    old_status=akzeptiert
    test "$VERSION_ID" != 10
else
    old_status=abgelehnt
    test "$VERSION_ID" = 10
fi
printf '| sudo %s · Datei aus v7.2.2 | %s (wie erwartet) |\n' "$sudo_version" "$old_status"

baseline_version=$(package_version /ci/baseline.zip)
candidate_version=$(package_version /ci/candidate.zip)
# During development the version stays at the last release.
dpkg --compare-versions "$candidate_version" ge "$baseline_version"

# An installation keeps the timer of the online check stopped for about a minute.
# Copies of the old and the new timer go through the same pause during this test.
timer_copy() {
    unzip -p "$2" '*/systemd/sonos_check_on_state.timer' | tr -d '\r' \
        | sed "s/^Unit=.*/Unit=$1.service/" > "/etc/systemd/system/$1.timer"
    printf '[Service]\nType=oneshot\nExecStart=/bin/true\n' > "/etc/systemd/system/$1.service"
}
timer_copy ci-old /ci/baseline.zip
timer_copy ci-new /ci/candidate.zip
systemctl daemon-reload
systemctl start ci-old.timer ci-new.timer
install_plugin /ci/baseline.zip "$baseline_version"
timer_state() {
    systemctl show "$1" -p SubState,LastTriggerUSec,NextElapseUSecRealtime,NextElapseUSecMonotonic | tr '\n' ' '
    echo
}
echo "Before the pause, old timer: $(timer_state ci-old.timer)"
echo "Before the pause, new timer: $(timer_state ci-new.timer)"
systemctl stop ci-old.timer ci-new.timer
timers_stopped=$SECONDS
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

# LB_MINIMUM in plugin.cfg: an older LoxBerry must refuse the update and keep
# the installed version with its settings.
if [ "${3:-}" = unsupported ]; then
    checksums() { find "$LBPHTML/sonos4lox" -type f -exec sha256sum {} + | sort -k 2; }
    checksums > /tmp/sonos-files-before
    if run_installer /ci/candidate.zip > /tmp/sonos-rejected.log 2>&1; then
        echo 'The update was not refused.'
        exit 1
    fi
    if ! grep -qF 'Minimal required LoxBerry version is greater' /tmp/sonos-rejected.log; then
        cat /tmp/sonos-rejected.log
        exit 1
    fi
    printf '| Update auf %s | abgelehnt (wie erwartet) |\n' "$candidate_version"
    jq -e --arg version "$baseline_version" \
        'any(.plugins[]; .folder == "sonos4lox" and .version == $version)' "$plugin_db" >/dev/null
    checksums | diff /tmp/sonos-files-before -
    jq -S "$settings_filter" "$config" | diff -u /tmp/sonos-settings-before.json -
    check_sudo
    printf '| Installierte v7.2.3 und Einstellungen danach | unverändert |\n'
    exit 0
fi

# Earlier versions left copies of the config in a folder without a login.
public="$LBHOMEDIR/webfrontend/html/XL"
backup="$LBPDATA/sonos4lox_backup"
install -o loxberry -g loxberry -m 0644 "$config" "$public/s4lox_config.json"
mkdir -p "$public/sonos4lox_backup/config"
cp "$config" "$public/sonos4lox_backup/config/"
cp "$config" /tmp/sonos-public-copy.json
# An upgrade was aborted after LoxBerry had deleted the plugin folders: the TTS
# file and the voice are in its folder, the config and a changed text in /tmp.
aborted="$LBPDATA/sonos4lox_upgrade_aborted"
runuser -u loxberry -- mkdir -p "$aborted/data_tts/mp3" "$aborted/piper-voices" /tmp/aborted_upgrade/config/sonos4lox
runuser -u loxberry -- sh -c 'echo own > "$1/data_tts/mp3/own.mp3"; echo own > "$1/piper-voices/own.onnx"
    echo old > "$1/piper-voices/de_DE-thorsten-low.onnx.json"' _ "$aborted"
runuser -u loxberry -- mkdir /tmp/aborted_upgrade/templates
runuser -u loxberry -- sh -c '{ cat "$1/lang/t2s-text_de.ini"; echo "; own text"; } > /tmp/aborted_upgrade/templates/t2s-text_de.ini
    printf marker > /tmp/aborted_upgrade/PREUPGRADE_OK' _ "$LBPTEMPL/sonos4lox"
mv "$config" /tmp/aborted_upgrade/config/sonos4lox/
http_status() { curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1/$1"; }
test "$(http_status XL/s4lox_config.json)" = 200
install_plugin /ci/candidate.zip "$candidate_version"
test "$(http_status XL/s4lox_config.json)" = 404
test "$(http_status XL/sonos4lox_backup/config/s4lox_config.json)" = 404
cmp /tmp/sonos-public-copy.json "$backup/s4lox_config.json"
cmp /tmp/sonos-public-copy.json "$backup/uninstall/config/s4lox_config.json"
printf '| Öffentliche Kopien der Konfiguration verschoben | OK |\n'
grep -qx own "$LBPDATA/sonos4lox/tts/mp3/own.mp3"
grep -qx own "$LBPHTML/sonos4lox/VoiceEngines/piper-voices/own.onnx"
test ! -e "$aborted"
grep -qx '; own text' "$LBPTEMPL/sonos4lox/lang/t2s-text_de.ini"
jq -S "$settings_filter" "$config" | diff -u /tmp/sonos-settings-before.json -
test "$(stat -c %a /tmp/aborted_upgrade)" = 700
test ! -e /tmp/aborted_upgrade/PREUPGRADE_OK
printf '| Dateien eines abgebrochenen Updates zurückgeholt | OK |\n'
# While an upgrade runs, only the plugin user may read the config copy in /tmp.
# The upgrade removes that folder at the end, so run its first script alone.
preupgrade_home=$(runuser -u loxberry -- mktemp -d /tmp/sonos-preupgrade.XXXXXX)
runuser -u loxberry -- mkdir -p "$preupgrade_home/config/plugins/sonos4lox" "$preupgrade_home/data/plugins/sonos4lox"
runuser -u loxberry -- sh -c 'echo "{}" > "$1/config/plugins/sonos4lox/s4lox_config.json"' _ "$preupgrade_home"
unzip -p /ci/candidate.zip '*preupgrade.sh' > /tmp/sonos-preupgrade.sh
runuser -u loxberry -- sh /tmp/sonos-preupgrade.sh sonosci Sonos sonos4lox "$candidate_version" "$preupgrade_home" > /dev/null
test -f /tmp/sonosci_upgrade/config/sonos4lox/s4lox_config.json
test "$(stat -c '%U %a' /tmp/sonosci_upgrade)" = 'loxberry 700'
rm -rf /tmp/sonosci_upgrade /tmp/aborted_upgrade "$preupgrade_home"
printf '| Konfiguration während des Updates geschützt | OK |\n'
# The nightly cron job saves the config, the button on the page restores it.
config_action() { runuser -u loxberry -- perl "$LBPHTMLAUTH/sonos4lox/index.cgi" "action=$1" | tail -n 1; }
test "$(config_action saveconfig)" = true
cmp "$config" "$backup/s4lox_config.json"
# Opening the config adds missing defaults, so take the copy after saving.
cp "$config" /tmp/sonos-config-saved.json
test -z "$(find "$backup" ! -user loxberry -o -perm /077)"
test "$(http_status XL/s4lox_config.json)" = 404
runuser -u loxberry -- sh -c 'echo "{}" > "$1"' _ "$config"
test "$(config_action restoreconfig)" = true
cmp /tmp/sonos-config-saved.json "$config"
# A config without players must not replace a backup with players.
runuser -u loxberry -- sh -c 'echo "{\"player\":\"RINCON_1\"}" > "$1"' _ "$backup/s4lox_config.json"
test "$(config_action saveconfig)" = false
grep -q RINCON_1 "$backup/s4lox_config.json"
rm "$backup/s4lox_config.json"
printf '| Konfiguration geschützt gesichert und wiederhergestellt | OK |\n'
# The version may be unchanged, so compare a file that every change updates.
diff <(unzip -p /ci/candidate.zip '*/webfrontend/html/changelog.txt' | tr -d '\r') <(tr -d '\r' < "$LBPHTML/sonos4lox/changelog.txt")
check_sudo
printf '| sudo nach Plugin-Update auf %s | OK |\n' "$candidate_version"
php_version=$(php -r 'echo PHP_MAJOR_VERSION . "." . PHP_MINOR_VERSION;')
test -z "${2:-}" || test "$php_version" = "$2"
test -e "/etc/apache2/mods-enabled/php$php_version.load"
printf '| PHP-Version | %s |\n' "$php_version"
grep -F 'Postupgrade restore finished.' "$LBSLOG/plugininstall/Sonos.log"
runuser -u loxberry -- test -w "$config"
jq -S "$settings_filter" "$config" > /tmp/sonos-settings-after.json
diff -u /tmp/sonos-settings-before.json /tmp/sonos-settings-after.json
printf '| TTS- und Zeit-Einstellungen nach dem Update | unverändert |\n'

# Updateplayer.php runs on every start and upgrade. Use a fake player to check
# that it detects a subwoofer and surrounds, and keeps them if no player answers.
fake=$(mktemp -d)
echo bonded > "$fake/mode"
cat > "$fake/index.php" <<'PHP'
<?php
$mode = trim(file_get_contents(__DIR__ . '/mode'));
if ($_SERVER['REQUEST_URI'] === '/info') {
    header('Content-Type: application/json');
    echo '{"device":{"model":"S19","swGen":2,"capabilities":["AUDIO_CLIP"]},"householdId":"ci","groupId":"ci"}';
    return;
}
if ($_SERVER['REQUEST_URI'] === '/xml/device_description.xml') {
    header('Content-Type: text/xml');
    echo '<root><device><modelName>Sonos Arc</modelName></device></root>';
    return;
}
if ($mode === 'broken') {
    http_response_code(500);
    return;
}
$group = function ($room, $map) {
    return '<ZoneGroup ID="' . $room . '"><ZoneGroupMember UUID="R1" ZoneName="' . $room . '"'
        . ($map ? ' HTSatChanMapSet="' . $map . '"' : '') . '/></ZoneGroup>';
};
$map = $mode === 'bonded' ? 'R1:LF,RF;R2:LR;R3:RR;R4:SW' : '';
$state = '<ZoneGroupState><ZoneGroups>' . $group('Wohnzimmer', $map) . $group('Gästezimmer', $map)
    . $group('Bad', '') . '</ZoneGroups></ZoneGroupState>';
header('Content-Type: text/xml; charset="utf-8"');
echo '<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
    . '<u:GetZoneGroupStateResponse xmlns:u="urn:schemas-upnp-org:service:ZoneGroupTopology:1"><ZoneGroupState>'
    . htmlspecialchars($state) . '</ZoneGroupState></u:GetZoneGroupStateResponse></s:Body></s:Envelope>';
PHP
php -S 127.0.0.1:1400 "$fake/index.php" > "$fake/server.log" 2>&1 &
fake_player=$!
trap 'kill "$fake_player" 2>/dev/null || true' EXIT
timeout 10s bash -c 'until curl -fsS http://127.0.0.1:1400/info >/dev/null 2>&1; do sleep 0.2; done'

# The first player is marked as online but does not answer.
status_dir="$LBPDATA/sonos4lox/PlayerStatus"
mkdir -p "$status_dir"
touch "$status_dir"/s4lox_on_{aus,wohnzimmer,gaestezimmer,bad}.txt
chown -R loxberry:loxberry "$status_dir"
jq '.sonoszonen = ({aus: "127.0.0.2", wohnzimmer: "127.0.0.1", gaestezimmer: "127.0.0.1", bad: "127.0.0.1"}
    | map_values([., "R1", "ARC", "", "", "", "off", "S19", "NOSUB", "2", "NOSUR", "1", "", "SB", "false", "", ""]))' \
    "$config" > "$fake/config.json"
cp "$fake/config.json" "$config"

expect_equipment() {
    local label=$1 expected=$2 actual
    php -q "$LBPHTML/sonos4lox/src/Core/Runtime/Updateplayer.php" > "$fake/update.log" 2>&1 \
        || { cat "$fake/update.log"; return 1; }
    actual=$(jq -r '[.sonoszonen | .wohnzimmer, .gaestezimmer, .bad | .[8], .[10]] | join(" ")' "$config")
    if [ "$actual" != "$expected" ]; then
        cat "$fake/update.log" "$fake/server.log"
        printf 'expected: %s\nactual:   %s\n' "$expected" "$actual"
        return 1
    fi
    printf '| %s | OK |\n' "$label"
}
expect_equipment 'Subwoofer und Surround erkannt' 'SUB SUR SUB SUR NOSUB NOSUR'
echo broken > "$fake/mode"
expect_equipment 'Subwoofer und Surround ohne Antwort beibehalten' 'SUB SUR SUB SUR NOSUB NOSUR'
echo unbonded > "$fake/mode"
expect_equipment 'Entfernte Subwoofer und Surround erkannt' 'NOSUB NOSUR NOSUB NOSUR NOSUB NOSUR'

# Empty sections have to stay objects, and the settings page has to cope with a
# config in which an earlier version has already turned them into arrays.
cp "$config" "$fake/players.json"
jq '.LOXONE = {} | .sonoszonen = {}' "$fake/players.json" > "$config"
php -q "$LBPHTML/sonos4lox/src/Core/Runtime/Updateplayer.php" > "$fake/update.log" 2>&1
jq -e '.LOXONE == {} and .sonoszonen == {}' "$config" > /dev/null || { cat "$fake/update.log"; exit 1; }
jq '.LOXONE = [] | .sonoszonen = []' "$fake/players.json" > "$config"
test "$(config_action soundbars)" = '{}'
cp "$fake/players.json" "$config"
printf '| Leere Abschnitte der Konfiguration bleiben lesbar | OK |\n'

# The installer stops and starts the timer of the online check. It must keep
# checking afterwards: the first player does not answer and has to go offline.
timer=sonos_check_on_state.timer
last_check="$LBPLOG/sonos4lox/.checkstate.lock"
jq '.SYSTEM.checkonline = "true"' "$config" > "$fake/config.json"
cp "$fake/config.json" "$config"
fail_check() {
    systemctl status "$timer" sonos_check_on_state.service --no-pager --full || true
    journalctl -u sonos_check_on_state.service -u "$timer" -n 40 --no-pager || true
    ls -l --time-style=full-iso "$status_dir" "$last_check" || true
    exit 1
}
restart_timer() {
    systemctl daemon-reload
    systemctl enable --now "$timer"
    systemctl start sonos_check_on_state.service || fail_check
    systemctl stop "$timer" sonos_check_on_state.service
    systemctl daemon-reload
    systemctl enable --now "$timer"
}
restart_timer
for room in aus wohnzimmer; do
    runuser -u loxberry -- touch -d '5 minutes ago' "$status_dir/s4lox_on_$room.txt"
done
if ! timeout 90s bash -c 'while [ -e "$1/s4lox_on_aus.txt" ] || [ -z "$(find "$1/s4lox_on_wohnzimmer.txt" -mmin -2)" ]; do sleep 1; done' _ "$status_dir"; then
    fail_check
fi
printf '| Online-Prüfung läuft nach Neustart des Timers weiter | OK |\n'

# A timer that is active but never due: the cron job has to take over.
mkdir -p "/etc/systemd/system/$timer.d"
printf '[Timer]\nOnBootSec=\nOnCalendar=\nOnActiveSec=1d\n' > "/etc/systemd/system/$timer.d/stalled.conf"
systemctl daemon-reload
systemctl restart "$timer"
systemctl is-active --quiet "$timer"
runuser -u loxberry -- touch -d '10 minutes ago' "$last_check"
cron_job=$(grep -l CheckState.php "$LBHOMEDIR"/system/cron/cron.01min/*)
runuser -u loxberry -- timeout 5s bash "$cron_job" > /dev/null 2>&1 || true
timeout 15s bash -c 'until [ -n "$(find "$1" -mmin -1)" ]; do sleep 0.5; done' _ "$last_check" || fail_check
printf '| Cronjob ersetzt einen stehengebliebenen Timer | OK |\n'
rm -r "/etc/systemd/system/$timer.d"
systemctl disable --now "$timer"
systemctl daemon-reload

# Only the new timer has to run again, the old one is shown for comparison.
pause=$((timers_stopped + 65 - SECONDS))
[ "$pause" -le 0 ] || sleep "$pause"
systemctl daemon-reload
systemctl start ci-old.timer ci-new.timer
sleep 3
echo "After the pause, old timer: $(timer_state ci-old.timer)"
echo "After the pause, new timer: $(timer_state ci-new.timer)"
test -n "$(systemctl show ci-new.timer -p NextElapseUSecRealtime | cut -d= -f2)"
printf '| Timer der Online-Prüfung nach einer Minute Pause | OK |\n'
systemctl stop ci-old.timer ci-new.timer
rm /etc/systemd/system/ci-{old,new}.{timer,service}
systemctl daemon-reload
