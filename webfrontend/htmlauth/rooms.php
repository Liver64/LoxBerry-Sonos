<?php
/**
 * Sonos4Lox live state of all rooms
 * Language: EN
 *
 * Purpose:
 * - Data source for the page "Rooms" (index.cgi?do=rooms), polled by LayoutUI/rooms/rooms.js.
 * - Read only: it never changes a player. Commands are sent to the public URL syntax (index.php?zone=...&action=...).
 */

require_once "loxberry_system.php";
require_once $lbphtmldir . "/src/Core/Sonos/sonosAccess.php";
require_once $lbphtmldir . '/src/Support/RoomsArtwork.php';

ini_set('display_errors', '0');
// A player that has just been unplugged must not block the page.
ini_set('default_socket_timeout', '2');

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

$config = json_decode((string)@file_get_contents($lbpconfigdir . '/s4lox_config.json'), true);
$zones  = isset($config['sonoszonen']) && is_array($config['sonoszonen']) ? $config['sonoszonen'] : [];
ksort($zones);

echo json_encode(
    ['off' => file_exists($lbplogdir . '/s4lox_off.tmp')] + s4l_rooms_state($zones, $lbpdatadir, $lbphtmldir),
    JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE
);

/**
 * @return array{rooms: array, groups: array}
 */
function s4l_rooms_state(array $zones, string $datadir, string $htmldir): array
{
    $rooms    = [];
    $byUuid   = [];
    $topology = null;

    foreach ($zones as $name => $zone) {
        $model = basename((string)($zone[7] ?? ''));
        $room  = [
            'name'   => (string)$name,
            'model'  => (string)($zone[2] ?? ''),
            'image'  => is_file("$htmldir/images/icon-$model.png") ? "icon-$model.png" : 'sonos_logo_sm.png',
            'max'    => is_numeric($zone[5] ?? null) ? (int)$zone[5] : 100,
            'hours'  => s4l_rooms_outside_hours($zone),
            'online' => false,
        ];

        if (is_file("$datadir/PlayerStatus/s4lox_on_$name.txt")) {
            try {
                $sonos          = new SonosAccess($zone[0]);
                $room['volume'] = $sonos->GetVolume();
                $room['mute']   = $sonos->GetMute();
                $room['online'] = true;
                if ($topology === null) {
                    $topology = s4l_rooms_topology((string)$sonos->GetZoneStates());
                }
            } catch (Throwable $e) {
                $room['online'] = false;
            }
        }
        $byUuid[(string)($zone[1] ?? '')] = $room['name'];
        $rooms[$room['name']] = $room;
    }

    // Group the reachable rooms by their coordinator.
    $members = [];
    foreach ($rooms as $name => $room) {
        if ($room['online']) {
            $uuid = (string)($zones[$name][1] ?? '');
            // Not $name: PHP turns an array key like "101" into a number.
            $members[$topology[$uuid] ?? $uuid][] = $room['name'];
        }
    }

    $groups = [];
    foreach ($members as $uuid => $names) {
        // A coordinator that is not configured in the plugin cannot be controlled by it.
        $coordinator = $byUuid[$uuid] ?? null;
        if ($coordinator !== null && in_array($coordinator, $names, true)) {
            $names = array_merge([$coordinator], array_values(array_diff($names, [$coordinator])));
        } else {
            $coordinator = null;
        }
        $groups[] = ['coordinator' => $coordinator, 'rooms' => $names]
            + s4l_rooms_media($coordinator === null ? null : (string)$zones[$coordinator][0], $coordinator);
    }

    return ['rooms' => array_values($rooms), 'groups' => $groups];
}

/**
 * Same rule as sonoszonen_on(): outside these hours the plugin does not control the player.
 */
function s4l_rooms_outside_hours(array $zone): ?array
{
    $from = (string)($zone[15] ?? '');
    $to   = (string)($zone[16] ?? '');
    $now  = date('H:i');
    if ($from === '' || $to === '' || ($from <= $now && $to >= $now)) {
        return null;
    }
    return [$from, $to];
}

/**
 * @return array<string,string> player uuid => coordinator uuid
 */
function s4l_rooms_topology(string $state): array
{
    $result = [];
    $xml = @simplexml_load_string($state);
    if ($xml === false) {
        return $result;
    }
    foreach ($xml->xpath('//ZoneGroup') ?: [] as $group) {
        foreach ($group->ZoneGroupMember as $member) {
            $result[(string)$member['UUID']] = (string)$group['Coordinator'];
        }
    }
    return $result;
}

/**
 * What the group plays: state, source and texts in display order.
 */
function s4l_rooms_media(?string $ip, ?string $room = null): array
{
    $media = [
        'playing' => false, 'source' => 'none', 'title' => '', 'text' => '', 'cover' => '',
        'previous' => false, 'next' => false,
    ];
    if ($ip === null) {
        return $media;
    }

    try {
        $sonos    = new SonosAccess($ip);
        $playing  = in_array($sonos->GetTransportInfo(), [1, 5], true);
        $info     = $sonos->GetMediaInfo();
        $position = $sonos->GetPositionInfo();
        $uri      = (string)($info['CurrentURI'] ?? '');
        $track    = (string)($position['TrackURI'] ?? '');

        if (strpos($uri . ' ' . $track, 'x-sonos-htastream:') !== false) {
            // The stream stays selected after the TV has been switched off, see EventHandler.php.
            $on = (int)($sonos->GetZoneInfo()['HTAudioIn'] ?? 0) > 21;
            return ['playing' => $playing && $on, 'source' => $on ? 'tv' : 'none'] + $media;
        }
        if (strpos($uri, 'x-rincon-stream:') === 0) {
            return ['playing' => $playing, 'source' => 'linein'] + $media;
        }
        if ($uri === '' && $track === '') {
            return $media;
        }

        $artwork = s4l_rooms_artwork($ip, $position, $info);
        $cover = $artwork['source'] ?? '';
        if ($room !== null && $artwork !== null) {
            $cover = './rooms-cover.php?zone=' . rawurlencode($room) . '&v=' . $artwork['version'];
        }
        $radio = preg_match('/^(x-sonosapi-(radio|stream)|x-rincon-(mp3radio|webstream)):/', $uri)
            || strpos((string)($info['UpnpClass'] ?? ''), 'object.item.audioItem.audioBroadcast') === 0;
        if ($radio) {
            $station = (string)($info['title'] ?? '');
            $song    = s4l_rooms_stream_text((string)($position['streamContent'] ?? ''));
            if ($song === '' && trim((string)$position['artist'] . $position['title']) !== '' && $position['artist'] !== '') {
                $song = $position['artist'] . ' - ' . $position['title'];
            }
            $text = [
                'source' => 'radio',
                'title'  => $station !== '' ? $station : $song,
                'text'   => $station !== '' ? $song : '',
                'cover'  => $cover,
            ];
        } else {
            $number = (int)($position['Track'] ?? 0);
            $text = [
                'source'   => 'music',
                'title'    => (string)$position['title'],
                'text'     => (string)$position['artist'],
                'cover'    => $cover,
                'previous' => $number > 1,
                'next'     => $number > 0 && $number < (int)($info['NrTracks'] ?? 0),
            ];
        }
        return ['playing' => $playing] + $text + $media;
    } catch (Throwable $e) {
        return $media;
    }
}

/**
 * Radio stations send either "Artist - Title" or "TYPE=SNG|TITLE Title|ARTIST Artist|ALBUM Album".
 */
function s4l_rooms_stream_text(string $content): string
{
    if (strpos($content, '|') === false) {
        return trim($content);
    }
    $part = [];
    foreach (explode('|', $content) as $field) {
        if (preg_match('/^(TITLE|ARTIST) (.+)$/', $field, $m)) {
            $part[$m[1]] = trim($m[2]);
        }
    }
    return implode(' - ', array_filter([$part['ARTIST'] ?? '', $part['TITLE'] ?? '']));
}
