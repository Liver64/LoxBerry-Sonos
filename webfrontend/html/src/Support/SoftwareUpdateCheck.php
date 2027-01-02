<?php
/**
 * Sonos4Lox CronTaskFinalization V03
 * Scheduled software update check support class. Can be called directly from cron.
 * The power signal is sent via MQTT, or via UDP if a UDP port is configured (LOXONE.UDP).
 */
if (!defined('LBHOMEDIR')) {
    require_once 'REPLACELBHOMEDIR/libs/phplib/loxberry_system.php';
}
require_once 'REPLACELBHOMEDIR/libs/phplib/loxberry_log.php';
require_once $lbphtmldir . '/src/Core/Sonos/sonosAccess.php';
require_once $lbphtmldir . '/Helper.php';
require_once $lbphtmldir . '/src/Core/CommunicationMS.php';


class S4L_SoftwareUpdateCheck
{
    private static $logName = '';
    private static $send = '';
    private static $updateFile = '/run/shm/Sonos4lox_update.json';
    private static $config = [];

    public static function run(): void
    {
        global $lbpconfigdir, $lbpdatadir, $lbphtmldir;

        ini_set('max_execution_time', '2000');
        register_shutdown_function([__CLASS__, 'shutdown']);

        echo '<PRE>';

        $configFile = $lbpconfigdir . '/s4lox_config.json';
        if (!file_exists($configFile)) {
            self::startLog();
            LOGERR('bin/SW_Update.php: The configuration file could not be loaded, the file may be disrupted. We have to abort...');
            return;
        }

        self::$config = json_decode(file_get_contents($configFile), true);
        if (!is_array(self::$config)) {
            self::startLog();
            LOGERR('bin/SW_Update.php: The configuration file could not be loaded, the file may be disrupted. We have to abort...');
            return;
        }

        if (!self::isScheduledNow()) {
            return;
        }

        self::startLog();
        LOGOK('bin/SW_Update.php: Run Updatecheck for Players');

        $sonosZones = self::$config['sonoszonen'];
        $onlineZones = self::checkZonesOn($sonosZones, $lbpdatadir . '/PlayerStatus/s4lox_on_');

        if (is_enabled(self::$config['SYSTEM']['hw_update_power'])) {
            self::$send = self::sendPowerState('1');
            LOGDEB('bin/SW_Update.php: We wait ~7 Minutes until all Players are Online...');
            sleep(400);
            // Own process: the online check ends with exit() and would stop the update as well
            exec('/usr/bin/php ' . escapeshellarg($lbphtmldir . '/src/Core/Runtime/CheckState.php') . ' >/dev/null 2>&1');
            $onlineZones = self::checkZonesOn($sonosZones, $lbpdatadir . '/PlayerStatus/s4lox_on_');
            sleep(20);
            file_put_contents(self::$updateFile, json_encode('1', JSON_PRETTY_PRINT));
        }

        self::checkAndStartUpdates($onlineZones);
    }

    private static function startLog(): void
    {
        global $lbplogdir, $lbpplugindir, $log;

        self::$logName = 'Firmware Update';
        $log = LBLog::newLog([
            'name'     => self::$logName,
            'package'  => $lbpplugindir,
            'filename' => $lbplogdir . '/update.log',
            'append'   => 1,
            'addtime'  => 1,
        ]);
        LOGSTART(self::$logName);
    }

    private static function isScheduledNow(): bool
    {
        $hour = date('H');
        $day = date('w');

        $enabled = is_enabled(self::$config['SYSTEM']['hw_update']);
        $timeMatches = self::$config['SYSTEM']['hw_update_time'] == $hour;
        $dayMatches = self::$config['SYSTEM']['hw_update_day'] == $day || self::$config['SYSTEM']['hw_update_day'] == '10';

        return $enabled && $timeMatches && $dayMatches;
    }

    private static function checkZonesOn(array $zones, string $onlinePrefix): array
    {
        $online = [];
        $offline = [];
        foreach ($zones as $zone => $data) {
            if (is_file($onlinePrefix . $zone . '.txt')) {
                $online[$zone] = $data;
            } else {
                $offline[] = $zone;
            }
        }

        $GLOBALS['zonesoffline'] = $offline;
        $GLOBALS['zonesonline'] = array_keys($online);
        return $online;
    }

    private static function checkAndStartUpdates(array $onlineZones): void
    {
        // S1 and S2 players have different firmware: one answer per generation.
        $updates = [];
        $builds = [];

        foreach ($onlineZones as $zone => $data) {
            $info = json_decode((string)@file_get_contents('http://' . $data[0] . ':1400/info'), true);
            if (!is_array($info) || !isset($info['device']['softwareVersion'])) {
                LOGWARN("bin/SW_Update.php: Player '" . $zone . "' did not return its firmware version and is skipped.");
                continue;
            }
            $generation = (string)($info['device']['swGen'] ?? '');
            $builds[$zone] = [$generation, $info['device']['softwareVersion']];
            if (isset($updates[$generation])) {
                continue;
            }

            try {
                $sonos = new SonosAccess($data[0]);
                $update = $sonos->CheckForUpdate();
                if (empty($update['build']) || empty($update['updateurl'])) {
                    LOGWARN("bin/SW_Update.php: Updatecheck for Player '" . $zone . "' returned no version; trying the next online player.");
                    continue;
                }
                $updates[$generation] = $update;
                LOGOK("bin/SW_Update.php: Updatecheck for Player '" . $zone . "' executed. Actual Version is: 'v" . $update['version'] . "' Build: '" . $update['build'] . "'");
            } catch (Exception $e) {
                LOGWARN("bin/SW_Update.php: Updatecheck for Player '" . $zone . "' failed; trying the next online player.");
            }
        }

        if (empty($updates)) {
            LOGERR('bin/SW_Update.php: Updatecheck could not be executed. No online player provided update information.');
            return;
        }

        $updateNeeded = [];
        foreach ($builds as $zone => [$generation, $currentBuild]) {
            if (!isset($updates[$generation])) {
                continue;
            }
            // Only update to a newer version, never go back.
            if (version_compare($currentBuild, $updates[$generation]['build'], '<')) {
                LOGINF("bin/SW_Update.php: Update for Player '" . $zone . "' required. Current Version is: '" . $currentBuild . "' and will be updated to: '" . $updates[$generation]['build'] . "'");
                $updateNeeded[$zone] = $updates[$generation]['updateurl'];
            } else {
                LOGDEB("bin/SW_Update.php: Update for Player '" . $zone . "' is not required. Current Version: '" . $currentBuild . "' is the most actual");
            }
        }

        if (!empty($GLOBALS['zonesoffline'])) {
            LOGWARN("bin/SW_Update.php: Updatecheck for Player '" . implode(', ', $GLOBALS['zonesoffline']) . "' could not be executed, may be they are Offline");
        }

        if (count($updateNeeded) > 0) {
            foreach ($updateNeeded as $zone => $updateUrl) {
                try {
                    $sonos = new SonosAccess($onlineZones[$zone][0]);
                    $sonos->BeginSoftwareUpdate($updateUrl);
                } catch (Exception $e) {
                    LOGERR("bin/SW_Update.php: Update for Player '" . $zone . "' could not be started: " . $e->getMessage());
                }
                sleep(1);
            }
            LOGDEB('bin/SW_Update.php: We wait 10 Minutes until all players were updated...');
            sleep(800);
            LOGOK('bin/SW_Update.php: Update for Playes Online finished successful.');
        } else {
            LOGDEB('bin/SW_Update.php: No update for Player Online are required.');
        }
    }

    private static function sendPowerState(string $value): string
    {
        global $config;

        if (!is_enabled(self::$config['LOXONE']['LoxDaten'])) {
            LOGERR('bin/SW_Update.php: You have turned on Auto Update and marked Power-On before Update, but Communication to Loxone is switched off. Please turn on!!');
            if (function_exists('notify')) {
                notify(LBPPLUGINDIR, 'Sonos4lox', 'You have turned on Auto Update and marked Power-On before Update, but Communication to Loxone is switched off. Please turn on!!', 1);
            }
            return '';
        }

        // sendUDP() reads the global configuration
        $config = self::$config;

        $state = $value == '1' ? 'On' : 'Off';
        $way = empty($config['LOXONE']['UDP']) ? 'MQTT' : 'UDP';
        $sent = $way === 'UDP' ? sendUDP($value, 'update') : sendMQTT($value, 'update');
        if (!$sent) {
            LOGERR('bin/SW_Update.php: Power ' . $state . ' could not be send to MS via ' . $way);
            return '';
        }
        LOGINF('bin/SW_Update.php: Power ' . $state . ' has been send to MS via ' . $way);

        return $value;
    }

    public static function shutdown(): void
    {
        if (self::$send === '1') {
            self::$send = self::sendPowerState('0');
        }
        @unlink(self::$updateFile);
        if (function_exists('LOGEND') && self::$logName !== '') {
            LOGEND(self::$logName);
        }
    }
}


if (PHP_SAPI === 'cli' && isset($_SERVER['SCRIPT_FILENAME']) && realpath($_SERVER['SCRIPT_FILENAME']) === __FILE__) {
    S4L_SoftwareUpdateCheck::run();
    exit(0);
}
