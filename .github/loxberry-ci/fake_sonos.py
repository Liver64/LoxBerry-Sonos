"""Simulated Sonos players for check-actions.py.

Every player listens on its own loopback address on port 1400, keeps its state
and records the commands it receives. Like a real player it rejects invalid
values and commands that are not possible in the current state.
"""
import re
import threading
import xml.etree.ElementTree as ET
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SERVICES = {
    '/MediaRenderer/AVTransport/Control': 'AVTransport',
    '/MediaRenderer/RenderingControl/Control': 'RenderingControl',
    '/MediaRenderer/GroupRenderingControl/Control': 'GroupRenderingControl',
    '/MediaServer/ContentDirectory/Control': 'ContentDirectory',
    '/ZoneGroupTopology/Control': 'ZoneGroupTopology',
}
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
        self.state = 'STOPPED'
        self.track = 1
        self.tracks = 3
        self.play_mode = 'NORMAL'
        self.crossfade = 0
        self.volume = 20
        self.mute = 0
        self.bass = 0
        self.treble = 0
        self.loudness = 1
        self.fail = {}
        for key, value in changes.items():
            if not hasattr(self, key):
                raise AttributeError(key)
            setattr(self, key, value)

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

    def only_coordinator(self):
        if self.coordinator is not self:
            raise Fault(800)

    # AVTransport
    def do_GetPositionInfo(self, args):
        empty = not self.uri or (self.uri.startswith('x-rincon-queue:') and not self.tracks)
        if self.uri.startswith('x-rincon:'):
            track, uri, meta = 1, self.uri, ''
        elif empty:
            track, uri, meta = 0, '', ''
        elif self.uri.startswith('x-rincon-queue:'):
            track, uri = self.track, f'x-file-cifs://ci/{self.track}.mp3'
            meta = didl(uri, f'Titel {self.track}', 'object.item.audioItem.musicTrack')
        else:
            track, uri = 1, self.uri
            meta = didl(uri, 'Sender', 'object.item')
        return {'Track': track, 'TrackDuration': '0:03:00', 'TrackMetaData': meta, 'TrackURI': uri,
                'RelTime': '0:00:10', 'AbsTime': 'NOT_IMPLEMENTED', 'RelCount': 2147483647, 'AbsCount': 2147483647}

    def do_GetMediaInfo(self, args):
        return {'NrTracks': self.tracks, 'MediaDuration': 'NOT_IMPLEMENTED', 'CurrentURI': self.uri,
                'CurrentURIMetaData': '', 'NextURI': '', 'NextURIMetaData': '', 'PlayMedium': 'NETWORK',
                'RecordMedium': 'NOT_IMPLEMENTED', 'WriteStatus': 'NOT_IMPLEMENTED'}

    def do_GetTransportInfo(self, args):
        return {'CurrentTransportState': self.coordinator.state, 'CurrentTransportStatus': 'OK', 'CurrentSpeed': 1}

    def do_GetTransportSettings(self, args):
        return {'PlayMode': self.play_mode, 'RecQualityMode': 'NOT_IMPLEMENTED'}

    def do_SetAVTransportURI(self, args):
        uri = args.get('CurrentURI', '')
        if uri.startswith('x-rincon:') and self.house.by_uuid(uri[len('x-rincon:'):]) in (None, self):
            raise Fault(402)
        self.uri = uri
        self.state = 'STOPPED'

    def do_BecomeCoordinatorOfStandaloneGroup(self, args):
        self.uri = f'x-rincon-queue:{self.uuid}#0'
        self.state = 'STOPPED'
        return {'DelegatedGroupCoordinatorID': '', 'NewGroupID': f'{self.uuid}:1'}

    def do_Play(self, args):
        self.only_coordinator()
        if not self.do_GetPositionInfo({})['TrackURI']:
            raise Fault(701)
        self.state = 'PLAYING'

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
        one_of(args, 'Unit', {'REL_TIME', 'TRACK_NR', 'TIME_DELTA'})

    def do_RemoveAllTracksFromQueue(self, args):
        self.only_coordinator()
        self.tracks = 0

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
        one_of(args, 'EQType', {'SurroundEnable', 'SubEnable', 'DialogLevel', 'NightMode'})
        number(args, 'DesiredValue', 0, 1)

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

    # ContentDirectory and ZoneGroupTopology
    def do_Browse(self, args):
        items = ''.join(didl_item(f'x-file-cifs://ci/{i}.mp3', f'Titel {i}', 'object.item.audioItem.musicTrack')
                        for i in range(1, self.tracks + 1))
        return {'Result': f'{DIDL_START}{items}</DIDL-Lite>', 'NumberReturned': self.tracks,
                'TotalMatches': self.tracks, 'UpdateID': 1}

    def do_GetZoneGroupState(self, args):
        return {'ZoneGroupState': self.house.topology()}

    def do_GetZoneGroupAttributes(self, args):
        member = self.coordinator is not self
        return {'CurrentZoneGroupName': '' if member else self.name, 'CurrentZoneGroupID': f'{self.coordinator.uuid}:1',
                'CurrentZonePlayerUUIDsInGroup': ','.join(p.uuid for p in self.group),
                'CurrentMuseHouseholdId': 'Sonos_ci'}


DIDL_START = ('<DIDL-Lite xmlns:dc="http://purl.org/dc/elements/1.1/" '
              'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
              'xmlns:r="urn:schemas-rinconnetworks-com:metadata-1-0/" '
              'xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/">')


def didl_item(uri, title, upnp_class):
    return (f'<item id="-1" parentID="-1" restricted="true"><res protocolInfo="ci:*:*:*">{escape(uri)}</res>'
            f'<dc:title>{escape(title)}</dc:title><upnp:class>{upnp_class}</upnp:class></item>')


def didl(uri, title, upnp_class):
    return f'{DIDL_START}{didl_item(uri, title, upnp_class)}</DIDL-Lite>'


class House:
    """All simulated players of one household and the commands they received."""

    def __init__(self):
        self.players = []
        self.calls = []
        self.faults = []
        self.lock = threading.RLock()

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
            self.calls, self.faults = [], []

    def handle(self, player, action, args):
        with self.lock:
            if not action.startswith('Get') and action != 'Browse':
                self.calls.append(describe(player, action, args))
            try:
                return player.run(action, args)
            except Fault as fault:
                self.faults.append(f'{describe(player, action, args)}: {fault.code}')
                raise

    def start(self):
        for player in self.players:
            server = ThreadingHTTPServer((player.ip, 1400), Handler)
            server.daemon_threads = True
            server.player = player
            threading.Thread(target=server.serve_forever, daemon=True).start()


def describe(player, action, args):
    """Player, command and the values that differ between calls, e.g. 'bad SetVolume 30'."""
    fixed = {'InstanceID', 'Channel', 'Speed', 'CurrentURIMetaData', 'ResetVolumeAfter', 'ProgramURI'}
    return ' '.join([player.name, action] + [value for name, value in args.items() if name not in fixed])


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
            self.reply(200, '{"device":{"model":"S18","swGen":2,"capabilities":["AUDIO_CLIP"]},'
                            '"householdId":"ci","groupId":"ci"}', 'application/json')
        elif self.path == '/xml/device_description.xml':
            self.reply(200, '<root><device><modelName>Sonos One</modelName></device></root>')
        else:
            self.reply(404, '')

    def do_POST(self):
        player = self.server.player
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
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
