#!/usr/bin/env bash
# Sample players for the browser test: one soundbar with a subwoofer and
# surrounds, one soundbar without them and one ordinary player, which is always
# outside its active hours. The login password comes from run.sh.
set -euo pipefail
set -a
source /etc/environment
set +a

printf '%s\n' "$UI_PASSWORD" | htpasswd -ic "$LBSCONFIG/htusers.dat" loxberry
chown loxberry:loxberry "$LBSCONFIG/htusers.dat"

config="$LBPCONFIG/sonos4lox/s4lox_config.json"
seeded=$(mktemp)
jq --arg path "$LBPDATA/sonos4lox" '
    def soundbar: {tvmonspeech: "false", usesb: "true", tvvol: "15", tvtreble: "0", tvbass: "0",
        tvmonsurr: "false", tvsurrlevel: "0", tvsublevel: "0", fromtime: "", tvmonnight: "false",
        tvmonnightsub: "false", tvsubnight: "false", tvmonnightsublevel: "0", tvgrpstop: []};
    .sonoszonen = {
        wohnzimmer: ["127.0.0.1", "RINCON_1", "ARC", "20", "20", "60", "off", "S19", "SUB", "2", "SUR", "1", "", "SB", soundbar, "", ""],
        schlafzimmer: ["127.0.0.1", "RINCON_2", "BEAM", "20", "20", "60", "off", "S31", "NOSUB", "2", "NOSUR", "1", "", "SB", soundbar, "", ""],
        bad: ["127.0.0.1", "RINCON_3", "ONE", "20", "20", "60", "off", "S18", "NOSUB", "2", "NOSUR", "1", "", "NOSB", "false", "00:00", "00:00"]
    }
    | .SYSTEM.path = $path
    | .VARIOUS.tvmon = "true"
    | .TTS += {t2s_engine: "9012", messageLang: "de_DE", voice: "thorsten", t2son: "true"}
    | .RADIO.radio = {"1": "Rock'"'n'"'Roll <1>,http://127.0.0.1/a?b=1&amp=2,http://127.0.0.1/\"c\".png"}
    | .MP3.file_gong = "2_Airport_gong.mp3"
    | .LOXONE.LoxDaten = "false"' "$config" > "$seeded"
cat "$seeded" > "$config"

# Two audio profiles, so that they can be deleted.
profiles="$LBPCONFIG/sonos4lox/s4lox_vol_profiles.json"
jq -n '
    def player: [{Volume: "20", Bass: "0", Treble: "0", Loudness: "true", Subwoofer: "na",
        Subwoofer_level: "", Surround: "na", Master: "false", Member: "false"}];
    [{Name: "standard"}, {Name: "abend"}]
    | map(.Player = {wohnzimmer: player, schlafzimmer: player, bad: player})' > "$profiles"
chown loxberry:loxberry "$profiles"

# The Testing page is only available with the plugin log level Debug.
plugin_db="$LBSDATA/plugindatabase.json"
debug_db=$(mktemp)
jq '(.plugins[] | select(.folder == "sonos4lox") | .loglevel) = "7"' "$plugin_db" > "$debug_db"
cat "$debug_db" > "$plugin_db"
