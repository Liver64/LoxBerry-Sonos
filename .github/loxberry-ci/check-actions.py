#!/usr/bin/env python3
"""Call the URL commands of the installed plugin with simulated Sonos players.

Every case sends one request and compares the commands the players received, the
output and the warnings in the plugin log. All commands of ActionRouter.php are
covered. New commands and new URL parameters are reported until they are added
here or in the router.
"""
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

from fake_sonos import ANNOUNCEMENTS, FAVORITES, STATIONS, House

HTML = Path(os.environ['LBPHTML'], 'sonos4lox')
CONFIG = Path(os.environ['LBPCONFIG'], 'sonos4lox', 's4lox_config.json')
DATA = Path(os.environ['LBPDATA'], 'sonos4lox')
LOG = Path(os.environ['LBPLOG'], 'sonos4lox', 'sonos.log')
PLUGIN_DB = Path(os.environ['LBSDATA'], 'plugindatabase.json')
GENERAL_JSON = Path(os.environ['LBSCONFIG'], 'general.json')
APACHE_LOG = Path(os.environ.get('APACHE_LOG', '/var/log/apache2/error.log'))
SHM = Path(os.environ.get('SONOS_SHM', '/run/shm'))
DEBUG_FILE = DATA / 's4lox_debug_config.json'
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
         zone='kueche', faults=False, min_seconds=0, files=None, written=None, then=()):
    """Add a test case.

    calls:    commands that change something, in this order. An entry may be a
              compiled pattern, '...' stands for any number of commands
    warn:     text of the only expected warning or error in the log
    rejected: a wrong value, which must cause a warning and no command
    faults:   the player rejects a command in this case
    files:    files that exist before the request, with their content or source
    written:  files after the request, with a pattern or None if they are gone
    then:     more requests which follow without resetting the players
    """
    CASES.append({'action': action, 'title': title, 'query': query, 'calls': list(calls), 'state': state or {},
                  'warn': warn, 'output': output, 'config': config, 'rejected': rejected, 'zone': zone,
                  'faults': faults, 'min_seconds': min_seconds, 'files': files or {}, 'written': written or {},
                  'then': list(then)})


def step(query='', calls=(), action=None, **expected):
    """A further request of a case. Without a query the first request is repeated."""
    return {'query': query, 'calls': list(calls), 'action': action, **expected}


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

# --- one click --------------------------------------------------------------
CLIPS = 'http://127.0.0.1/plugins/sonos4lox/interfacedownload'
GONG = '3_Ding-noise'
RADIOS = (('Radio Eins', 'eins.example/live'), ('Radio Zwei', 'zwei.example/live'), ('Jazz', 'jazz.example/live'))
BATCH = Path(os.environ.get('SONOS_SHM', '/dev/shm'), 'sonos4lox/t2s_batch.txt')
PROFILES = CONFIG.parent / 's4lox_vol_profiles.json'
KITCHEN_QUEUE = f'kueche SetAVTransportURI {QUEUE["kueche"]}'
BATH_JOIN = f'bad SetAVTransportURI {JOIN["kueche"]}'
ALONE = 'kueche BecomeCoordinatorOfStandaloneGroup'
STATION = [f'kueche SetAVTransportURI x-rincon-mp3radio://{url}' for _, url in RADIOS]


def sound(volume, master='false', member='false'):
    return [{'Volume': str(volume), 'Treble': '1', 'Bass': '2', 'Loudness': 'true', 'Surround': 'na',
             'Subwoofer': 'na', 'Subwoofer_level': '', 'Master': master, 'Member': member}]


# One profile without a group, one with the bathroom as member of the kitchen.
SOUND_PROFILES = [
    {'Name': 'abend', 'Group': 'NoGroup', 'Player': {zone: sound(22) for zone in ZONES}},
    {'Name': 'party', 'Group': 'Group', 'Player': {
        zone: sound(28, str(zone == 'kueche').lower(), str(zone == 'bad').lower()) for zone in ZONES}},
]
EVENING = ['kueche SetVolume 22', 'kueche SetTreble 1', 'kueche SetBass 2', 'kueche SetLoudness 1']
PARTY = (['wohnzimmer BecomeCoordinatorOfStandaloneGroup', 'bad BecomeCoordinatorOfStandaloneGroup']
         + [f'{zone} {command}' for zone in ('kueche', 'bad')
            for command in ('SetVolume 28', 'SetTreble 1', 'SetBass 2', 'SetLoudness 1')] + [BATH_JOIN])


def next_radio(index, volume=15):
    return ['kueche SetMute 0', STATION[index], f'kueche SetVolume {volume}', 'kueche Play']


case('nextradio', 'erster, nächster und wieder erster Sender', calls=next_radio(0),
     then=[step(calls=next_radio(1)), step(calls=next_radio(2)), step(calls=next_radio(0))])
case('nextradio', 'kein Sender eingetragen', config={'RADIO': {'radio': []}}, rejected=True)
case('nextradio', 'mit member', 'member=bad', calls=[BATH_JOIN, ALONE, BATH_JOIN] + next_radio(0))
case('nextradio', 'mit profile', 'profile=abend', calls=EVENING + next_radio(0, 22))
case('nextradio', 'profile unbekannt', 'profile=morgen', rejected=True)

case('nextpush', 'leere Warteschlange', state={'kueche': EMPTY}, calls=next_radio(0) + ['kueche SetVolume 15'])
case('nextpush', 'Playlist läuft', state={'kueche': PLAYING},
     calls=['kueche SetPlayMode NORMAL', 'kueche SetMute 0', 'kueche Next', 'kueche Play', 'kueche SetVolume 15'])
case('nextpush', 'letzter Titel', state={'kueche': {'state': 'PLAYING', 'track': 3}},
     calls=['kueche SetPlayMode NORMAL', 'kueche SetMute 0', 'kueche Seek TRACK_NR 1', 'kueche Play',
            'kueche SetVolume 15'])
case('nextpush', 'mit volume', 'volume=30', state={'kueche': PLAYING},
     calls=['kueche SetPlayMode NORMAL', 'kueche SetMute 0', 'kueche Next', 'kueche Play', 'kueche SetVolume 30'])
case('nextpush', 'mit profile', 'profile=abend', state={'kueche': PLAYING},
     calls=['kueche SetPlayMode NORMAL', 'kueche SetMute 0', 'kueche Next', 'kueche Play', 'kueche SetVolume 22'])
case('nextpush', 'mit profile, leere Warteschlange', 'profile=abend', state={'kueche': EMPTY},
     calls=EVENING + next_radio(0, 22) + ['kueche SetVolume 22'])
case('nextpush', 'profile unbekannt', 'profile=morgen', state={'kueche': PLAYING}, rejected=True)
case('nextpush', 'Fernsehton läuft', zone='wohnzimmer', state=TV,
     calls=['wohnzimmer SetMute 0', STATION[0].replace('kueche', 'wohnzimmer'), 'wohnzimmer SetVolume 20',
            'wohnzimmer Play', 'wohnzimmer SetVolume 20'])

ZAP_RADIO = ['kueche SetVolume 15', ALONE]
case('zapzone', 'kein Player spielt', calls=ZAP_RADIO + next_radio(0), then=[step(calls=ZAP_RADIO + next_radio(1))])
case('zapzone', 'ein Player spielt', state={'bad': PLAYING},
     calls=['kueche SetVolume 15', f'kueche SetAVTransportURI {JOIN["bad"]}'],
     then=[step(calls=ZAP_RADIO + next_radio(0))])
case('zapzone', 'zwei Player spielen', state={'bad': PLAYING, 'wohnzimmer': PLAYING},
     calls=['kueche SetVolume 15', f'kueche SetAVTransportURI {JOIN["wohnzimmer"]}'],
     then=[step(calls=['kueche SetVolume 15', f'kueche SetAVTransportURI {JOIN["bad"]}']),
           step(calls=ZAP_RADIO + next_radio(0))])
case('zapzone', 'Fernsehton zählt nicht', state=TV, calls=ZAP_RADIO + next_radio(0))
TRACKS = [f'kueche AddURIToQueue {uri}' for _, uri, kind in FAVORITES if kind.endswith('musicTrack')]
MIXES = [f'kueche AddURIToQueue {uri}' for _, uri, kind in FAVORITES if kind.endswith('playlistContainer')]
SENDER = [f'kueche SetAVTransportURI {uri}' for _, uri, kind in FAVORITES if kind.endswith('audioBroadcast')]
CLEAR = 'kueche RemoveAllTracksFromQueue'
ALL_TRACKS = [CLEAR, KITCHEN_QUEUE, 'kueche Stop', CLEAR, 'kueche SetPlayMode NORMAL', TRACKS[0], 'kueche Play',
              'kueche SetVolume 15', TRACKS[1]]


def play_mix(entry, first=False, volume=15):
    return ([CLEAR] if first else []) + [CLEAR, KITCHEN_QUEUE, entry, 'kueche SetGroupMute 0', 'kueche Play',
                                         f'kueche SetVolume {volume}']


def play_station(entry, first=False):
    return ([CLEAR] if first else []) + [KITCHEN_QUEUE, entry, 'kueche SetGroupMute 0', 'kueche Play',
                                         'kueche SetVolume 15']


for function, calls in (
        ('trackfavorites', ALL_TRACKS), ('playlistfavorites', play_mix(MIXES[0], True)),
        ('radiofavorites', play_station(SENDER[0], True)),
        ('tuneinfavorites', play_station(f'kueche SetAVTransportURI {STATIONS[0][1]}', True))):
    case('zapzone', f'danach {function}', config={'VARIOUS': {'selfunction': function}}, calls=ZAP_RADIO + calls)
case('zapzone', 'danach ein Sender mit Adresse',
     config={'VARIOUS': {'selfunction': 'http://drei.example/live'},
             'RADIO': {'radio': ['Radio Drei,http://drei.example/live,']}},
     calls=ZAP_RADIO + ['kueche SetAVTransportURI x-rincon-mp3radio://http://drei.example/live', 'kueche SetVolume 15',
                        'kueche Play'], then=[step(calls=['kueche SetVolume 15', ALONE])])
case('zapzone', 'Adresse ist nicht eingetragen', config={'VARIOUS': {'selfunction': 'http://vier.example/live'}},
     calls=ZAP_RADIO, warn='URL was not found')
case('zapzone', 'unbekannte Einstellung', config={'VARIOUS': {'selfunction': 'tanzen'}},
     calls=ZAP_RADIO + next_radio(0), warn='Unknown zapzone subfunction')

# --- follow -----------------------------------------------------------------
FOLLOWS = [f'kueche SetAVTransportURI {JOIN["bad"]}', 'kueche SetMute 0']
BATH_PLAYS = {'bad': PLAYING}
FOLLOW_FILE = SHM / 's4lox_follow_kueche.json'
case('follow', 'folgt und bleibt dabei', 'host=bad', state=BATH_PLAYS, calls=FOLLOWS, then=[step(calls=[])])
case('follow', 'mit volume', 'host=bad&volume=30', state=BATH_PLAYS, calls=FOLLOWS + ['kueche SetVolume 30'])
case('follow', 'Vorbild aus den Einstellungen', state=BATH_PLAYS, calls=FOLLOWS,
     config={'VARIOUS': {'follow_host': 'bad'}})
case('follow', 'Vorbild ist Gruppenmitglied', 'host=bad',
     state={'wohnzimmer': PLAYING, 'bad': {'uri': JOIN['wohnzimmer']}},
     calls=[f'kueche SetAVTransportURI {JOIN["wohnzimmer"]}', 'kueche SetMute 0'])
case('follow', 'Player spielt schon', 'host=bad', state={'bad': PLAYING, 'kueche': PLAYING})
for host, title in (('kueche', 'Player folgt sich selbst'), ('garage', 'Vorbild unbekannt'),
                    ('aus', 'Vorbild ist offline'), ('bad', 'Vorbild spielt nicht')):
    case('follow', title, f'host={host}', rejected=True)
case('follow', 'kein Vorbild', rejected=True)
case('follow', 'Vorbild gibt Fernsehton wieder', 'host=wohnzimmer', state=TV, rejected=True)
case('follow', 'play und function zusammen', 'host=bad&play&function', state=BATH_PLAYS, rejected=True)
case('follow', 'Ersatz: eigene Warteschlange', 'host=bad&play', calls=['kueche SetMute 0', 'kueche Play'])
case('follow', 'Ersatz: Warteschlange ist leer', 'host=bad&play', state={'kueche': EMPTY}, warn='no queue to play')
case('follow', 'Ersatz: eingestellte Funktion', 'host=bad&function',
     calls=[ALONE] + next_radio(0) + ['kueche SetMute 0', 'kueche Play'])
case('leave', 'verlässt die Gruppe', 'delay=1', state=BATH_PLAYS, min_seconds=1, calls=[ALONE],
     files={SHM / 's4lox_follow_kueche.json': '1'}, then=[step(calls=[])])
case('leave', 'Wartezeit aus den Einstellungen', state=BATH_PLAYS, min_seconds=1, calls=[ALONE],
     files={SHM / 's4lox_follow_kueche.json': '1'}, config={'VARIOUS': {'follow_wait': '1'}})
for query, wait in (('', 'false'), ('', '0'), ('delay=0', 'false')):
    case('leave', f'ohne Wartezeit: {query or wait}', query, state=BATH_PLAYS, calls=[ALONE],
         files={FOLLOW_FILE: '1'}, config={'VARIOUS': {'follow_wait': wait}}, then=[step(calls=[])])
case('leave', 'Player folgt nicht', 'delay=1')
case('follow', 'Player ist schon in der Gruppe', 'host=bad', state={**BATH_PLAYS, 'kueche': {'uri': JOIN['bad']}},
     calls=[], then=[step(calls=[ALONE], action='leave'), step(calls=[], action='leave')])
case('follow', 'Player ist in einer anderen Gruppe', 'host=bad',
     state={**BATH_PLAYS, 'wohnzimmer': PLAYING, 'kueche': {'uri': JOIN['wohnzimmer']}},
     calls=[], then=[step(calls=[], action='leave')])

# --- music services ---------------------------------------------------------
START = ['kueche SetVolume 15', 'kueche SetMute 0', 'kueche Play']


def service(entry, volume=15):
    return [KITCHEN_QUEUE, CLEAR, entry, f'kueche SetVolume {volume}', 'kueche SetMute 0', 'kueche Play']


def container(content):
    return re.compile(rf'kueche AddURIToQueue x-rincon-cpcontainer:\d+c{re.escape(content)}\?sid=\d+&.*')


for action, kind, entry in (
        ('spotify', 'trackuri', re.compile(r'kueche AddURIToQueue x-sonos-spotify:spotify%3atrack%3aci1\?sid=9&sn=\d+')),
        ('spotify', 'playlisturi', container('spotify%3aplaylist%3aci1')),
        ('spotify', 'albumuri', container('spotify%3aalbum%3aci1')),
        ('amazon', 'trackuri', re.compile(r'kueche AddURIToQueue x-sonos-http:catalog%2ftracks%2fci1%2f.*\?sid=201&.*')),
        ('amazon', 'playlisturi', container('catalog%2fplaylists%2fci1%2f%23prime_playlist')),
        ('amazon', 'albumuri', container('catalog%2falbums%2fci1%2f%23album_desc')),
        ('apple', 'trackuri', re.compile(r'kueche AddURIToQueue x-sonos-http:song%3aci1\.mp4\?sid=204&.*')),
        ('apple', 'playlisturi', container('playlist%3apl.ci1')), ('apple', 'albumuri', container('album%3aci1')),
        ('napster', 'playlisturi', re.compile(r'kueche AddURIToQueue .*explore%3aplaylist%3a%3app\.ci1\?sid=203&.*')),
        ('napster', 'albumuri', re.compile(r'kueche AddURIToQueue .*explore%3aalbum%3a%3aAlb\.ci1\?sid=203&.*'))):
    case(action, kind, f'{kind}=ci1', calls=service(entry))
SPOTIFY = 'kueche AddURIToQueue x-sonos-spotify:spotify%3atrack%3aci1?sid=9&sn=5'
case('spotify', 'mit volume', 'trackuri=ci1&volume=30', calls=service(SPOTIFY, 30))
case('spotify', 'mit member', 'trackuri=ci1&member=bad', calls=[BATH_JOIN] + service(SPOTIFY))
case('spotify', 'mit profile', 'trackuri=ci1&profile=abend', calls=EVENING + service(SPOTIFY, 22))
for action in ('spotify', 'amazon', 'apple', 'napster'):
    case(action, 'ohne Angabe', rejected=True)
    case(action, 'leere Angabe', 'playlisturi=', rejected=True)
case('napster', 'trackuri', 'trackuri=ci1', rejected=True)
case('track', 'Datei auf einem Server', 'file=//nas/musik/song.mp3',
     calls=[CLEAR, KITCHEN_QUEUE, 'kueche AddURIToQueue x-file-cifs://NAS/musik/song.mp3'] + START)
for query, title in (('', 'ohne Datei'), ('file=//nas/musik/song', 'ohne Endung'),
                     ('file=//nas/musik/song.txt', 'falsche Endung'), ('file=song.mp3', 'ohne Server')):
    case('track', title, query, rejected=True)

# --- devices ----------------------------------------------------------------
LIMIT = SHM / 's4lox_max_volume.json'
case('setmaxvolume', 'Grenze setzen und aufheben', 'volume=40', written={LIMIT: r'"volume":40,"zones":\["127.0.0.2"\]'},
     then=[step('reset', written={LIMIT: None})])
case('setmaxvolume', 'mit member', 'volume=40&member=bad', written={LIMIT: r'"127.0.0.2","127.0.0.3"'})
case('setmaxvolume', 'ausgeschaltet', 'volume=40', config={'VARIOUS': {'volmax': 'false'}}, written={LIMIT: None},
     warn='turned off')
for query in ('', 'volume=abc'):
    case('setmaxvolume', query or 'ohne Wert', query, written={LIMIT: None}, rejected=True)
case('masterplayer', 'Gruppe', state=GROUP, output='bad -> Master des Players: kueche')
for state, value in (('on', 'On'), ('OFF', 'Off')):
    case('setledstate', f'state={state}', f'state={state}', calls=[f'kueche SetLEDState {value}'])
for query in ('', 'state=abc'):
    case('setledstate', query or 'ohne Wert', query, rejected=True)
PAIR = f'{UUID["kueche"]}:LF,LF;{UUID["bad"]}:RF,RF'
case('createstereopair', 'verbinden und trennen', 'pair=bad', calls=[f'kueche CreateStereoPair {PAIR}'],
     then=[step('pair=bad', [f'kueche SeparateStereoPair {PAIR}'], 'seperatestereopair')])
for action in ('createstereopair', 'seperatestereopair'):
    for query, title in (('', 'ohne zweiten Player'), ('pair=garage', 'unbekannter Player')):
        case(action, title, query, rejected=True)
case('createstereopair', 'mit sich selbst', 'pair=kueche', rejected=True)
case('createstereopair', 'Modell geht nicht', 'pair=wohnzimmer', rejected=True)
case('seperatestereopair', 'kein Stereopaar', 'pair=bad', calls=[f'kueche SeparateStereoPair {PAIR}'], faults=True,
     rejected=True)
case('linein', 'Player hat einen Eingang', calls=[f'kueche SetAVTransportURI x-rincon-stream:{UUID["kueche"]}',
                                                  'kueche Play'])
case('linein', 'Player hat keinen Eingang', state={'kueche': {'fail': {'SetAVTransportURI': 714}}}, faults=True,
     calls=[f'kueche SetAVTransportURI x-rincon-stream:{UUID["kueche"]}'], warn='does not support Line-in')
case('battery', 'Akku ist voll', state={'kueche': {'battery': 80}})
# The plugin does not check the battery at night.
case('battery', 'Akku ist fast leer', state={'kueche': {'battery': 15}},
     warn='about 15%' if 8 <= time.localtime().tm_hour < 22 else None)
case('getautolinkedzones', 'ein', state={'kueche': {'linked_zones': 1}}, output='1')
case('getautoplayvolume', 'Lautstärke', state={'kueche': {'autoplay_volume': 37}}, output='37')
case('getuseautoplayvolume', 'ein', state={'kueche': {'use_autoplay_volume': 1}}, output='1')
# The file must neither contain the keys nor complete IP addresses.
case('debuginfo', 'Datei ohne Schlüssel und Adressen', output='A full snapshot',
     config={'TTS': {'apikey': 'geheim', 'apikeys': {'1001': 'geheim'}, 'secret-key': 'geheim'}},
     written={DEBUG_FILE: r'(?s)\A(?!.*geheim)(?!.*127\.0\.0\.\d).*\[apikey\] => entered.*\[AUTOPLAY\] => On'
                          r'.*\[SNAPSHOT CURRENT\] => Array.*\[ZONE INFOS\] => Array.*\[SONOS_LOG\] => \S'})
case('update', 'Aufruf', output=r'\[build\] => 85\.0-1')
case('services', 'Aufruf', output='Spotify')

# --- alarms -----------------------------------------------------------------
ALARM_FILE = DATA / 's4lox_alarm_off.json'
case('alarmoff', 'alle aus und wieder an', calls=['kueche UpdateAlarm 1 0', 'kueche UpdateAlarm 5 0'],
     written={ALARM_FILE: 'RoomUUID'},
     then=[step(calls=['kueche UpdateAlarm 1 1', 'kueche UpdateAlarm 5 1'], action='alarmon',
                written={ALARM_FILE: None})])
case('alarmoff', 'zweimal aus, dann an', calls=['kueche UpdateAlarm 1 0', 'kueche UpdateAlarm 5 0'],
     then=[step(calls=[]), step(calls=['kueche UpdateAlarm 1 1', 'kueche UpdateAlarm 5 1'], action='alarmon')])
case('alarmoff', 'ein Wecker aus und wieder an', 'id=1', calls=['kueche UpdateAlarm 1 0'],
     then=[step('id=1', ['kueche UpdateAlarm 1 1'], 'alarmon')])
case('alarmoff', 'zwei Wecker', 'id=1,5', calls=['kueche UpdateAlarm 1 0', 'kueche UpdateAlarm 5 0'])
case('alarmoff', 'Wecker unbekannt', 'id=9', warn='seems to be invalid')
case('alarmon', 'nichts gesichert', rejected=True)
case('alarmon', 'Wecker nicht gesichert', 'id=1', rejected=True)
case('alarmstop', 'Wecker klingelt', state={'kueche': PLAYING}, calls=['kueche Pause'])
case('alarmstop', 'nichts läuft', calls=['kueche Pause'], faults=True)

# --- presence and TV settings -----------------------------------------------
CLIP_GONG = f'{CLIPS}/mp3/{GONG}.mp3'
case('absent', 'keine Ansagen bei Abwesenheit', written={CONFIG: r'"presence":\s*"?false'},
     then=[step(f'messageid={GONG}', [], 'say'),
           step(action='present', written={CONFIG: r'"presence":\s*"?true'})])
case('present', 'Ansagen bei Anwesenheit', written={CONFIG: r'"presence":\s*"?true'},
     config={'TTS': {'presence': 'false'}},
     then=[step(f'messageid={GONG}', [f'kueche AudioClip {CLIP_GONG} LOW 25'], 'say')])
for action, command in (('setautolinkedzones', 'SetAutoplayLinkedZones'),
                        ('setuseautoplayvolume', 'SetUseAutoplayVolume')):
    for value, number in (('true', 1), ('on', 1), ('1', 1), ('false', 0), ('off', 0), ('0', 0)):
        case(action, f'status={value}', f'status={value}', calls=[f'kueche {command} {number}'])
    for query in ('', 'status=abc'):
        case(action, query or 'ohne Wert', query, rejected=True)
for value in ('0', '30', '50'):
    case('setautoplayvolume', f'Wert {value}', f'volume={value}', calls=[f'kueche SetAutoplayVolume {value}'])
for query in ('', 'volume=abc'):
    case('setautoplayvolume', query or 'ohne Wert', query, rejected=True)

# --- playlists --------------------------------------------------------------
LIST = 'kueche AddURIToQueue file:///jffs/settings/savedqueues.rsq#{}'
ROCK = [KITCHEN_QUEUE, CLEAR, LIST.format(0)]


def ramp(volume, kind='AUTOPLAY', start=None):
    return ['kueche SetMute 0', f'kueche SetVolume {volume if start is None else start}',
            f'kueche RampToVolume {kind}_RAMP_TYPE {volume}']


case('sonosplaylist', 'starten und weiterschalten', 'playlist=rock',
     calls=ROCK + ['kueche SetMute 0', 'kueche Stop', 'kueche SetVolume 15', 'kueche Play'],
     then=[step(calls=['kueche SetMute 0', 'kueche SetVolume 15', 'kueche Next'])])
case('sonosplaylist', 'mit volume', 'playlist=Rock&volume=30',
     calls=ROCK + ['kueche SetMute 0', 'kueche Stop', 'kueche SetVolume 30', 'kueche Play'])
case('sonosplaylist', 'mit member', 'playlist=Rock&member=bad',
     calls=[BATH_JOIN] + ROCK + ['kueche SetMute 0', 'kueche Stop', 'bad SetMute 0', 'bad SetVolume 18',
                                 'kueche SetVolume 15', 'kueche Play'])
case('sonosplaylist', 'mit profile', 'playlist=Rock&profile=abend',
     calls=EVENING + ROCK + ['kueche SetMute 0', 'kueche Stop', 'kueche SetVolume 22', 'kueche Play'])
case('sonosplaylist', 'mit profile und Gruppe', 'playlist=Rock&profile=party',
     calls=PARTY + ROCK + ['kueche SetMute 0', 'kueche Stop', 'kueche SetVolume 28', 'kueche Play'])
case('sonosplaylist', 'nur laden', 'playlist=Rock&load', calls=ROCK + [KITCHEN_QUEUE])
for kind, name in (('sleep', 'SLEEP_TIMER'), ('alarm', 'ALARM'), ('auto', 'AUTOPLAY')):
    case('sonosplaylist', f'rampto={kind}', f'playlist=Rock&rampto={kind}&volume=30',
         calls=ROCK + [KITCHEN_QUEUE] + ramp(30, name) + ['kueche Play'])
case('sonosplaylist', 'rampto von null an', 'playlist=Rock&rampto=auto&volume=30&zero',
     calls=ROCK + [KITCHEN_QUEUE] + ramp(30, start=0) + ['kueche Play'])
case('sonosplaylist', 'rampto ohne volume', 'playlist=Rock&rampto=auto', warn='requires a volume|used as fallback',
     calls=ROCK + [KITCHEN_QUEUE, 'kueche SetVolume 15', 'kueche Play'])
case('sonosplaylist', 'rampto unbekannt', 'playlist=Rock&rampto=laut&volume=30', warn='is not supported',
     calls=ROCK + [KITCHEN_QUEUE, 'kueche SetMute 0', 'kueche SetVolume 30', 'kueche Play'])
case('sonosplaylist', 'ohne Playlist', rejected=True)
case('sonosplaylist', 'Playlist unbekannt', 'playlist=Klassik', rejected=True)
case('sonosplaylist', 'Playlist doppelt', 'playlist=Rock', state={'haushalt': {'playlists': ('Rock', 'rock')}},
     rejected=True)
case('getfavorites', 'Aufruf', output=r'Lied A[\s\S]*Mix B')
case('browse', 'Aufruf', output=r'Lied A[\s\S]*\[Service\] => Spotify')
case('getsonosplaylists', 'Aufruf', output=r'Rock[\s\S]*Jazz[\s\S]*Party')
case('getcurrentplaylist', 'Aufruf', output=r'Titel 1[\s\S]*Titel 3')
case('getcurrentplaylist', 'leere Warteschlange', state={'kueche': EMPTY})
case('getimportedplaylists', 'Aufruf', output='Alt')
case('getimportedplaylists', 'keine vorhanden', state={'haushalt': {'imported': ()}})

FAVORITE = ['kueche Stop', KITCHEN_QUEUE, 'kueche SetGroupMute 0', 'kueche SetPlayMode NORMAL', CLEAR]
case('playfavorite', 'Titel', 'favorite=lied%20a', calls=FAVORITE + [TRACKS[0], 'kueche SetVolume 15', 'kueche Play'])
case('playfavorite', 'Radio', 'favorite=Sender%20B', calls=FAVORITE + [SENDER[1], 'kueche SetVolume 15', 'kueche Play'])
case('playfavorite', 'Playlist, dann nächster Titel', 'favorite=Mix%20A',
     calls=FAVORITE + [MIXES[0], 'kueche SetVolume 15', 'kueche Play'], then=[step(calls=['kueche Next'])])
case('playfavorite', 'mit rampto', 'favorite=Lied%20A&rampto=auto&volume=30',
     calls=FAVORITE + [TRACKS[0]] + ramp(30) + ['kueche Play', 'kueche Play'])
case('playfavorite', 'mit member', 'favorite=Lied%20A&member=bad&volume=45',
     calls=[BATH_JOIN, ALONE, BATH_JOIN] + FAVORITE[:-1]
     + ['bad SetMute 0', 'bad SetVolume 40', CLEAR, TRACKS[0], 'kueche SetVolume 45', 'kueche Play'])
case('playfavorite', 'mit profile', 'favorite=Lied%20A&profile=abend',
     calls=EVENING + FAVORITE + [TRACKS[0], 'kueche SetVolume 22', 'kueche Play'])
case('playfavorite', 'ohne Favorit', rejected=True)
case('playfavorite', 'Favorit unbekannt', 'favorite=Lied%20Z', rejected=True)
case('playfavorite', 'Favorit doppelt', 'favorite=Lied%20A', rejected=True,
     state={'haushalt': {'favorites': (FAVORITES[0], FAVORITES[0])}})
case('playallfavorites', 'Titel, dann nächster Titel', faults=True,
     calls=[CLEAR, 'kueche Seek REL_TIME 00:00:00', KITCHEN_QUEUE, 'kueche Stop', CLEAR, 'kueche SetGroupMute 0',
            'kueche SetPlayMode NORMAL', 'kueche SetVolume 15', TRACKS[0], 'kueche Play', TRACKS[1]],
     then=[step(calls=['kueche Next'])])
case('playtrackfavorites', 'Titel, dann nächster Titel', calls=ALL_TRACKS, then=[step(calls=['kueche Next'])])
case('playradiofavorites', 'erster und nächster Sender', calls=play_station(SENDER[0], True),
     then=[step(calls=play_station(SENDER[1]))])
case('playplfavorites', 'erste und nächste Playlist', calls=play_mix(MIXES[0], True),
     then=[step(calls=play_mix(MIXES[1]))])
case('playsonosplaylist', 'erste und nächste Playlist', calls=play_mix(LIST.format(0), True),
     then=[step(calls=play_mix(LIST.format(1))), step(calls=play_mix(LIST.format(2)))])
for action, first, second in (('playplfavorites', MIXES[0], MIXES[1]),
                              ('playsonosplaylist', LIST.format(0), LIST.format(1))):
    case(action, 'mit rampto', 'rampto=auto&volume=30', calls=play_mix(first, True)[:-1] + ramp(30) + ['kueche Play'],
         then=[step(calls=play_mix(second, volume=30))])
    case(action, 'mit rampto und profile', 'rampto=auto&profile=abend', calls=EVENING + play_mix(first, True, 22))
for action in ('playallfavorites', 'playtrackfavorites', 'playradiofavorites', 'playplfavorites'):
    case(action, 'keine Favoriten', state={'haushalt': {'favorites': ()}}, rejected=True)
case('playsonosplaylist', 'keine Playlisten', state={'haushalt': {'playlists': ()}}, rejected=True)


def random_list(index, volume=15):
    return [CLEAR, 'kueche SetMute 0', LIST.format(index), KITCHEN_QUEUE, f'kueche SetVolume {volume}', 'kueche Play']


case('randomplaylist', 'eine übrig', 'except=0,1', calls=random_list(2))
case('randomplaylist', 'mit volume', 'except=0,1&volume=30', calls=random_list(2, 30))
case('randomplaylist', 'mit profile', 'except=0,1&profile=abend', calls=EVENING + random_list(2, 22))
case('randomplaylist', 'alle ausgeschlossen', 'except=0,1,2', rejected=True)
case('randomplaylist', 'falsche Angabe', 'except=0,1,x', calls=random_list(2)[:2] + ['...'], warn='invalid random')
PLUGIN_RADIO = [STATION[1], 'kueche SetGroupMute 0']
PLUGIN_START = ['kueche SetMute 0', 'kueche Stop', 'kueche Play']
case('pluginradio', 'Teil des Namens', 'radio=zwei', calls=PLUGIN_RADIO + ['kueche SetVolume 15'] + PLUGIN_START)
case('pluginradio', 'mit volume', 'radio=zwei&volume=30', calls=PLUGIN_RADIO + ['kueche SetVolume 30'] + PLUGIN_START)
case('pluginradio', 'nur laden', 'radio=zwei&load', calls=PLUGIN_RADIO + ['kueche SetVolume 15'])
case('pluginradio', 'mit rampto', 'radio=zwei&rampto=sleep&volume=30',
     calls=PLUGIN_RADIO + ['kueche SetVolume 30'] + ramp(30, 'SLEEP_TIMER') + ['kueche Play'])
case('pluginradio', 'mit member', 'radio=zwei&member=bad',
     calls=[ALONE, BATH_JOIN, 'bad SetMute 0', 'bad SetVolume 18'] + PLUGIN_RADIO
     + ['kueche SetVolume 15'] + PLUGIN_START)
case('pluginradio', 'mit profile', 'radio=zwei&profile=abend',
     calls=EVENING + PLUGIN_RADIO + ['kueche SetVolume 22'] + PLUGIN_START)
case('pluginradio', 'mit profile und Gruppe', 'radio=zwei&profile=party',
     calls=PARTY + PLUGIN_RADIO + ['kueche SetVolume 28'] + PLUGIN_START)
case('pluginradio', 'profile mit Gruppe und member', 'radio=zwei&profile=party&member=bad', rejected=True)
for query, title in (('', 'ohne Sender'), ('radio=drei', 'Sender unbekannt'), ('radio=radio', 'Sender nicht eindeutig')):
    case('pluginradio', title, query, rejected=True)

# --- announcements ----------------------------------------------------------
TEXT = 'Testansage'
SPOKEN = hashlib.md5(TEXT.encode()).hexdigest()
# The text has been spoken before, so that no speech service is necessary.
SPEECH = {DATA / f'tts/{SPOKEN}.mp3': DATA / f'tts/mp3/{GONG}.mp3'}
AIRPORT = '2_Airport_gong'
SAY = f'messageid={GONG}'


def clip(volume=25, source=CLIP_GONG, priority='LOW', zone='kueche'):
    return f'{zone} AudioClip {source} {priority} {volume}'


case('say', 'gespeicherte Ansage', SAY, calls=[clip()], then=[step(calls=[])])
case('say', 'gespeicherte Ansage mit Endung', SAY + '.mp3', calls=[clip()])
case('say', 'Text', f'text={TEXT}', files=SPEECH, calls=[clip(source=f'{CLIPS}/{SPOKEN}.mp3')])
case('say', 'mit high', SAY + '&high', calls=[clip(priority='HIGH')])
case('say', 'mit volume', SAY + '&volume=30', calls=[clip(30)])
case('say', 'volume über der Grenze', SAY + '&volume=90', calls=[clip(50)])
case('say', 'mit playgong', f'messageid={AIRPORT}&playgong',
     calls=[clip(), clip(source=f'{CLIPS}/mp3/{AIRPORT}.mp3')])
case('say', 'mit eigenem playgong', SAY + f'&playgong={AIRPORT}',
     calls=[clip(source=f'{CLIPS}/mp3/{AIRPORT}.mp3'), clip()])
for value in ('no', 'gibtesnicht'):
    case('say', f'playgong={value}', SAY + f'&playgong={value}', rejected=True)
BATH_CLIP = {'zone': 'bad'}
case('say', 'mit member', SAY + '&member=bad', calls=[clip(), clip(**BATH_CLIP)])
case('say', 'mit member und volume', SAY + '&member=bad&volume=45', calls=[clip(45), clip(40, **BATH_CLIP)])
case('say', 'mit profile', SAY + '&profile=abend', calls=[clip(22)])
case('say', 'mit profile und Gruppe', SAY + '&profile=party', calls=[clip(28), clip(28, **BATH_CLIP)])
case('say', 'member und profile zusammen', SAY + '&member=bad&profile=abend', rejected=True)
for query, title in (('', 'ohne Angabe'), ('messageid=', 'leere messageid'), ('messageid=../x', 'falsche messageid'),
                     ('messageid=gibtesnicht', 'Datei fehlt')):
    case('say', title, query, rejected=True)
case('say', 'Sprachdienst nicht eingestellt', f'text={TEXT}', config={'TTS': {'t2s_engine': ''}}, rejected=True)
OFF = {'TTS': {'t2son': 'false'}}
case('say', 'Ansagen ausgeschaltet', SAY, config=OFF, warn='disabled in the plugin configuration')
case('say', 'Ansagen ausgeschaltet, urgent', SAY + '&urgent', config=OFF, calls=[clip()])

# Players without audio clips play the announcement from the queue.
NO_CLIP = {'sonoszonen': {'kueche': ZONES['kueche'][:11] + ['0'] + ZONES['kueche'][12:]}}
SPOKEN_GONG = f'kueche AddURIToQueue {ANNOUNCEMENTS}/mp3/{GONG}.mp3'
RESTORE = [KITCHEN_QUEUE, re.compile('kueche Seek TRACK_NR [12]'), re.compile(r'kueche Seek REL_TIME .*'),
           'kueche SetVolume 20', 'kueche SetMute 0']


def from_queue(*entries, volume=25):
    return (['kueche Stop', 'kueche SetMute 0', *entries, KITCHEN_QUEUE, 'kueche SetPlayMode NORMAL',
             'kueche Seek TRACK_NR 4', 'kueche SetMute 0', f'kueche SetVolume {volume}', 'kueche Play']
            + ['kueche RemoveTrackFromQueue Q:0/4'] * len(entries))


case('say', 'aus der Warteschlange', SAY, config=NO_CLIP, calls=from_queue(SPOKEN_GONG) + RESTORE)
case('say', 'aus der Warteschlange, Musik läuft weiter', SAY, config=NO_CLIP,
     state={'kueche': {'state': 'PLAYING', 'track': 2}}, calls=from_queue(SPOKEN_GONG) + RESTORE + ['kueche Play'])
case('say', 'aus der Warteschlange mit volume', SAY + '&volume=30', config=NO_CLIP,
     calls=from_queue(SPOKEN_GONG, volume=30) + RESTORE)
case('say', 'aus der Warteschlange, Text', f'text={TEXT}', config=NO_CLIP, files=SPEECH,
     calls=from_queue(f'kueche AddURIToQueue {ANNOUNCEMENTS}/{SPOKEN}.mp3') + RESTORE)
case('say', 'aus der Warteschlange mit playgong', f'messageid={AIRPORT}&playgong', config=NO_CLIP,
     calls=from_queue(SPOKEN_GONG, f'kueche AddURIToQueue {ANNOUNCEMENTS}/mp3/{AIRPORT}.mp3') + RESTORE)
case('say', 'aus der Warteschlange mit member', SAY + '&member=bad', config=NO_CLIP,
     calls=[ALONE, BATH_JOIN, '...', 'bad SetVolume 25', '...', SPOKEN_GONG, '...', 'kueche Play', '...',
            'bad BecomeCoordinatorOfStandaloneGroup', '...'])
case('sendmessage', 'wie say', SAY, calls=[clip()])
case('sendgroupmessage', 'wie say', SAY + '&member=bad', calls=[clip(), clip(**BATH_CLIP)])
for action in ('sendmessage', 'sendgroupmessage'):
    case(action, 'mit profile', SAY + '&profile=abend', rejected=True)
case('playbatch', 'zwei gesammelte Ansagen', config=NO_CLIP,
     files={BATCH: f'{ANNOUNCEMENTS}/mp3/{GONG}\r\n{ANNOUNCEMENTS}/mp3/{AIRPORT}\r\n'},
     calls=from_queue(SPOKEN_GONG, f'kueche AddURIToQueue {ANNOUNCEMENTS}/mp3/{AIRPORT}.mp3') + RESTORE)
case('playbatch', 'nichts gesammelt', rejected=True)
case('say', 'Ansage sammeln', SAY + '&batch', config=NO_CLIP, written={BATCH: GONG})
case('say', 'Ansage sammeln mit volume', SAY + '&batch&volume=30', config=NO_CLIP, rejected=True)
case('mp3rights', 'Aufruf')
case('doorbell', 'eingebauter Klang', 'file=chime', calls=[clip(source='CHIME', priority='HIGH')])
case('doorbell', 'eigene Datei', f'file={GONG}', calls=[clip(priority='HIGH')])
case('doorbell', 'mit member und volume', 'file=chime&member=bad&volume=45',
     calls=[clip(45, 'CHIME', 'HIGH'), clip(40, 'CHIME', 'HIGH', 'bad')])
case('doorbell', 'mit profile und Gruppe', 'file=chime&profile=party',
     calls=[clip(28, 'CHIME', 'HIGH'), clip(28, 'CHIME', 'HIGH', 'bad')])
for query, title in (('', 'ohne Datei'), ('file=gibtesnicht', 'Datei fehlt'), (f'file={GONG}&playgong', 'mit playgong')):
    case('doorbell', title, query, rejected=True)
case('doorbell', 'Player ohne Audioclip', 'file=chime', config=NO_CLIP, warn='does not support Audio Clip')

# --- system -----------------------------------------------------------------
TWO_PLAY = {**GROUP, 'wohnzimmer': PLAYING}
case('stopall', 'zwei Gruppen', state=TWO_PLAY, calls=['wohnzimmer Pause', 'kueche Pause'])
case('stopall', 'Fernsehton bleibt', state={**TV, 'kueche': PLAYING}, calls=['kueche Pause'])
SOFT = ['RampToVolume SLEEP_TIMER_RAMP_TYPE 0', 'Pause', 'SetVolume 20']
case('softstop', 'laufende Wiedergabe', state={'kueche': PLAYING}, calls=[f'kueche {command}' for command in SOFT])
case('softstop', 'Fernsehton bleibt', zone='wohnzimmer', state=TV)
case('softstopall', 'zwei Gruppen', state=TWO_PLAY,
     calls=[f'{zone} {command}' for zone in ('wohnzimmer', 'kueche') for command in SOFT])
for number, mode in enumerate(('NORMAL', 'REPEAT_ALL', 'REPEAT_ONE', 'SHUFFLE_NOREPEAT', 'SHUFFLE',
                               'SHUFFLE_REPEAT_ONE')):
    case('playmode', mode, f'playmode={mode.lower()}', calls=[KITCHEN_QUEUE, f'kueche SetPlayMode {mode}'],
         output=f'playmode: {number}')
for query in ('', 'playmode=laut'):
    case('playmode', query or 'ohne Wert', query, rejected=True)
for minutes, duration in (('5', '00:05:00'), ('90', '01:30:00'), ('120', '02:00:00')):
    case('sleeptimer', f'timer={minutes}', f'timer={minutes}', calls=[f'kueche ConfigureSleepTimer {duration}'])
case('sleeptimer', 'timer=60', 'timer=60', calls=[re.compile('kueche ConfigureSleepTimer 0[01]:[06]0:00')])
case('sleeptimer', 'Gruppenmitglied steuert die Gruppe', 'timer=30', zone='bad', state=GROUP,
     calls=['kueche ConfigureSleepTimer 00:30:00'])
for query in ('', 'timer=0', 'timer=121', 'timer=abc'):
    case('sleeptimer', query or 'ohne Wert', query, rejected=True)
OFF_FILE = LOG.parent / 's4lox_off.tmp'
case('off', 'Befehle sperren und freigeben', output='turned OFF', written={OFF_FILE: ''},
     then=[step(action='play', output='Script is off!'), step(action='on', output='turned ON', written={OFF_FILE: None}),
           step(action='play', calls=['kueche Play'])])
case('on', 'nicht gesperrt', output='already ON')

# --- information ------------------------------------------------------------
case('getmediainfo', 'Radio', state={'kueche': RADIO}, output='x-sonosapi-stream:s1')
case('getpositioninfo', 'zweiter Titel', state={'kueche': {'track': 2}}, output=r'\[Track\] => 2')
case('gettransportsettings', 'Aufruf', output='<PRE>')
case('gettransportinfo', 'läuft', state={'kueche': PLAYING}, output='<PRE>1</PRE>')
case('getzoneinfo', 'Aufruf', output=f'127.0.0.2[\\s\\S]*{UUID["kueche"]}')
case('getaudioinputattributes', 'Eingang', output='Plattenspieler')
case('getzoneattributes', 'Aufruf', output='kueche')
case('getcurrenttransportactions', 'Aufruf', output='Play')
for zone, text in (('kueche', 'master'), ('bad', 'member'), ('wohnzimmer', 'single')):
    case('getzonestatus', text, zone=zone, state=GROUP, output=text)
case('listalarms', 'Aufruf', output=r'\[Room\] => kueche[\s\S]*\[Room\] => bad')
case('getledstate', 'ein', output='<PRE>1</PRE>')
case('getledstate', 'aus', state={'kueche': {'led': 'Off'}}, output='<PRE></PRE>')

SECTIONS = {'playbackActions': 'Wiedergabe', 'volumeActions': 'Lautstärke', 'soundActions': 'Klang',
            'groupActions': 'Gruppen', 'oneClickActions': 'Ein-Klick', 'followActions': 'Folgen',
            'extProviderActions': 'Musikdienste', 'deviceActions': 'Geräte', 'alarmActions': 'Wecker',
            'presenceActions': 'Anwesenheit', 'autoplaySettingsActions': 'Fernsehton', 'playlistActions': 'Playlisten',
            'ttsActions': 'Ansagen', 'systemActions': 'System', 'infoActions': 'Info'}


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


def matches(received, expected):
    """Compare the commands. Requests sent in parallel arrive in any order."""
    def ordered(calls):
        parallel = [isinstance(call, str) and (' AudioClip ' in call or ' SetAVTransportURI x-rincon:' in call)
                    for call in calls]
        groups, start = [], 0
        for i in range(1, len(calls) + 1):
            if i == len(calls) or not (parallel[i] and parallel[start]):
                groups += sorted(calls[start:i], key=lambda call: call.split()[0]) if parallel[start] else calls[start:i]
                start = i
        return groups

    def compare(calls, patterns):
        if not patterns:
            return not calls
        if patterns[0] == '...':
            return any(compare(calls[i:], patterns[1:]) for i in range(len(calls) + 1))
        if not calls:
            return False
        first = patterns[0]
        same = calls[0] == first if isinstance(first, str) else first.fullmatch(calls[0])
        return bool(same) and compare(calls[1:], patterns[1:])
    return compare(ordered(received), ordered(expected))


def clear_markers():
    """The plugin remembers its state between two requests in these files."""
    files = [LOG.parent / 's4lox_off.tmp', BATCH, DEBUG_FILE, *SHM.glob('s4lox_*'),
             *DATA.glob('s4lox_alarm*_off.json')]
    for file in files:
        if file.is_file() or file.is_symlink():
            file.unlink()


def request(test, step_name=''):
    log_start, apache_start = size(LOG), size(APACHE_LOG)
    house.calls.clear()
    house.faults.clear()
    action = '' if test['action'] == GENERAL else f'&action={test["action"]}'
    query = f'zone={test["zone"]}{action}' + (f'&{test["query"]}' if test['query'] else '')
    started = time.monotonic()
    try:
        with urllib.request.urlopen(f'{URL}?{query}', timeout=60) as response:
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
    if not matches(house.calls, test['calls']):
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
    for file, pattern in test['written'].items():
        content = file.read_text(encoding='utf-8', errors='replace') if file.exists() else None
        if (content is None) != (pattern is None) or pattern and not re.search(pattern, content):
            shown = 'nicht vorhanden' if content is None else 'nicht wie erwartet'
            problems.append(f'Datei {file} ist {shown}')
    if problems:
        print(f'{test["title"]}{step_name}: {query}')
        for problem in problems:
            print(f'    {problem}')
    return not problems


def run_case(test, base_config):
    house.reset(test['state'])
    clear_markers()
    config = merge(json.loads(json.dumps(base_config)), test['config'] or {})
    CONFIG.write_text(json.dumps(config, indent=2), encoding='utf-8')
    for file, content in test['files'].items():
        if not file.parent.exists():
            file.parent.mkdir(parents=True)
            give_to_loxberry(file.parent)
        if isinstance(content, Path):
            shutil.copyfile(content, file)
        else:
            file.write_text(content, encoding='utf-8')
        give_to_loxberry(file)
    try:
        passed = request(test)
        for number, following in enumerate(test['then'], 2):
            follow_up = {**test, 'warn': None, 'output': None, 'rejected': False, 'faults': False, 'min_seconds': 0,
                         'written': {}, **following}
            follow_up['action'] = following['action'] or test['action']
            follow_up['query'] = following['query'] or ('' if following['action'] else test['query'])
            passed = request(follow_up, f', Aufruf {number}') and passed
        return passed
    finally:
        for file in test['files']:
            if file.exists():
                file.unlink()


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
                'rampto': 'auto', 't2s_engine': '1001', 'presence': 'true'},
        'MP3': {'volumeup': '4', 'volumedown': '4', 'file_gong': f'{GONG}.mp3'},
        'VARIOUS': {'volmax': 'true', 'cron': '1', 'selfunction': 'nextradio', 'follow_host': 'false',
                    'follow_wait': 'false', 'announceradio': 'false', 'announceradio_always': 'false'},
        'LOXONE': {'LoxDaten': 'false'},
    })
    config['SYSTEM'].update(cifsinterface=ANNOUNCEMENTS, httpinterface=CLIPS)
    config['RADIO'] = {'radio': [f'{name},{url},' for name, url in RADIOS]}
    config['sonoszonen'] = ZONES
    return config


def mqtt_receiver(server, received):
    """Accept MQTT clients and collect what they publish."""
    def serve(connection):
        with connection, connection.makefile('rb') as stream:
            while head := stream.read(1):
                length = shift = 0
                while True:
                    byte = stream.read(1)[0]
                    length |= (byte & 127) << shift
                    shift += 7
                    if byte < 128:
                        break
                body = stream.read(length)
                if head[0] >> 4 == 1:
                    connection.sendall(b'\x20\x02\x00\x00')
                elif head[0] >> 4 == 3:
                    end = 2 + int.from_bytes(body[:2], 'big')
                    received.append((body[2:end].decode(), body[end:].decode()))

    while True:
        try:
            connection = server.accept()[0]
        except OSError:
            return
        threading.Thread(target=serve, args=(connection,), daemon=True).start()


def run_php(*arguments):
    done = subprocess.run(['runuser', '-u', 'loxberry', '--', 'php', *arguments],
                          capture_output=True, text=True, timeout=60)
    # LoxBerry itself complains about the missing login of the MQTT broker.
    errors = [line for line in done.stderr.splitlines() if line and 'libs/phplib/' not in line]
    if done.returncode or errors:
        print(f'php {arguments}: {done.returncode} {done.stdout} {errors}')
    return done.stdout


def sent_to_miniserver(script, base_config, changes, prepare=lambda: None):
    """Run a script of the cron jobs with MQTT and with UDP, return what arrived in both ways and the commands
    the players got in each run."""
    calls = []

    def run(port):
        house.reset({})
        clear_markers()
        prepare()
        config = merge(json.loads(json.dumps(base_config)), changes)
        merge(config, {'LOXONE': {'LoxDaten': 'true', 'Loxone': '1', 'UDP': port}})
        CONFIG.write_text(json.dumps(config, indent=2), encoding='utf-8')
        run_php(str(script))
        calls.append(list(house.calls))

    published = []
    with socket.create_server(('127.0.0.1', 1883)) as server:
        threading.Thread(target=mqtt_receiver, args=(server, published), daemon=True).start()
        run('')
        time.sleep(1)
        server.shutdown(socket.SHUT_RDWR)

    received = []
    saved = GENERAL_JSON.read_bytes()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(('127.0.0.1', 0))
        receiver.settimeout(1)
        port = receiver.getsockname()[1]
        try:
            general = json.loads(saved)
            # LoxBerry ignores a Miniserver without a name and a login.
            general['Miniserver']['1'].update(Name='CI', Ipaddress='127.0.0.1', Admin='ci', Pass='ci')
            GENERAL_JSON.write_text(json.dumps(general), encoding='utf-8')
            run(str(port))
        finally:
            GENERAL_JSON.write_bytes(saved)
        try:
            while True:
                prefix, _, line = receiver.recv(1024).decode().partition(': ')
                if prefix == 'Sonos4lox':
                    received += [tuple(pair.split('@')) for pair in line.split()]
        except socket.timeout:
            pass
    for file in SHM.glob(f'msudp_mem_1_{port}.json'):
        file.unlink()
    return published, received, calls


def compare(label, actual, expected):
    if actual != expected:
        print(f'{label}: {actual}, erwartet {expected}')
    return result(f'Befehle: {label}', actual == expected)


def with_prefixes(values):
    return [(f'{prefix}/{name}', value) for name, value in values for prefix in ('Sonos4lox', 's4lox')]


def check_follow_during_leave(base_config):
    """A new follow stops a leave that is still waiting."""
    house.reset({**BATH_PLAYS, 'kueche': {'uri': JOIN['bad']}})
    clear_markers()
    CONFIG.write_text(json.dumps(base_config, indent=2), encoding='utf-8')
    FOLLOW_FILE.write_text('1')
    give_to_loxberry(FOLLOW_FILE)

    def call(query):
        with urllib.request.urlopen(f'{URL}?zone=kueche&action={query}', timeout=60) as response:
            response.read()

    waiting = threading.Thread(target=call, args=('leave&delay=4',))
    waiting.start()
    time.sleep(2)
    call('follow&host=bad')
    waiting.join()
    return compare('follow während der Wartezeit von leave', (house.calls, FOLLOW_FILE.exists()), ([], True))


def check_alarm_push(base_config):
    """The daily cron job sends the alarms."""
    house.reset({})
    expected = []
    for number, (room, start, enabled) in house.alarms.items():
        hour, minute = start.split(':')[:2]
        expected.append((f'min_{room}_ID_{number}', str(int(hour) * 60 + int(minute) - 10)))
        expected.append((f'stat_{room}_ID_{number}', str(enabled)))
    published, received, _ = sent_to_miniserver(HTML / 'src/Support/AlarmPush.php', base_config, {})
    published = [(topic, value) for topic, value in published if '_ID_' in topic]
    passed = [compare('Wecker täglich per MQTT', sorted(published), sorted(with_prefixes(expected))),
              compare('Wecker täglich per UDP', sorted(received), sorted(expected))]
    return all(passed)


def check_firmware_update(base_config):
    """Power on, find the players that are online now, update them and power off."""
    script = HTML / 'src/Support/SoftwareUpdateCheck.php'
    # The original waits up to 20 minutes, the copy only some milliseconds.
    copy = script.with_name('SoftwareUpdateCheckCi.php')
    library = Path(os.environ['LBSDATA']).parents[1] / 'libs/phplib/loxberry_system.php'
    hour = run_php('-r', f'require "{library}"; echo date("H");').strip()
    changes = {'SYSTEM': {'hw_update': 'true', 'hw_update_day': '10', 'hw_update_time': hour, 'hw_update_power': 'true'}}
    source = script.read_text(encoding='utf-8')
    copy.write_text(re.sub(r'\bsleep\(', 'usleep(', source), encoding='utf-8')
    give_to_loxberry(copy)
    # This player only has power since the signal, the online check has to find it.
    marker = DATA / 'PlayerStatus' / 's4lox_on_bad.txt'
    try:
        published, received, calls = sent_to_miniserver(copy, base_config, changes,
                                                        lambda: marker.unlink(missing_ok=True))
    finally:
        copy.unlink()
    published = [(topic, value) for topic, value in published if topic.endswith('/update')]
    signals = [('update', '1'), ('update', '0')]
    updated = [[call.split()[0] for call in run if ' BeginSoftwareUpdate http://ci/firmware/v17.1' in call]
               for run in calls]
    online = [name for name in ZONES if name != 'aus']
    passed = [compare('Power On vor dem Firmware Update per MQTT', published, with_prefixes(signals)),
              compare('Power On vor dem Firmware Update per UDP', received, signals),
              compare('Firmware Update aller eingeschalteten Player', updated, [online, online])]
    return all(passed)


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
    saved_profiles = PROFILES.read_bytes() if PROFILES.exists() else None
    saved_status = {file: file.read_bytes() for file in status_dir.glob('s4lox_on_*.txt')}
    # LoxBerry has this link, a container does not.
    new_shm = not SHM.exists()
    if new_shm:
        SHM.symlink_to('/dev/shm')
    house.start()
    try:
        plugins = json.loads(saved_db)
        for plugin in plugins['plugins'].values():
            if plugin['folder'] == 'sonos4lox':
                plugin['loglevel'] = '7'
        PLUGIN_DB.write_text(json.dumps(plugins, indent=2), encoding='utf-8')
        base_config = prepare_config()
        PROFILES.write_text(json.dumps(SOUND_PROFILES, indent=2), encoding='utf-8')
        give_to_loxberry(PROFILES)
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
        passed.append(check_follow_during_leave(base_config))
        passed.append(check_alarm_push(base_config))
        passed.append(check_firmware_update(base_config))
    finally:
        clear_markers()
        if new_shm:
            SHM.unlink()
        CONFIG.write_bytes(saved_config)
        if saved_profiles is None:
            PROFILES.unlink(missing_ok=True)
        else:
            PROFILES.write_bytes(saved_profiles)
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
