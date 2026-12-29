#!/usr/bin/env python3
"""Call the URL commands of the installed plugin with simulated Sonos players.

Every case sends one request and compares the commands the players received, the
output and the warnings in the plugin log. Covered so far: playback, volume,
sound and group commands of ActionRouter.php. New commands of these sections and
new URL parameters are reported until they are added here or in the router.
"""
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

from fake_sonos import House

HTML = Path(os.environ['LBPHTML'], 'sonos4lox')
CONFIG = Path(os.environ['LBPCONFIG'], 'sonos4lox', 's4lox_config.json')
DATA = Path(os.environ['LBPDATA'], 'sonos4lox')
LOG = Path(os.environ['LBPLOG'], 'sonos4lox', 'sonos.log')
PLUGIN_DB = Path(os.environ['LBSDATA'], 'plugindatabase.json')
APACHE_LOG = Path(os.environ.get('APACHE_LOG', '/var/log/apache2/error.log'))
URL = os.environ.get('SONOS_URL', 'http://127.0.0.1/plugins/sonos4lox/index.php')

house = House()
house.add('wohnzimmer', '127.0.0.1', 'RINCON_00000000000101400', 'RINCON_00000000000901400:SW')
house.add('kueche', '127.0.0.2', 'RINCON_00000000000201400')
house.add('bad', '127.0.0.3', 'RINCON_00000000000301400')
house.add('gesperrt', '127.0.0.4', 'RINCON_00000000000401400')
UUID = {player.name: player.uuid for player in house.players}
QUEUE = {name: f'x-rincon-queue:{uuid}#0' for name, uuid in UUID.items()}
JOIN = {name: f'x-rincon:{uuid}' for name, uuid in UUID.items()}

# IP, UUID, model, volume for announcements, for Sonos and maximum volume, ...,
# start and end of the active hours. The last one does not answer at all.
ZONES = {
    'wohnzimmer': ['127.0.0.1', UUID['wohnzimmer'], 'ARC', '25', '20', '60', 'off', 'S19', 'SUB', '2', 'NOSUR', '1',
                   '', 'SB', 'false', '', ''],
    'kueche': ['127.0.0.2', UUID['kueche'], 'ONE', '25', '15', '50', 'off', 'S18', 'NOSUB', '2', 'NOSUR', '1',
               '', 'NOSB', 'false', '', ''],
    'bad': ['127.0.0.3', UUID['bad'], 'ONE', '25', '18', '40', 'off', 'S18', 'NOSUB', '2', 'NOSUR', '1',
            '', 'NOSB', 'false', '', ''],
    'gesperrt': ['127.0.0.4', UUID['gesperrt'], 'ONE', '25', '18', '40', 'off', 'S18', 'NOSUB', '2', 'NOSUR', '1',
                 '', 'NOSB', 'false', '00:00', '00:00'],
    'aus': ['127.0.0.5', 'RINCON_00000000000501400', 'ONE', '25', '18', '40', 'off', 'S18', 'NOSUB', '2', 'NOSUR', '1',
            '', 'NOSB', 'false', '', ''],
}

PLAYING = {'state': 'PLAYING'}
PAUSED = {'state': 'PAUSED_PLAYBACK'}
EMPTY = {'tracks': 0}
RADIO = {'uri': 'x-sonosapi-stream:s1'}
TV = {'wohnzimmer': {'uri': f'x-sonos-htastream:{UUID["wohnzimmer"]}:spdif', 'state': 'PLAYING'}}
# The kitchen plays, the bathroom is a member of its group.
GROUP = {'kueche': {'state': 'PLAYING', 'track': 2}, 'bad': {'uri': JOIN['kueche']}}

CASES = []


def case(action, title, query='', calls=(), state=None, warn=None, output=None, config=None, rejected=False,
         zone='kueche', faults=False, min_seconds=0):
    """Add a test case.

    calls:    commands that change something, in this order
    warn:     text of the only expected warning or error in the log
    rejected: a wrong value, which must cause a warning and no command
    faults:   the player rejects a command in this case
    """
    CASES.append({'action': action, 'title': title, 'query': query, 'calls': list(calls), 'state': state or {},
                  'warn': warn, 'output': output, 'config': config, 'rejected': rejected, 'zone': zone,
                  'faults': faults, 'min_seconds': min_seconds})


# --- playback ---------------------------------------------------------------
case('play', 'Titel ist gestoppt', calls=['kueche Play'])
case('play', 'Titel ist pausiert', calls=['kueche Play'], state={'kueche': PAUSED})
case('play', 'Titel läuft bereits', state={'kueche': PLAYING})
case('play', 'Radio', calls=['kueche Play'], state={'kueche': RADIO})
case('play', 'leere Warteschlange', state={'kueche': EMPTY}, warn='Current Queue is empty')
case('play', 'Gruppenmitglied steuert die Gruppe', zone='bad', calls=['kueche Play'],
     state={'kueche': PAUSED, 'bad': {'uri': JOIN['kueche']}})
case('play', 'Player lehnt ab', calls=['kueche Play'], state={'kueche': {'fail': {'Play': 701}}},
     warn='Play skipped', faults=True)
for mode in ('NORMAL', 'REPEAT_ALL', 'REPEAT_ONE', 'SHUFFLE_NOREPEAT', 'SHUFFLE', 'SHUFFLE_REPEAT_ONE'):
    case('play', f'playmode {mode}', f'playmode={mode.lower()}',
         calls=[f'kueche SetAVTransportURI {QUEUE["kueche"]}', f'kueche SetPlayMode {mode}', 'kueche Play'])
case('play', 'playmode unbekannt', 'playmode=laut', calls=['kueche Play'], warn='Incorrect PlayMode')
for minutes, duration in (('5', '00:05:00'), ('30', '00:30:00'), ('90', '01:30:00'), ('120', '02:00:00')):
    case('play', f'timer {minutes}', f'timer={minutes}', calls=[f'kueche ConfigureSleepTimer {duration}', 'kueche Play'])
for minutes in ('0', '121', 'abc'):
    case('play', f'timer {minutes}', f'timer={minutes}', calls=['kueche Play'], warn='entered time is not correct')
case('play', 'timer beim Gruppenmitglied', 'timer=30', zone='bad', state=GROUP,
     calls=['kueche ConfigureSleepTimer 00:30:00'])
case('play', 'wait 1', 'wait=1', calls=['kueche Play'], min_seconds=1)
case('play', 'wait 0', 'wait=0', calls=['kueche Play'], warn='entered delay is not correct')

case('stop', 'laufende Wiedergabe', calls=['kueche Stop'], state={'kueche': PLAYING})
case('stop', 'Gruppenmitglied steuert die Gruppe', zone='bad', calls=['kueche Stop'], state=GROUP)
case('stop', 'Player lehnt Stop ab', calls=['kueche Stop', 'kueche Pause'], faults=True,
     state={'kueche': {'state': 'PLAYING', 'fail': {'Stop': 701}}}, warn='trying Pause instead')
case('stop', 'Player lehnt Stop und Pause ab', calls=['kueche Stop', 'kueche Pause'], faults=True,
     state={'kueche': {'fail': {'Stop': 701}}}, warn='ignored|trying Pause instead')

case('pause', 'laufende Wiedergabe', calls=['kueche Pause'], state={'kueche': PLAYING})
case('pause', 'Gruppenmitglied steuert die Gruppe', zone='bad', calls=['kueche Pause'], state=GROUP)
case('pause', 'bereits gestoppt', calls=['kueche Pause', 'kueche Stop'], faults=True, warn='trying Stop instead')
case('pause', 'Player lehnt Pause und Stop ab', calls=['kueche Pause', 'kueche Stop'], faults=True,
     state={'kueche': {'fail': {'Stop': 701}}}, warn='ignored|trying Stop instead')

case('toggle', 'laufende Wiedergabe', calls=['kueche Pause'], state={'kueche': PLAYING})
case('toggle', 'pausiert', calls=['kueche Play'], state={'kueche': PAUSED})
case('toggle', 'Gruppenmitglied steuert die Gruppe', zone='bad', calls=['kueche Pause'], state=GROUP)
case('toggle', 'leere Warteschlange', calls=['kueche Play'], state={'kueche': EMPTY}, faults=True,
     warn='Toggle skipped')

case('next', 'laufende Wiedergabe', calls=['kueche Next'], state={'kueche': PLAYING})
case('next', 'pausiert', calls=['kueche Next', 'kueche Play'], state={'kueche': PAUSED})
case('next', 'letzter Titel', state={'kueche': {'state': 'PLAYING', 'track': 3}})
case('next', 'leere Warteschlange', state={'kueche': EMPTY})
case('next', 'Gruppenmitglied steuert die Gruppe', zone='bad', calls=['kueche Next'], state=GROUP)

case('previous', 'zweiter Titel', calls=['kueche Previous'], state={'kueche': {'state': 'PLAYING', 'track': 2}})
case('previous', 'erster Titel', state={'kueche': PLAYING})
case('previous', 'leere Warteschlange', state={'kueche': EMPTY})
case('previous', 'Gruppenmitglied steuert die Gruppe', zone='bad', calls=['kueche Previous'], state=GROUP)

case('rewind', 'laufende Wiedergabe', calls=['kueche Seek REL_TIME 00:00:00'], state={'kueche': PLAYING})
case('rewind', 'Gruppenmitglied steuert die Gruppe', zone='bad', calls=['kueche Seek REL_TIME 00:00:00'], state=GROUP)

for setting, ramp in (('auto', 'AUTOPLAY'), ('sleep', 'SLEEP_TIMER'), ('alarm', 'ALARM')):
    case('playqueue', f'leise, Einstellung {setting}', config={'TTS': {'rampto': setting}},
         calls=[f'kueche SetAVTransportURI {QUEUE["kueche"]}', f'kueche RampToVolume {ramp}_RAMP_TYPE 15', 'kueche Play'])
case('playqueue', 'leise, keine Einstellung', config={'TTS': {'rampto': ''}},
     calls=[f'kueche SetAVTransportURI {QUEUE["kueche"]}', 'kueche RampToVolume AUTOPLAY_RAMP_TYPE 15', 'kueche Play'])
case('playqueue', 'leise mit volume', 'volume=30',
     calls=[f'kueche SetAVTransportURI {QUEUE["kueche"]}', 'kueche RampToVolume AUTOPLAY_RAMP_TYPE 30', 'kueche Play'])
case('playqueue', 'bereits laut', state={'kueche': {'volume': 40}},
     calls=[f'kueche SetAVTransportURI {QUEUE["kueche"]}', 'kueche Play'])
case('playqueue', 'leere Warteschlange', state={'kueche': EMPTY})

case('clearqueue', 'eigene Warteschlange', state={'kueche': PLAYING},
     calls=[f'kueche SetAVTransportURI {QUEUE["kueche"]}', 'kueche RemoveAllTracksFromQueue'])
case('clearqueue', 'Radio', state={'kueche': RADIO},
     calls=[f'kueche SetAVTransportURI {QUEUE["kueche"]}', 'kueche RemoveAllTracksFromQueue'])

# --- volume -----------------------------------------------------------------
for value, result in (('0', '0'), ('30', '30'), ('50', '50'), ('51', '50'), ('100', '50')):
    case('volume', f'Wert {value}', f'volume={value}', calls=[f'kueche SetVolume {result}'])
for value in ('-1', '101', 'abc', ''):
    case('volume', f'falscher Wert "{value}"', f'volume={value}', rejected=True)
case('volume', 'ohne Wert: Standard des Players', calls=['kueche SetVolume 15'])
case('volume', 'keepvolume', 'keepvolume', calls=['kueche SetVolume 33'], state={'kueche': {'volume': 33}})
case('volume', 'keepvolume, sehr leise', 'keepvolume', calls=['kueche SetVolume 15'], state={'kueche': {'volume': 5}})
case('volume', 'zusammen mit profile', 'volume=30&profile=abend', warn='cannot be used together')

for action, sign in (('volumeup', 1), ('volumedown', -1)):
    limit = 100 if sign > 0 else 0
    case(action, 'ein Schritt', calls=[f'kueche SetVolume {20 + 4 * sign}'])
    case(action, 'Grenze', state={'kueche': {'volume': limit - 2 * sign}}, calls=[f'kueche SetVolume {limit}'])
    case(action, 'Schrittweite nicht eingestellt', config={'MP3': {'volumeup': '', 'volumedown': ''}},
         calls=[f'kueche SetVolume {20 + 3 * sign}'])

for action, sign in (('grvolup', 1), ('grvoldown', -1)):
    limit = 100 if sign > 0 else 0
    case(action, 'Gruppe', state={**GROUP, 'bad': {'uri': JOIN['kueche'], 'volume': 30}},
         calls=['kueche SnapshotGroupVolume', f'kueche SetGroupVolume {25 + 4 * sign}'])
    case(action, 'Grenze', state={'kueche': {'volume': limit - 2 * sign}},
         calls=['kueche SnapshotGroupVolume', f'kueche SetGroupVolume {limit}'])
    case(action, 'mit out', 'out', calls=['kueche SnapshotGroupVolume', f'kueche SetGroupVolume {20 + 4 * sign}'],
         output=rf'Volume for kueche in Group = 20[\s\S]*Volume for kueche in Group = {20 + 4 * sign}')

case('mute', 'mute=true', 'mute=true', calls=['kueche SetMute 1'])
case('mute', 'mute=false', 'mute=false', calls=['kueche SetMute 0'], state={'kueche': {'mute': 1}})
for query in ('', 'mute=1', 'mute=0', 'mute=abc'):
    case('mute', query or 'ohne Wert', query, rejected=True)
case('togglemute', 'einschalten', calls=['kueche SetMute 1'])
case('togglemute', 'ausschalten', calls=['kueche SetMute 0'], state={'kueche': {'mute': 1}})
case('getmute', 'stumm', state={'kueche': {'mute': 1}}, output='<PRE>1</PRE>')
case('getmute', 'nicht stumm', output='<PRE></PRE>')
case('getvolume', 'aktuelle Lautstärke', state={'kueche': {'volume': 37}}, output='<PRE>37</PRE>')
case('getgroupmute', 'Gruppe', state=GROUP)
for value, result in (('1', 1), ('0', 0), ('true', 1), ('false', 0)):
    case('setgroupmute', f'mute={value}', f'mute={value}', state=GROUP, calls=[f'kueche SetGroupMute {result}'])
for query in ('', 'mute=abc', 'mute=2'):
    case('setgroupmute', query or 'ohne Wert', query, rejected=True)
case('getgroupvolume', 'Gruppe', state={**GROUP, 'bad': {'uri': JOIN['kueche'], 'volume': 30}},
     calls=['kueche SnapshotGroupVolume'], output='25$')
for value, result in (('0', '0'), ('30', '30'), ('90', '50')):
    case('setgroupvolume', f'Wert {value}', f'volume={value}', state=GROUP,
         calls=['kueche SnapshotGroupVolume', f'kueche SetGroupVolume {result}'])
case('setgroupvolume', 'mit out', 'volume=30&out', calls=['kueche SnapshotGroupVolume', 'kueche SetGroupVolume 30'],
     output=r'Groupvolume for Group: kueche = 20[\s\S]*Groupvolume for Group: kueche = 30')
for query in ('', 'volume=abc', 'volume=-1', 'volume=101'):
    case('setgroupvolume', query or 'ohne Wert', query, rejected=True)
for value in ('5', '-5', '0'):
    case('setrelativegroupvolume', f'Wert {value}', f'volume={value}', state=GROUP,
         calls=['kueche SnapshotGroupVolume', f'kueche SetRelativeGroupVolume {value}'])
case('setrelativegroupvolume', 'mit out', 'volume=5&out',
     calls=['kueche SnapshotGroupVolume', 'kueche SetRelativeGroupVolume 5'],
     output=r'Groupvolume for Group: kueche = 20[\s\S]*Groupvolume for Group: kueche = 25')
for query in ('', 'volume=abc', 'volume=-101'):
    case('setrelativegroupvolume', query or 'ohne Wert', query, rejected=True)
case('snapshotgroupvolume', 'Gruppe', state=GROUP, calls=['kueche SnapshotGroupVolume'])
case('volumeout', 'alle Player', state={**GROUP, 'bad': {'uri': JOIN['kueche'], 'volume': 30}},
     output=r'Volume for wohnzimmer in Group = 20[\s\S]*Groupvolume for Group: kueche, bad = 25')

# --- sound ------------------------------------------------------------------
for value in ('0', '1'):
    case('setloudness', f'Wert {value}', f'loudness={value}', calls=[f'kueche SetLoudness {value}'])
for query in ('', 'loudness=abc', 'loudness=2'):
    case('setloudness', query or 'ohne Wert', query, rejected=True)
case('getloudness', 'ein', output='<PRE>1</PRE>')
case('getloudness', 'aus', state={'kueche': {'loudness': 0}}, output='<PRE></PRE>')
for name in ('treble', 'bass'):
    for value in ('-10', '0', '10'):
        case(f'set{name}', f'Wert {value}', f'{name}={value}', calls=[f'kueche Set{name.capitalize()} {value}'])
    for query in ('', f'{name}=11', f'{name}=-11', f'{name}=abc'):
        case(f'set{name}', query or 'ohne Wert', query, rejected=True)
    case(f'get{name}', 'negativer Wert', state={'kueche': {name: -4}}, output='<PRE>-4</PRE>')
case('resetbasic', 'zurücksetzen', calls=['kueche ResetBasicEQ'], state={'kueche': {'bass': 5}})
for value in ('0', '1'):
    case('crossfade', f'Wert {value}', f'crossfade={value}', calls=[f'kueche SetCrossfadeMode {value}'])
for query in ('', 'crossfade=2', 'crossfade=abc'):
    case('crossfade', query or 'ohne Wert', query, rejected=True)
for action, eq in (('surround', 'SurroundEnable'), ('subbass', 'SubEnable'), ('speech', 'DialogLevel'),
                   ('nightmode', 'NightMode')):
    for mode, value in (('on', 1), ('off', 0)):
        case(action, f'mode={mode}', f'mode={mode}', zone='wohnzimmer', state=TV, calls=[f'wohnzimmer SetEQ {eq} {value}'])
    case(action, 'ohne Fernsehton', 'mode=on', zone='wohnzimmer', warn='is not in TV mode')

# --- groups -----------------------------------------------------------------
BATH_JOINS = [f'bad SetAVTransportURI {JOIN["kueche"]}', 'bad SetMute 0']
case('addmember', 'ein Mitglied', 'member=bad', calls=BATH_JOINS)
case('addmember', 'zwei Mitglieder', 'member=bad,wohnzimmer',
     calls=BATH_JOINS + [f'wohnzimmer SetAVTransportURI {JOIN["kueche"]}', 'wohnzimmer SetMute 0'])
case('addmember', 'member=all', 'member=all',
     calls=[f'wohnzimmer SetAVTransportURI {JOIN["kueche"]}', 'wohnzimmer SetMute 0'] + BATH_JOINS)
case('addmember', 'nur der Player selbst', 'member=kueche')
case('addmember', 'Mitglied ist offline', 'member=aus', warn="'aus' could not be added")
case('addmember', 'Mitglied außerhalb der aktiven Zeit', 'member=gesperrt', warn="'gesperrt' could not be added")
case('addmember', 'Mitglied unbekannt', 'member=garage', rejected=True)
case('addmember', 'ohne Mitglied', rejected=True)
case('removemember', 'ein Mitglied', 'member=bad', state=GROUP, calls=['bad BecomeCoordinatorOfStandaloneGroup'])
case('removemember', 'zwei Mitglieder', 'member=bad,wohnzimmer',
     calls=['bad BecomeCoordinatorOfStandaloneGroup', 'wohnzimmer BecomeCoordinatorOfStandaloneGroup'])
case('removemember', 'der Player selbst steht mit in der Liste', 'member=kueche,bad', state=GROUP,
     calls=['kueche BecomeCoordinatorOfStandaloneGroup', 'bad BecomeCoordinatorOfStandaloneGroup'],
     warn='could not be entered as member')
case('removemember', 'Mitglied ist offline', 'member=aus', warn='could not be removed')
case('removemember', 'Mitglied unbekannt', 'member=garage', warn='could not be removed')
case('removemember', 'ohne Mitglied', rejected=True)
case('group', 'alle Player', calls=[f'wohnzimmer SetAVTransportURI {JOIN["kueche"]}',
                                   f'bad SetAVTransportURI {JOIN["kueche"]}'])
case('ungroup', 'alle Player', state=GROUP,
     calls=[f'{name} SetAVTransportURI {QUEUE[name]}' for name in ('wohnzimmer', 'kueche', 'bad')])
case('becomegroupcoordinator', 'Mitglied verlässt die Gruppe', zone='bad', state=GROUP,
     calls=['bad BecomeCoordinatorOfStandaloneGroup'])
case('getzonegroupstate', 'mit Subwoofer', output='true')
case('getzonegroupattributes', 'Gruppe', state=GROUP, output=f'{UUID["kueche"]},{UUID["bad"]}')
case('getroomcoordinator', 'Aufruf')
case('getgroups', 'alle Player', state=GROUP, output=r'wohnzimmer[\s\S]*kueche\s+\[1\] => bad')
case('getgroup', 'Mitglied nennt die Gruppe', zone='bad', state=GROUP, output=r'\[0\] => kueche\s+\[1\] => bad')
case('getgroup', 'einzelner Player', output=r'\[0\] => kueche\s+\)')

# --- general ----------------------------------------------------------------
GENERAL = 'allgemein'
case(GENERAL, 'unbekannter Befehl', 'action=lauter', rejected=True)
case(GENERAL, 'Befehl fehlt', rejected=True)
case(GENERAL, 'Großschreibung', 'action=Volume&volume=30', calls=['kueche SetVolume 30'])
case(GENERAL, 'unbekannter Parameter', 'action=volume&volume=30&volumen=5', calls=['kueche SetVolume 30'],
     warn="Unknown URL parameter 'volumen'")
case(GENERAL, 'unbekannter Player', 'action=play', zone='garage', rejected=True)
case(GENERAL, 'Player ist offline', 'action=play', zone='aus', rejected=True)
case(GENERAL, 'Player außerhalb der aktiven Zeit', 'action=play', zone='gesperrt', rejected=True)

SECTIONS = {'playbackActions': 'Wiedergabe', 'volumeActions': 'Lautstärke', 'soundActions': 'Klang',
            'groupActions': 'Gruppen'}


def router_list(name):
    source = (HTML / 'src/Routing/ActionRouter.php').read_text(encoding='utf-8')
    return re.findall(r"'(\w+)'", re.search(rf'\${name} = array\((.*?)\);', source, re.S).group(1))


def unknown_parameters():
    """Parameters which the plugin reads, but reports as unknown."""
    known = set(router_list('knownUrlParameters'))
    # Read by code without a working command: the balance function is never
    # called, 'ic' is a leftover of the development.
    known |= {'balance', 'ic'}
    pattern = re.compile(r"""(?:\$_(?:GET|REQUEST)\s*\[|request->(?:get|has)\()\s*['"](\w+)['"]""")
    found = {}
    for path in sorted(HTML.rglob('*.php')):
        # The player search runs on the command line and sets its own values.
        if path.name == 'Discovery.php':
            continue
        for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
            if not line.lstrip().startswith(('#', '//', '*')):
                for name in pattern.findall(line):
                    if name not in known:
                        found.setdefault(name, path.name)
    return found


def merge(target, changes):
    for key, value in changes.items():
        if isinstance(value, dict):
            merge(target.setdefault(key, {}), value)
        else:
            target[key] = value
    return target


def read_from(path, offset):
    if not path.exists():
        return ''
    with path.open('rb') as file:
        file.seek(offset)
        return file.read().decode('utf-8', 'replace')


def size(path):
    return path.stat().st_size if path.exists() else 0


PHP_ERROR = re.compile(r'^\S+ <ERROR> PHP error detected:\s*Array\s*\((.*?)^\)\s*$', re.S | re.M)
php_messages = Counter()


def split_php_errors(log):
    """Collect the PHP messages and return the log without them."""
    for block in PHP_ERROR.findall(log):
        fields = dict(re.findall(r'^\s*\[(\w+)\] => (.*)$', block, re.M))
        file = fields.get('file', '').replace(f'{HTML}/', '')
        php_messages[f'{fields.get("error")}: {fields.get("description")} ({file}:{fields.get("line")})'] += 1
    return PHP_ERROR.sub('', log)


def run_case(test, base_config):
    house.reset(test['state'])
    config = merge(json.loads(json.dumps(base_config)), test['config'] or {})
    CONFIG.write_text(json.dumps(config, indent=2), encoding='utf-8')
    log_start, apache_start = size(LOG), size(APACHE_LOG)
    action = '' if test['action'] == GENERAL else f'&action={test["action"]}'
    query = f'zone={test["zone"]}{action}' + (f'&{test["query"]}' if test['query'] else '')
    started = time.monotonic()
    try:
        with urllib.request.urlopen(f'{URL}?{query}', timeout=30) as response:
            status, output = response.status, response.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as error:
        status, output = error.code, error.read().decode('utf-8', 'replace')
    seconds = time.monotonic() - started
    log = split_php_errors(read_from(LOG, log_start))
    messages = [line for line in log.splitlines() if re.search(r'<(WARNING|ERROR|CRITICAL|ALERT|EMERGENCY)>', line)]
    fatal = re.findall(r'PHP (?:Fatal|Parse) error:.*', read_from(APACHE_LOG, apache_start))

    problems = []
    if status != 200 or fatal:
        problems.append(f'Abbruch mit HTTP {status} {" ".join(fatal)}')
    if house.calls != test['calls']:
        problems.append(f'Player erhielt {house.calls}, erwartet {test["calls"]}')
    if house.faults and not test['faults']:
        problems.append(f'Player lehnte ab: {house.faults}')
    if test['rejected']:
        if not messages:
            problems.append('falscher Wert ohne Hinweis im Protokoll')
    elif test['warn'] is None:
        if messages:
            problems.append(f'unerwarteter Hinweis im Protokoll: {messages}')
    elif not messages or any(not re.search(test['warn'], line) for line in messages):
        problems.append(f'Hinweis "{test["warn"]}" erwartet, im Protokoll steht {messages}')
    if test['output'] and not re.search(test['output'], output):
        problems.append(f'Ausgabe passt nicht zu "{test["output"]}": {output!r}')
    if seconds < test['min_seconds']:
        problems.append(f'nach {seconds:.1f} s fertig, erwartet mindestens {test["min_seconds"]} s')
    if problems:
        print(f'{test["title"]}: {query}')
        for problem in problems:
            print(f'    {problem}')
    return not problems


def result(label, ok):
    print(f'| {label} | {"OK" if ok else "FEHLER"} |', flush=True)
    return ok


def give_to_loxberry(path):
    # There is no such user when the script is tried out on Windows.
    if os.name != 'nt':
        shutil.chown(path, 'loxberry', 'loxberry')


def prepare_config():
    config = json.loads(CONFIG.read_text(encoding='utf-8'))
    merge(config, {
        'SYSTEM': {'checkonline': 'true', 'path': str(DATA), 'ttspath': f'{DATA}/tts', 'mp3path': f'{DATA}/tts/mp3'},
        'TTS': {'t2son': 'true', 'messageLang': 'de_DE', 'phonemute': '8', 'waiting': '10', 'volrampto': '25',
                'rampto': 'auto'},
        'MP3': {'volumeup': '4', 'volumedown': '4'},
    })
    config['sonoszonen'] = ZONES
    return config


def main():
    started = time.monotonic()
    commands = {title: router_list(name) for name, title in SECTIONS.items()}
    tested = {test['action'] for test in CASES}
    missing = [action for actions in commands.values() for action in actions if action not in tested]
    if missing:
        print('Ohne Testfall:', ', '.join(missing))
    passed = [result('Befehle: jeder Befehl der geprüften Bereiche hat einen Testfall', not missing)]
    unknown = unknown_parameters()
    for name, file in unknown.items():
        print(f'Parameter {name} aus {file} fehlt in knownUrlParameters')
    passed.append(result('Befehle: alle verwendeten Parameter sind bekannt', not unknown))

    status_dir = DATA / 'PlayerStatus'
    links = [CONFIG.parent / 'interfacedownload', HTML / 'interfacedownload']
    new_links = [link for link in links if not link.is_symlink()]
    saved_config, saved_db = CONFIG.read_bytes(), PLUGIN_DB.read_bytes()
    saved_status = {file: file.read_bytes() for file in status_dir.glob('s4lox_on_*.txt')}
    house.start()
    try:
        plugins = json.loads(saved_db)
        for plugin in plugins['plugins'].values():
            if plugin['folder'] == 'sonos4lox':
                plugin['loglevel'] = '7'
        PLUGIN_DB.write_text(json.dumps(plugins, indent=2), encoding='utf-8')
        base_config = prepare_config()
        for file in saved_status:
            file.unlink()
        for name in ZONES:
            if name != 'aus':
                marker = status_dir / f's4lox_on_{name}.txt'
                marker.write_text('on')
                give_to_loxberry(marker)

        for title, actions in list(commands.items()) + [('Allgemein', [GENERAL])]:
            tests = [test for test in CASES if test['action'] in actions]
            failed = [test for test in tests if not run_case(test, base_config)]
            for test in failed:
                result(f'{title}: {test["action"]}, {test["title"]}', False)
            passed.append(result(f'Befehle {title}: {len(tests) - len(failed)} von {len(tests)} Fällen', not failed))
    finally:
        CONFIG.write_bytes(saved_config)
        PLUGIN_DB.write_bytes(saved_db)
        for file in status_dir.glob('s4lox_on_*.txt'):
            file.unlink()
        for file, content in saved_status.items():
            file.write_bytes(content)
            give_to_loxberry(file)
        for link in new_links:
            if link.is_symlink():
                link.unlink()

    # Deprecated notices do not change anything yet, everything else is a bug.
    for message, count in php_messages.most_common():
        print(f'PHP {message}, {count}-mal')
    passed.append(result('Befehle: keine PHP-Warnungen',
                         all(message.startswith('Deprecated') for message in php_messages)))
    print(f'{len(CASES)} Fälle in {time.monotonic() - started:.0f} s')
    return 0 if all(passed) else 1


if __name__ == '__main__':
    sys.exit(main())
