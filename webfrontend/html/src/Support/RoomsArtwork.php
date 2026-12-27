<?php
/**
 * Shared artwork lookup for the Rooms state and its authenticated image endpoint.
 */

/**
 * Resolve Sonos artwork metadata and identify the current image for browser caching.
 *
 * @return array{source: string, version: string}|null
 */
function s4l_rooms_artwork(string $ip, array $position, array $info): ?array
{
    $source = trim((string)($position['albumArtURI'] ?? ''));
    if ($source === '') {
        $source = trim((string)($info['albumArtURI'] ?? ''));
    }
    $track = (string)($position['TrackURI'] ?? '');
    if ($source === '') {
        $uri = $track !== '' ? $track : (string)($info['CurrentURI'] ?? '');
        if ($uri === '') {
            return null;
        }
        $source = '/getaa?s=1&u=' . rawurlencode($uri);
    }
    if (strpos($source, '/') === 0 && strpos($source, '//') !== 0) {
        $source = 'http://' . $ip . ':1400' . $source;
    }
    $url = parse_url($source);
    if ($url === false || !in_array(strtolower($url['scheme'] ?? ''), ['http', 'https'], true)
        || empty($url['host']) || isset($url['user']) || isset($url['pass'])) {
        return null;
    }

    // Include title changes because radio artwork can change at an unchanged image URL.
    $version = hash('sha256', $source . "\n" . $track . "\n"
        . (string)($position['title'] ?? '') . "\n" . (string)($position['artist'] ?? '')
        . "\n" . (string)($position['streamContent'] ?? ''));
    return ['source' => $source, 'version' => $version];
}

/**
 * Fetch a bounded raster image from artwork metadata supplied by a configured player.
 *
 * @return array{body: string, type: string}|null
 */
function s4l_rooms_artwork_image(string $source): ?array
{
    $body = '';
    $limit = 2 * 1024 * 1024;
    $curl = curl_init($source);
    curl_setopt_array($curl, [
        CURLOPT_CONNECTTIMEOUT => 2,
        CURLOPT_TIMEOUT => 5,
        CURLOPT_FOLLOWLOCATION => true,
        CURLOPT_MAXREDIRS => 3,
        CURLOPT_PROTOCOLS => CURLPROTO_HTTP | CURLPROTO_HTTPS,
        CURLOPT_REDIR_PROTOCOLS => CURLPROTO_HTTP | CURLPROTO_HTTPS,
        CURLOPT_MAXFILESIZE => $limit,
        CURLOPT_WRITEFUNCTION => static function ($handle, string $chunk) use (&$body, $limit): int {
            if (strlen($body) + strlen($chunk) > $limit) {
                return 0;
            }
            $body .= $chunk;
            return strlen($chunk);
        },
    ]);
    $ok = curl_exec($curl);
    $status = (int)curl_getinfo($curl, CURLINFO_HTTP_CODE);
    curl_close($curl);
    if ($ok === false || $status !== 200 || $body === '') {
        return null;
    }

    $image = @getimagesizefromstring($body);
    $type = $image['mime'] ?? '';
    if (!in_array($type, ['image/jpeg', 'image/png', 'image/gif', 'image/webp'], true)) {
        return null;
    }
    return ['body' => $body, 'type' => $type];
}
