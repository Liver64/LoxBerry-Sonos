#!/usr/bin/env bash
# Uninstall the plugin: the config backup has to stay, but not in a public folder.
set -euo pipefail
export LC_ALL=C
set -a
source /etc/environment
set +a

config="$LBPCONFIG/sonos4lox/s4lox_config.json"
backup="$LBPDATA/sonos4lox_backup"
cp "$config" /tmp/sonos-config-before-uninstall.json
runuser -u loxberry -- perl "$LBPHTMLAUTH/sonos4lox/index.cgi" action=saveconfig > /dev/null
pid=$(jq -r '.plugins | to_entries[] | select(.value.folder == "sonos4lox") | .key' "$LBSDATA/plugindatabase.json")
runuser -u loxberry -- sudo -n "$LBSSBIN/plugininstall.pl" action=uninstall "pid=$pid" pin=SonosCI1 > /tmp/sonos-uninstall.log 2>&1 \
    || { tail -n 40 /tmp/sonos-uninstall.log; exit 1; }
test ! -e "$LBPDATA/sonos4lox"
cmp /tmp/sonos-config-before-uninstall.json "$backup/s4lox_config.json"
cmp /tmp/sonos-config-before-uninstall.json "$backup/config/s4lox_config.json"
test "$(stat -c '%U %a' "$backup")" = 'loxberry 700'
test -z "$(find "$backup" ! -user loxberry -o -perm /077)"
test -z "$(find "$LBHOMEDIR/webfrontend" -name 's4lox_config.json*' -o -name sonos4lox_backup)"
printf '| Sicherung nach dem Deinstallieren geschützt vorhanden | OK |\n'
