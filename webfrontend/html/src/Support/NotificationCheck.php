<?php
/**
 * Remove obsolete notifications about the retired T2S player selection.
 */

if (!defined('LBHOMEDIR')) {
    require_once 'REPLACELBHOMEDIR/libs/phplib/loxberry_system.php';
}

require_once 'REPLACELBHOMEDIR/libs/phplib/loxberry_log.php';

class S4L_NotificationCheck
{
    /**
     * Close existing German/English T2S selection hints during an upgrade.
     *
     * @return int Exit code.
     */
    public static function run(): int
    {
        $notifications = LBLog::get_notifications(LBPPLUGINDIR, 'Sonos');
        if (!is_array($notifications)) {
            echo '<ERROR> Existing Sonos notifications could not be loaded' . PHP_EOL;
            return 1;
        }

        $handlerUrl = 'http://localhost:' . lbwebserverport()
            . '/admin/system/ajax/ajax-notification-handler.cgi';
        $removed = 0;
        foreach ($notifications as $notification) {
            $message = (string) ($notification['CONTENTRAW'] ?? '');
            // Match only the retired hint, including notifications stored before this upgrade.
            if (!preg_match("/^(?:Bitte in der Spalte 'T2S' mind\\. einen Player|Please mark in Column 'T2S' at least ONE Player)/", $message)
                || empty($notification['KEY'])) {
                continue;
            }

            $context = stream_context_create([
                'http' => [
                    'method' => 'POST',
                    'header' => "Content-type: application/x-www-form-urlencoded\r\n",
                    'content' => http_build_query([
                        'action' => 'notify-deletekey',
                        'value' => $notification['KEY'],
                    ]),
                    'timeout' => 5,
                ],
            ]);
            if (@file_get_contents($handlerUrl, false, $context) === false) {
                echo '<ERROR> Obsolete T2S selection hint could not be removed' . PHP_EOL;
                return 1;
            }
            $removed++;
        }

        echo '<OK> Removed obsolete T2S selection hints: ' . $removed . PHP_EOL;
        return 0;
    }
}

if (PHP_SAPI === 'cli' && realpath($_SERVER['SCRIPT_FILENAME']) === __FILE__) {
    exit(S4L_NotificationCheck::run());
}
