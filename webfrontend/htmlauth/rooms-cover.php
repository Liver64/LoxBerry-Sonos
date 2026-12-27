<?php
/**
 * Same-origin artwork for Rooms. The client supplies a room and image version only.
 */
require_once 'loxberry_system.php';
require_once $lbphtmldir . '/src/Core/Sonos/sonosAccess.php';
require_once $lbphtmldir . '/src/Support/RoomsArtwork.php';

ini_set('display_errors', '0');
ini_set('default_socket_timeout', '2');
header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');

$room = $_GET['zone'] ?? '';
$version = $_GET['v'] ?? '';
if (!is_string($room) || !is_string($version) || !preg_match('/^[a-f0-9]{64}$/D', $version)) {
    http_response_code(400);
    exit;
}
$config = json_decode((string)@file_get_contents($lbpconfigdir . '/s4lox_config.json'), true);
$ip = $config['sonoszonen'][$room][0] ?? null;
if (!is_string($ip) || !filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4)) {
    http_response_code(404);
    exit;
}

try {
    $sonos = new SonosAccess($ip);
    $artwork = s4l_rooms_artwork($ip, $sonos->GetPositionInfo(), $sonos->GetMediaInfo());
    if ($artwork === null || $artwork['version'] !== $version) {
        http_response_code(404);
        exit;
    }

    $etag = '"' . $version . '"';
    if (($_SERVER['HTTP_IF_NONE_MATCH'] ?? '') === $etag) {
        header('Cache-Control: private, max-age=300');
        header('ETag: ' . $etag);
        http_response_code(304);
        exit;
    }

    $image = s4l_rooms_artwork_image($artwork['source']);
    if ($image === null) {
        http_response_code(404);
        exit;
    }
    header('Cache-Control: private, max-age=300');
    header('ETag: ' . $etag);
    header('Content-Type: ' . $image['type']);
    header('Content-Length: ' . strlen($image['body']));
    if (($_SERVER['REQUEST_METHOD'] ?? 'GET') !== 'HEAD') {
        echo $image['body'];
    }
} catch (Throwable $e) {
    http_response_code(502);
}
