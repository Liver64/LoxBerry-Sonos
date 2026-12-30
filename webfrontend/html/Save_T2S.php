<?php

/**
 * Sonos4Lox - Save_T2S.php
 * Version: T2S_SAVE_RESTORE_LOG_HARDENING_V01_2026_06_19
 *
 * Saves the current state of the relevant Sonos zones before TTS playback.
 *
 * Fast path:
 *   - member=all      -> save all zones
 *   - member=<list>   -> save master, explicit members and existing grouping
 *   - no member       -> save master and existing grouping
 */

/**
 * Liefert für das aktuell ausgewählte Sound-Profil die beteiligten Zonen
 * (Profil-Master + Member), aber OHNE Gruppen-/Lautstärke-Änderungen
 * vorzunehmen. Wird nur für die Snapshot-Erstellung verwendet.
 *
 * @return array  Liste von Zonennamen
 */
function getZonesFromProfileForSnapshot()
{
    global $sonoszone, $profile_details;

    // Kein Profil in der URL → nichts zu tun
    if (empty($_GET['profile'])) {
        return [];
    }

    // Profil-Details laden, falls noch nicht vorhanden
    if (empty($profile_details)) {
        if (function_exists('get_profile_details')) {
            // get_profile_details() setzt $profile_details global
            get_profile_details();
        } else {
            // Ohne Helfer können wir nichts Sinnvolles tun
            return [];
        }
    }

    if (!is_array($profile_details) || !isset($profile_details[0]['Group'])) {
        return [];
    }

    $zones     = [];
    $groupType = $profile_details[0]['Group'];

    switch ($groupType) {

        // Vollständige Gruppe aus Profil (Master + Member)
        case 'Group':
            foreach ($sonoszone as $zoneName => $_) {
                // Master-Zone (Flag "Master" = true)
                if (!empty($profile_details[0]['Player'][$zoneName][0]['Master']) &&
                    is_enabled($profile_details[0]['Player'][$zoneName][0]['Master'])) {
                    $zones[] = $zoneName;
                }

                // Member-Zonen (Flag "Member" == "true")
                if (!empty($profile_details[0]['Player'][$zoneName][0]['Member']) &&
                    $profile_details[0]['Player'][$zoneName][0]['Member'] === "true") {
                    $zones[] = $zoneName;
                }
            }
            break;

        // Single-Profil → nur der markierte Master
        case 'Single':
            foreach ($sonoszone as $zoneName => $_) {
                if (!empty($profile_details[0]['Player'][$zoneName][0]['Master']) &&
                    is_enabled($profile_details[0]['Player'][$zoneName][0]['Master'])) {
                    $zones[] = $zoneName;
                }
            }
            break;

        // NoGroup → nur der globale MASTER
        case 'NoGroup':
            if (defined('MASTER') && isset($sonoszone[MASTER])) {
                $zones[] = MASTER;
            }
            break;
    }

    // Nur gültige Zonen, Duplikate entfernen
    $zones = array_values(
        array_unique(
            array_filter($zones, function ($z) use ($sonoszone) {
                return isset($sonoszone[$z]);
            })
        )
    );

    return $zones;
}

/**
 * Ermittelt die Zonen, die für den Snapshot gesichert werden sollen.
 *
 * Logik:
 *   - Zonen aus Sound-Profil (falls profile=... gesetzt)
 *   - Master ($master) immer sichern (sofern gültig)
 *   - Wenn $_GET['member'] == 'all' → alle Zonen sichern
 *   - Sonst:
 *       - explizite Member aus $_GET['member'] (CSV) hinzufügen
 *       - bestehende Gruppierung des Masters (getGroup($master)) hinzufügen
 *       - führt eine andere beteiligte Zone selbst eine Gruppe, deren Mitglieder hinzufügen
 *
 * @return array  Array von Zonennamen (Keys aus $sonoszone)
 */
function getZonesToSaveForT2S()
{
    global $sonoszone, $master;

    $zonesToSave = [];

    // ------------------------------------------------------------------
    // 0) Zonen aus Sound-Profil (Profil-Master + Member) vorab ergänzen
    // ------------------------------------------------------------------
    if (!empty($_GET['profile'])) {
        $profileZones = getZonesFromProfileForSnapshot();
        foreach ($profileZones as $z) {
            $zonesToSave[$z] = true;
        }
    }

    // Master immer sichern, wenn vorhanden
    if (!empty($master) && isset($sonoszone[$master])) {
        $zonesToSave[$master] = true;
    }

    // member-Parameter aus dem Request auslesen (falls vorhanden)
    $rawMember   = isset($_GET['member']) ? trim($_GET['member']) : '';
    $memberParam = strtolower($rawMember);

    // ------------------------------------------------------------------
    // 1) member=all → komplette System-Sicherung
    // ------------------------------------------------------------------
    if ($memberParam === 'all') {
        foreach ($sonoszone as $zoneName => $_) {
            $zonesToSave[$zoneName] = true;
        }
        return array_keys($zonesToSave);
    }

    // ------------------------------------------------------------------
    // 2) Explizite Member-Liste (z.B. "schlafzimmer,kueche")
    //    → Namen direkt aus $_GET übernehmen, case-insensitive auflösen
    // ------------------------------------------------------------------
    if ($memberParam !== '') {
        $members = explode(',', $memberParam);
        foreach ($members as $m) {
            $m = trim($m);
            if ($m === '') {
                continue;
            }

            // Direkter Treffer?
            if (isset($sonoszone[$m])) {
                $zonesToSave[$m] = true;
                continue;
            }

            // Case-insensitive Match über alle Zonen (falls nötig)
            foreach ($sonoszone as $zname => $_) {
                if (strtolower($zname) === $m) {
                    $zonesToSave[$zname] = true;
                    break;
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // 3) Bestehende Gruppierung des Masters sichern
    //    (z.B. Kids + Duschbad schon als Gruppe vor T2S)
    // ------------------------------------------------------------------
    if (!empty($master) && isset($sonoszone[$master])) {
        $group = getGroup($master);
        if (is_array($group)) {
            foreach ($group as $z) {
                if (!empty($z) && isset($sonoszone[$z])) {
                    $zonesToSave[$z] = true;
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // 4) Gruppen sichern, die eine andere beteiligte Zone anführt
    //    (T2S löst sie auf, restoreGroupZone() setzt sie nur mit den
    //    gesicherten Daten der Mitglieder wieder zusammen)
    // ------------------------------------------------------------------
    foreach (array_keys($zonesToSave) as $zoneName) {
        if ($zoneName === $master) {
            continue;
        }
        $group = getGroup($zoneName);
        if (count($group) < 2 || $group[0] !== strtolower($zoneName)) {
            continue;
        }
        foreach ($group as $z) {
            if (isset($sonoszone[$z])) {
                $zonesToSave[$z] = true;
            }
        }
    }

    // Fallback: was hier drin ist, wird gesichert – mehr brauchen wir nicht.
    return array_keys($zonesToSave);
}

/**
 * Function : saveZonesStatus --> saves current details for each Zone
 *
 * Fast-Path:
 *   - Sichert nur die Zonen aus getZonesToSaveForT2S()
 *
 * @param   void
 * @return  array  Snapshot der relevanten Zonen
 */
function saveZonesStatus()
{
    global $sonoszone, $member, $config, $master, $sonos, $player, $actual, $time_start;

    $start  = microtime(true);
    $actual = array();

    // Ermitteln, welche Zonen überhaupt gesichert werden sollen
    $zonesToSave = getZonesToSaveForT2S();
    if (empty($zonesToSave)) {
        LOGWARN("Save_T2S.php: No valid zones found for TTS snapshot.");
        return $actual;
    }

    $zonesList = implode(',', $zonesToSave);

    LOGINF("Save_T2S.php: Snapshot will cover zones: " . $zonesList);

    // ------------------------------------------------------------------
    // Status der relevanten Zonen auslesen
    // ------------------------------------------------------------------
    foreach ($zonesToSave as $zoneName) {

        if (!isset($sonoszone[$zoneName])) {
            continue;
        }

        $player = $zoneName;

        if (empty($sonoszone[$player][0])) {
            LOGWARN("Save_T2S.php: Zone '" . $player . "' has no valid Sonos IP address and will be skipped.");
            continue;
        }

        try {
            $sonos = new SonosAccess($sonoszone[$player][0]);

            // Basic state snapshot.
            $actual[$player]['Mute']              = $sonos->GetMute($player);
            $actual[$player]['Volume']            = $sonos->GetVolume($player);
            $actual[$player]['MediaInfo']         = $sonos->GetMediaInfo($player);
            $actual[$player]['PositionInfo']      = $sonos->GetPositionInfo($player);
            $actual[$player]['TransportInfo']     = $sonos->GetTransportInfo($player);
            $actual[$player]['TransportSettings'] = $sonos->GetTransportSettings($player);
        } catch (Exception $e) {
            LOGWARN("Save_T2S.php: Could not read snapshot data for zone '" . $player . "': " . $e->getMessage());
            unset($actual[$player]);
            continue;
        }

        // Keep the coordinator semantics aligned with the current scenario master.
        $actual[$player]['Coordinator'] = $master;

        // Keep the existing grouping detection logic.
        $group = getGroup($player);
        $actual[$player]['Grouping'] = is_array($group) ? $group : array();

        // ZoneStatus (master/member/single).
        $zonestatus                    = getZoneStatus($player);
        $actual[$player]['ZoneStatus'] = $zonestatus;

        // Type detection is only relevant for master/single zones.
        if ($zonestatus != "member") {

            $posinfo = (isset($actual[$player]['PositionInfo']) && is_array($actual[$player]['PositionInfo']))
                ? $actual[$player]['PositionInfo']
                : array();
            $media = (isset($actual[$player]['MediaInfo']) && is_array($actual[$player]['MediaInfo']))
                ? $actual[$player]['MediaInfo']
                : array();

            $trackUri = isset($posinfo['TrackURI']) ? (string)$posinfo['TrackURI'] : '';
            $metadata = isset($posinfo['CurrentURIMetaData']) ? (string)$posinfo['CurrentURIMetaData'] : '';
            $upnpClass = isset($media['UpnpClass']) ? (string)$media['UpnpClass'] : '';

            if (substr($trackUri, 0, 18) == "x-sonos-htastream:") {
                $actual[$player]['Type'] = "TV";

            } elseif (substr($upnpClass, 0, 36) == "object.item.audioItem.audioBroadcast") {
                $actual[$player]['Type'] = "Radio";

            } elseif (substr($trackUri, 0, 15) == "x-rincon-stream") {
                $actual[$player]['Type'] = "LineIn";

            } elseif ($metadata === '') {
                $actual[$player]['Type'] = "Nothing";

            } else {
                $actual[$player]['Type'] = "Track";
            }
        }
    }

    // ------------------------------------------------------------------
    // Logging & Rückgabe
    // ------------------------------------------------------------------
    $elapsed = microtime(true) - $start;
    $elapsed = round($elapsed, 3);

    LOGINF("Save_T2S.php: All relevant zone settings have been saved successfully (" . $elapsed . " seconds).");

    return $actual;
}

