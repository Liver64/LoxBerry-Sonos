"""Simulated Sonos players for check-actions.py.

Every player listens on its own loopback address on port 1400, keeps its state
and records the commands it receives. Like a real player it rejects invalid
values and commands that are not possible in the current state. Audio clips are
accepted on port 1443. An announcement in the queue ends after one second.
"""
import json
import os
import re
import ssl
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SERVICES = {
    '/MediaRenderer/AVTransport/Control': 'AVTransport',
    '/MediaRenderer/RenderingControl/Control': 'RenderingControl',
    '/MediaRenderer/GroupRenderingControl/Control': 'GroupRenderingControl',
    '/MediaServer/ContentDirectory/Control': 'ContentDirectory',
    '/ZoneGroupTopology/Control': 'ZoneGroupTopology',
    '/DeviceProperties/Control': 'DeviceProperties',
    '/AlarmClock/Control': 'AlarmClock',
    '/AudioIn/Control': 'AudioIn',
    '/MusicServices/Control': 'MusicServices',
}
# Commands that do not change anything, besides those starting with "Get".
READ_ONLY = {'Browse', 'CheckForUpdate', 'ListAlarms', 'ListAvailableServices'}
# The plugin puts its announcements into the queue with this folder.
ANNOUNCEMENTS = 'x-file-cifs://ci/interfacedownload'
RAMP_TYPES = {'SLEEP_TIMER_RAMP_TYPE', 'ALARM_RAMP_TYPE', 'AUTOPLAY_RAMP_TYPE'}
PLAY_MODES = {'NORMAL', 'REPEAT_ALL', 'REPEAT_ONE', 'SHUFFLE_NOREPEAT', 'SHUFFLE', 'SHUFFLE_REPEAT_ONE'}


class Fault(Exception):
    """UPnP error answer of a player."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def number(args, name, low, high):
    value = args.get(name, '')
    if not re.fullmatch(r'-?\d+', value) or not low <= int(value) <= high:
        raise Fault(402)
    return int(value)


def one_of(args, name, allowed):
    if args.get(name) not in allowed:
        raise Fault(402)
    return args[name]


class Player:
    def __init__(self, house, name, ip, uuid, satellites=''):
        self.house, self.name, self.ip, self.uuid, self.satellites = house, name, ip, uuid, satellites
        self.reset()

    def reset(self, **changes):
        self.uri = f'x-rincon-queue:{self.uuid}#0'
        self.meta = ''
        self.state = 'STOPPED'
        self.ends = 0
        self.track = 1
        self.tracks = 3
        self.play_mode = 'NORMAL'
        self.crossfade = 0
        self.volume = 20
        self.mute = 0
        self.bass = 0
        self.treble = 0
        self.loudness = 1
        self.led = 'On'
        self.linked_zones = 0
        self.autoplay_volume = 20
        self.use_autoplay_volume = 0
        self.battery = None
        self.htaudio = 0
        self.fail = {}
        for key, value in changes.items():
            if not hasattr(self, key):
                raise AttributeError(key)
            setattr(self, key, value)

    @property
    def tracks(self):
        return len(self.queue)

    @tracks.setter
    def tracks(self, count):
        self.queue = [f'x-file-cifs://ci/{i}.mp3' for i in range(1, count + 1)]

    @property
    def coordinator(self):
        if self.uri.startswith('x-rincon:'):
            return self.house.by_uuid(self.uri[len('x-rincon:'):])
        return self

    @property
    def group(self):
        master = self.coordinator
        return [master] + [p for p in self.house.players if p is not master and p.coordinator is master]

    def group_volume(self):
        return round(sum(p.volume for p in self.group) / len(self.group))

    def run(self, action, args):
        if action in self.fail:
            raise Fault(self.fail[action])
        handler = getattr(self, f'do_{action}', None)
        if handler is None:
            raise Fault(401)
        return handler(args) or {}

    def refresh(self):
        """An announcement stops by itself."""
        if self.ends and time.monotonic() >= self.ends:
            self.state, self.ends = 'STOPPED', 0

    def plays_queue(self):
        return self.uri.startswith('x-rincon-queue:')

    def only_coordinator(self):
        if self.coordinator is not self:
            raise Fault(800)

    # AVTransport
    def do_GetPositionInfo(self, args):
        empty = not self.uri or (self.plays_queue() and not self.tracks)
        if self.uri.startswith('x-rincon:'):
            track, uri, meta = 1, self.uri, ''
        elif empty:
            track, uri, meta = 0, '', ''
        elif self.plays_queue():
            track, uri = self.track, self.queue[self.track - 1]
            meta = didl(uri, f'Titel {self.track}', 'object.item.audioItem.musicTrack')
        else:
            track, uri = 1, self.uri
            meta = didl(uri, 'Sender', 'object.item')
        return {'Track': track, 'TrackDuration': '0:03:00', 'TrackMetaData': meta, 'TrackURI': uri,
                'RelTime': '0:00:10', 'AbsTime': 'NOT_IMPLEMENTED', 'RelCount': 2147483647, 'AbsCount': 2147483647}

    def do_GetMediaInfo(self, args):
        return {'NrTracks': self.tracks, 'MediaDuration': 'NOT_IMPLEMENTED', 'CurrentURI': self.uri,
                'CurrentURIMetaData': self.meta, 'NextURI': '', 'NextURIMetaData': '', 'PlayMedium': 'NETWORK',
                'RecordMedium': 'NOT_IMPLEMENTED', 'WriteStatus': 'NOT_IMPLEMENTED'}

    def do_GetTransportInfo(self, args):
        return {'CurrentTransportState': self.coordinator.state, 'CurrentTransportStatus': 'OK', 'CurrentSpeed': 1}

    def do_GetTransportSettings(self, args):
        return {'PlayMode': self.play_mode, 'RecQualityMode': 'NOT_IMPLEMENTED'}

    def do_SetAVTransportURI(self, args):
        uri = args.get('CurrentURI', '')
        if uri.startswith('x-rincon:') and self.house.by_uuid(uri[len('x-rincon:'):]) in (None, self):
            raise Fault(402)
        # Members of the group follow a player that joins another one.
        for member in self.group[1:] if uri.startswith('x-rincon:') and self.coordinator is self else []:
            member.uri = uri
        self.uri, self.meta = uri, args.get('CurrentURIMetaData', '')
        self.state = 'STOPPED'

    def do_BecomeCoordinatorOfStandaloneGroup(self, args):
        others = [player for player in self.group if player is not self]
        if self.coordinator is self and others:
            # The music goes on in the rest of the group.
            heir = others[0]
            heir.uri, heir.meta, heir.state, heir.track = self.uri, self.meta, self.state, self.track
            heir.queue = list(self.queue)
            if heir.plays_queue():
                heir.uri = f'x-rincon-queue:{heir.uuid}#0'
            for player in others[1:]:
                player.uri = f'x-rincon:{heir.uuid}'
        if others:
            self.uri, self.meta, self.state = f'x-rincon-queue:{self.uuid}#0', '', 'STOPPED'
        return {'DelegatedGroupCoordinatorID': '', 'NewGroupID': f'{self.uuid}:1'}

    def do_Play(self, args):
        self.only_coordinator()
        if not self.do_GetPositionInfo({})['TrackURI']:
            raise Fault(701)
        self.state = 'PLAYING'
        announcement = self.plays_queue() and self.queue[self.track - 1].startswith(ANNOUNCEMENTS)
        self.ends = time.monotonic() + 1 if announcement else 0

    def do_Pause(self, args):
        self.only_coordinator()
        if self.state != 'PLAYING':
            raise Fault(701)
        self.state = 'PAUSED_PLAYBACK'

    def do_Stop(self, args):
        self.only_coordinator()
        self.state = 'STOPPED'

    def do_Next(self, args):
        self.only_coordinator()
        if self.track >= self.tracks:
            raise Fault(711)
        self.track += 1

    def do_Previous(self, args):
        self.only_coordinator()
        if self.track <= 1:
            raise Fault(711)
        self.track -= 1

    def do_Seek(self, args):
        self.only_coordinator()
        unit = one_of(args, 'Unit', {'REL_TIME', 'TRACK_NR', 'TIME_DELTA'})
        if not self.plays_queue() or not self.tracks:
            raise Fault(701)
        if unit == 'TRACK_NR':
            self.track = number(args, 'Target', 1, self.tracks)
        elif not re.fullmatch(r'[+-]?\d+:\d\d:\d\d', args.get('Target', '')):
            raise Fault(402)

    def do_AddURIToQueue(self, args):
        self.only_coordinator()
        uri = args.get('EnqueuedURI', '')
        if not re.match(r'[a-z-]+:', uri):
            raise Fault(804)
        first = self.tracks + 1
        self.queue += [uri] * (3 if uri.startswith(('file:', 'x-rincon-cpcontainer:', 'x-rincon-playlist:')) else 1)
        return {'FirstTrackNumberEnqueued': first, 'NumTracksAdded': self.tracks + 1 - first,
                'NewQueueLength': self.tracks}

    def do_RemoveTrackFromQueue(self, args):
        self.only_coordinator()
        position = re.fullmatch(r'Q:0/(\d+)', args.get('ObjectID', ''))
        if not position or not 1 <= int(position[1]) <= self.tracks:
            raise Fault(402)
        del self.queue[int(position[1]) - 1]
        if self.track > int(position[1]):
            self.track -= 1
        self.track = max(1, min(self.track, self.tracks))

    def do_RemoveAllTracksFromQueue(self, args):
        self.only_coordinator()
        self.tracks = 0
        self.track = 1

    def do_SaveQueue(self, args):
        self.only_coordinator()
        self.house.playlists.append(args.get('Title', ''))
        return {'AssignedObjectID': f'SQ:{len(self.house.playlists) - 1}'}

    def do_GetCurrentTransportActions(self, args):
        return {'Actions': 'Set, Stop, Pause, Play, X_DLNA_SeekTime, Next, X_DLNA_SeekTrackNr'}

    def do_SetPlayMode(self, args):
        self.only_coordinator()
        self.play_mode = one_of(args, 'NewPlayMode', PLAY_MODES)

    def do_ConfigureSleepTimer(self, args):
        self.only_coordinator()
        if not re.fullmatch(r'\d\d:\d\d:\d\d|', args.get('NewSleepTimerDuration', '-')):
            raise Fault(402)

    def do_GetCrossfadeMode(self, args):
        return {'CrossfadeMode': self.crossfade}

    def do_SetCrossfadeMode(self, args):
        self.only_coordinator()
        self.crossfade = number(args, 'CrossfadeMode', 0, 1)

    # RenderingControl
    def do_GetVolume(self, args):
        return {'CurrentVolume': self.volume}

    def do_SetVolume(self, args):
        self.volume = number(args, 'DesiredVolume', 0, 100)

    def do_RampToVolume(self, args):
        one_of(args, 'RampType', RAMP_TYPES)
        self.volume = number(args, 'DesiredVolume', 0, 100)
        return {'RampTime': 5}

    def do_GetMute(self, args):
        return {'CurrentMute': self.mute}

    def do_SetMute(self, args):
        self.mute = number(args, 'DesiredMute', 0, 1)

    def do_GetBass(self, args):
        return {'CurrentBass': self.bass}

    def do_SetBass(self, args):
        self.bass = number(args, 'DesiredBass', -10, 10)

    def do_GetTreble(self, args):
        return {'CurrentTreble': self.treble}

    def do_SetTreble(self, args):
        self.treble = number(args, 'DesiredTreble', -10, 10)

    def do_GetLoudness(self, args):
        return {'CurrentLoudness': self.loudness}

    def do_SetLoudness(self, args):
        self.loudness = number(args, 'DesiredLoudness', 0, 1)

    def do_ResetBasicEQ(self, args):
        self.bass = self.treble = 0
        self.loudness = 1
        return {'Bass': 0, 'Treble': 0, 'Loudness': 1, 'LeftVolume': 100, 'RightVolume': 100}

    def do_SetEQ(self, args):
        eq = one_of(args, 'EQType', {'SurroundEnable', 'SubEnable', 'SubGain', 'DialogLevel', 'NightMode'})
        number(args, 'DesiredValue', *((-15, 15) if eq == 'SubGain' else (0, 1)))

    # GroupRenderingControl
    def do_GetGroupVolume(self, args):
        return {'CurrentVolume': self.group_volume()}

    def do_SetGroupVolume(self, args):
        volume = number(args, 'DesiredVolume', 0, 100)
        for player in self.group:
            player.volume = volume

    def do_SetRelativeGroupVolume(self, args):
        change = number(args, 'Adjustment', -100, 100)
        for player in self.group:
            player.volume = max(0, min(100, player.volume + change))
        return {'NewVolume': self.group_volume()}

    def do_SnapshotGroupVolume(self, args):
        return {}

    def do_GetGroupMute(self, args):
        return {'CurrentMute': int(all(p.mute for p in self.group))}

    def do_SetGroupMute(self, args):
        mute = number(args, 'DesiredMute', 0, 1)
        for player in self.group:
            player.mute = mute

    # ContentDirectory, ZoneGroupTopology and MusicServices
    def do_Browse(self, args):
        content = {
            'Q:0': [didl_item(uri, f'Titel {i}', 'object.item.audioItem.musicTrack')
                    for i, uri in enumerate(self.queue, 1)],
            'SQ:': [didl_container(f'SQ:{i}', 'SQ:', title, f'file:///jffs/settings/savedqueues.rsq#{i}')
                    for i, title in enumerate(self.house.playlists)],
            'A:PLAYLISTS': [didl_container(f'S://ci/{title}.m3u', 'A:PLAYLISTS', f'{title}.m3u',
                                           f'x-file-cifs://ci/{title}.m3u') for title in self.house.imported],
            'FV:2': [didl_favorite(f'FV:2/{i}', *favorite) for i, favorite in enumerate(self.house.favorites, 1)],
            'R:0/0': [didl_item(uri, title, 'object.item.audioItem.audioBroadcast', f'R:0/0/{i}', 'R:0/0')
                      for i, (title, uri) in enumerate(self.house.stations)],
        }.get(args.get('ObjectID'))
        if content is None:
            raise Fault(701)
        return {'Result': f'{DIDL_START}{"".join(content)}</DIDL-Lite>', 'NumberReturned': len(content),
                'TotalMatches': len(content), 'UpdateID': 1}

    def do_DestroyObject(self, args):
        index = re.fullmatch(r'SQ:(\d+)', args.get('ObjectID', ''))
        if not index or int(index[1]) >= len(self.house.playlists):
            raise Fault(701)
        del self.house.playlists[int(index[1])]

    def do_ListAvailableServices(self, args):
        services = ''.join(f'<Service Id="{sid}" Name="{name}"/>'
                           for sid, name in ((9, 'Spotify'), (204, 'Apple Music'), (254, 'TuneIn')))
        return {'AvailableServiceDescriptorList': f'<Services>{services}</Services>',
                'AvailableServiceTypeList': '2311,52231,65031', 'AvailableServiceListVersion': 'ci:1'}

    def do_CheckForUpdate(self, args):
        return {'UpdateItem': '<UpdateItem Type="Software" Version="85.0-1" UpdateURL="http://ci/firmware/v17.1" '
                              'DownloadSize="0" Swgen="2"/>'}

    def do_BeginSoftwareUpdate(self, args):
        if not args['UpdateURL'].startswith('http://ci/firmware/'):
            raise Fault(402)

    def do_GetZoneGroupState(self, args):
        return {'ZoneGroupState': self.house.topology()}

    def do_GetZoneGroupAttributes(self, args):
        member = self.coordinator is not self
        return {'CurrentZoneGroupName': '' if member else self.name, 'CurrentZoneGroupID': f'{self.coordinator.uuid}:1',
                'CurrentZonePlayerUUIDsInGroup': ','.join(p.uuid for p in self.group),
                'CurrentMuseHouseholdId': 'Sonos_ci'}

    # DeviceProperties, AudioIn and AlarmClock
    def do_GetZoneInfo(self, args):
        return {'SerialNumber': '00-00-00-00-00-01:1', 'SoftwareVersion': '85.0-1', 'DisplaySoftwareVersion': '17.1',
                'HardwareVersion': '1.26.1.7-2.1', 'IPAddress': self.ip, 'MACAddress': '00:00:00:00:00:01',
                'CopyrightInfo': '', 'ExtraInfo': '', 'HTAudioIn': self.htaudio, 'Flags': 1}

    def do_GetZoneAttributes(self, args):
        return {'CurrentZoneName': self.name, 'CurrentIcon': '', 'CurrentConfiguration': 1,
                'CurrentTargetRoomName': ''}

    def do_GetLEDState(self, args):
        return {'CurrentLEDState': self.led}

    def do_SetLEDState(self, args):
        self.led = one_of(args, 'DesiredLEDState', {'On', 'Off'})

    def do_GetAutoplayRoomUUID(self, args):
        return {'RoomUUID': self.uuid, 'Source': ''}

    def do_GetAutoplayLinkedZones(self, args):
        return {'IncludeLinkedZones': self.linked_zones}

    def do_SetAutoplayLinkedZones(self, args):
        self.linked_zones = number(args, 'IncludeLinkedZones', 0, 1)

    def do_GetAutoplayVolume(self, args):
        return {'CurrentVolume': self.autoplay_volume}

    def do_SetAutoplayVolume(self, args):
        self.autoplay_volume = number(args, 'Volume', 0, 100)

    def do_GetUseAutoplayVolume(self, args):
        return {'UseVolume': self.use_autoplay_volume}

    def do_SetUseAutoplayVolume(self, args):
        self.use_autoplay_volume = number(args, 'UseVolume', 0, 1)

    def pair(self, args):
        channels = re.fullmatch(r'(RINCON_\w+):LF,LF;(RINCON_\w+):RF,RF', args.get('ChannelMapSet', ''))
        if not channels or channels[1] != self.uuid or self.house.by_uuid(channels[2]) in (None, self):
            raise Fault(402)
        return self.house.by_uuid(channels[2])

    def do_CreateStereoPair(self, args):
        self.house.pairs.append((self, self.pair(args)))

    def do_SeparateStereoPair(self, args):
        if (self, self.pair(args)) not in self.house.pairs:
            raise Fault(1023)
        self.house.pairs.remove((self, self.pair(args)))

    def do_GetAudioInputAttributes(self, args):
        return {'CurrentName': 'Plattenspieler', 'CurrentIcon': 'AudioComponent'}

    def do_ListAlarms(self, args):
        alarms = ''.join(
            f'<Alarm ID="{number}" StartTime="{start}" Duration="01:00:00" Recurrence="DAILY" Enabled="{enabled}" '
            f'RoomUUID="{self.house[room].uuid}" ProgramURI="x-rincon-buzzer:0" ProgramMetaData="" '
            'PlayMode="SHUFFLE_NOREPEAT" Volume="25" IncludeLinkedZones="0"/>'
            for number, (room, start, enabled) in self.house.alarms.items())
        return {'CurrentAlarmList': f'<Alarms>{alarms}</Alarms>', 'CurrentAlarmListVersion': 'ci:1'}

    def do_UpdateAlarm(self, args):
        alarm = self.house.alarms.get(args.get('ID'))
        if alarm is None:
            raise Fault(801)
        number(args, 'Volume', 0, 100)
        number(args, 'IncludeLinkedZones', 0, 1)
        one_of(args, 'PlayMode', PLAY_MODES)
        if (self.house[alarm[0]].uuid, alarm[1]) != (args.get('RoomUUID'), args.get('StartLocalTime')):
            raise Fault(402)
        alarm[2] = number(args, 'Enabled', 0, 1)


DIDL_START = ('<DIDL-Lite xmlns:dc="http://purl.org/dc/elements/1.1/" '
              'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
              'xmlns:r="urn:schemas-rinconnetworks-com:metadata-1-0/" '
              'xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/">')


def didl_item(uri, title, upnp_class, item_id='-1', parent='-1'):
    return (f'<item id="{item_id}" parentID="{parent}" restricted="true">'
            f'<res protocolInfo="ci:*:*:*">{escape(uri)}</res>'
            f'<dc:title>{escape(title)}</dc:title><upnp:class>{upnp_class}</upnp:class></item>')


def didl_container(item_id, parent, title, uri):
    return (f'<container id="{escape(item_id)}" parentID="{parent}" restricted="true">'
            f'<res protocolInfo="ci:*:*:*">{escape(uri)}</res><dc:title>{escape(title)}</dc:title>'
            '<upnp:class>object.container.playlistContainer</upnp:class></container>')


def didl_favorite(item_id, title, uri, upnp_class):
    """A favorite carries the description of its content in a text."""
    content = (f'{DIDL_START}<item id="ci{item_id[-1]}" parentID="ci" restricted="true"><dc:title>{escape(title)}'
               f'</dc:title><upnp:class>{upnp_class}</upnp:class><desc id="cdudn" '
               'nameSpace="urn:schemas-rinconnetworks-com:metadata-1-0/">SA_RINCON_ci</desc></item></DIDL-Lite>')
    return (f'<item id="{item_id}" parentID="FV:2" restricted="false"><dc:title>{escape(title)}</dc:title>'
            f'<upnp:class>object.itemobject.item.sonos-favorite</upnp:class><res protocolInfo="ci:*:*:*">{escape(uri)}'
            f'</res><upnp:albumArtURI>http://ci/bild.png</upnp:albumArtURI><r:description>Anbieter</r:description>'
            f'<r:resMD>{escape(content)}</r:resMD></item>')


def didl(uri, title, upnp_class):
    return f'{DIDL_START}{didl_item(uri, title, upnp_class)}</DIDL-Lite>'


# Title, address and class
FAVORITES = (
    ('Lied A', 'x-sonos-spotify:spotify%3atrack%3aa?sid=9&flags=8224&sn=5', 'object.item.audioItem.musicTrack'),
    ('Lied B', 'x-file-cifs://nas/musik/b.mp3', 'object.item.audioItem.musicTrack'),
    ('Sender A', 'x-sonosapi-stream:s1?sid=254&flags=8224&sn=0', 'object.item.audioItem.audioBroadcast'),
    ('Sender B', 'x-sonosapi-radio:s2?sid=303&flags=8300&sn=1', 'object.item.audioItem.audioBroadcast'),
    ('Mix A', 'x-rincon-cpcontainer:1006206cspotify%3aplaylist%3aa?sid=9&flags=8300&sn=5',
     'object.container.playlistContainer'),
    ('Mix B', 'file:///jffs/settings/savedqueues.rsq#1', 'object.container.playlistContainer'),
)
STATIONS = (('Sender C', 'x-sonosapi-stream:s3?sid=254&flags=32'),
            ('Sender D', 'x-sonosapi-stream:s4?sid=254&flags=32'))
# Player, start and state
ALARMS = {'1': ('kueche', '06:30:00', 1), '2': ('bad', '07:00:00', 0), '5': ('bad', '08:15:00', 1)}


class House:
    """All simulated players of one household and the commands they received."""

    def __init__(self):
        self.players = []
        self.calls = []
        self.faults = []
        self.lock = threading.RLock()
        self.set_content()

    def set_content(self, playlists=('Rock', 'Jazz', 'Party'), favorites=FAVORITES, imported=('Alt',),
                    stations=STATIONS, alarms=ALARMS):
        """Playlists, favorites and alarms belong to the household, not to a player."""
        self.playlists, self.favorites, self.imported = list(playlists), list(favorites), list(imported)
        self.stations, self.alarms = list(stations), {key: list(alarm) for key, alarm in alarms.items()}
        self.pairs = []

    def add(self, name, ip, uuid, satellites=''):
        self.players.append(Player(self, name, ip, uuid, satellites))

    def __getitem__(self, name):
        return next(p for p in self.players if p.name == name)

    def by_uuid(self, uuid):
        return next((p for p in self.players if p.uuid == uuid), None)

    def topology(self):
        groups = ''
        for master in self.players:
            if master.coordinator is not master:
                continue
            members = ''
            for p in master.group:
                satellites = ''.join(
                    f'<Satellite UUID="{part.split(":")[0]}" ZoneName="{p.name}" HTSatChanMapSet="{p.uuid}:LF,RF;{part}"/>'
                    for part in p.satellites.split(';') if part)
                channels = f' HTSatChanMapSet="{p.uuid}:LF,RF;{p.satellites}"' if p.satellites else ''
                members += (f'<ZoneGroupMember UUID="{p.uuid}" Location="http://{p.ip}:1400/xml/device_description.xml" '
                            f'ZoneName="{p.name}"{channels}>{satellites}</ZoneGroupMember>')
            groups += f'<ZoneGroup Coordinator="{master.uuid}" ID="{master.uuid}:1">{members}</ZoneGroup>'
        return f'<ZoneGroupState><ZoneGroups>{groups}</ZoneGroups><VanishedDevices/></ZoneGroupState>'

    def reset(self, states=None):
        with self.lock:
            for player in self.players:
                player.reset(**(states or {}).get(player.name, {}))
            self.set_content(**(states or {}).get('haushalt', {}))
            self.calls, self.faults = [], []

    def handle(self, player, action, args):
        with self.lock:
            for each in self.players:
                each.refresh()
            if not action.startswith('Get') and action not in READ_ONLY:
                self.calls.append(describe(player, action, args))
            try:
                return player.run(action, args)
            except Fault as fault:
                self.faults.append(f'{describe(player, action, args)}: {fault.code}')
                raise

    def clip(self, player, data):
        """Play an audio clip, return the HTTP status."""
        with self.lock:
            volume = str(data.get('volume'))
            source = 'CHIME' if data.get('clipType') == 'CHIME' else str(data.get('streamUrl'))
            self.calls.append(f'{player.name} AudioClip {source} {data.get("priority")} {volume}')
            valid = (re.fullmatch(r'\d+', volume) and int(volume) <= 100 and data.get('priority') in ('LOW', 'HIGH')
                     and data.get('appId') and data.get('name') and re.match('CHIME$|https?://', source))
            status = player.fail.get('AudioClip', 200 if valid else 400)
            if status != 200:
                self.faults.append(f'{self.calls[-1]}: {status}')
            return status

    def start(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2',
                            '-subj', '//CN=ci' if os.name == 'nt' else '/CN=ci', '-keyout', 'key.pem',
                            '-out', 'cert.pem'], cwd=folder, check=True, capture_output=True)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(f'{folder}/cert.pem', f'{folder}/key.pem')
        for player in self.players:
            for port in (1400, 1443):
                server = ThreadingHTTPServer((player.ip, port), Handler)
                if port == 1443:
                    server.socket = tls.wrap_socket(server.socket, server_side=True)
                server.daemon_threads = True
                server.player = player
                threading.Thread(target=server.serve_forever, daemon=True).start()


def describe(player, action, args):
    """Player, command and the values that differ between calls, e.g. 'bad SetVolume 30'."""
    fixed = {'InstanceID', 'Channel', 'Speed', 'CurrentURIMetaData', 'ResetVolumeAfter', 'ProgramURI', 'Source',
             'EnqueuedURIMetaData', 'DesiredFirstTrackNumberEnqueued', 'EnqueueAsNext'}
    if action == 'UpdateAlarm':
        fixed = set(args) - {'ID', 'Enabled'}
    values = [value.replace('&amp;', '&') for name, value in args.items() if name not in fixed]
    return ' '.join([player.name, action] + values)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def reply(self, status, body, content_type='text/xml; charset="utf-8"'):
        data = body.encode()
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/info':
            self.reply(200, '{"device":{"model":"S18","swGen":2,"softwareVersion":"84.0-1",'
                            '"capabilities":["AUDIO_CLIP"]},'
                            '"householdId":"ci","groupId":"ci"}', 'application/json')
        elif self.path == '/xml/device_description.xml':
            self.reply(200, '<root><device><modelName>Sonos One</modelName></device></root>')
        elif self.path == '/status/batterystatus':
            level = self.server.player.battery
            values = {} if level is None else {'Health': 'GREEN', 'Level': level, 'Temperature': 'NORMAL',
                                               'PowerSource': 'BATTERY'}
            data = ''.join(f'<Data name="{name}">{value}</Data>' for name, value in values.items())
            status = f'<LocalBatteryStatus>{data}</LocalBatteryStatus>' if data else ''
            self.reply(200, f'<ZPSupportInfo>{status}</ZPSupportInfo>')
        else:
            self.reply(404, '')

    def do_POST(self):
        player = self.server.player
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        if self.server.server_port == 1443:
            known = self.path == f'/api/v1/players/{player.uuid}/audioClip' and self.headers.get('X-Sonos-Api-Key')
            status = player.house.clip(player, json.loads(body)) if known else 404
            self.reply(status, '{"id":"ci"}' if status == 200 else '{"errorCode":"ERROR"}', 'application/json')
            return
        service = SERVICES.get(self.path)
        urn = f'urn:schemas-upnp-org:service:{service}:1'
        # The header names the command, the body has to contain the same one.
        header = self.headers.get('SOAPAction', '').strip('"')
        command = ET.fromstring(body).find('{http://schemas.xmlsoap.org/soap/envelope/}Body')[0]
        action = header.partition('#')[2]
        args = {child.tag: child.text or '' for child in command}
        try:
            if header != f'{urn}#{action}' or command.tag != f'{{{urn}}}{action}':
                self.server.player.house.faults.append(f'{player.name} {self.path}: {header} / {command.tag}')
                raise Fault(401)
            values = player.house.handle(player, action, args)
        except Fault as fault:
            self.reply(500, envelope(
                '<s:Fault><faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring><detail>'
                f'<UPnPError xmlns="urn:schemas-upnp-org:control-1-0"><errorCode>{fault.code}</errorCode></UPnPError>'
                '</detail></s:Fault>'))
            return
        content = ''.join(f'<{name}>{escape(str(value))}</{name}>' for name, value in values.items())
        self.reply(200, envelope(f'<u:{action}Response xmlns:u="{urn}">{content}</u:{action}Response>'))


def envelope(content):
    return ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>' + content + '</s:Body></s:Envelope>')
