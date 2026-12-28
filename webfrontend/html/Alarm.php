<?php

/**
* Submodul: Alarm
* Version: LOG_NORMALIZATION_V01_2026_06_19
*
**/


/**
* Function: s4lox_find_alarm --> get the index of an alarm by its ID
*
* @param: list of alarms, alarm ID
* @return: index or false
**/
function s4lox_find_alarm($alarms, $id) {

	// Compare the ID only. Volume, for example, can have the same value.
	foreach ($alarms as $key => $value) {
		if (isset($value['ID']) && (string)$value['ID'] === (string)$id) {
			return $key;
		}
	}
	return false;
}


/**
* Function: s4lox_set_alarm_state --> turn one alarm on or off, all other values stay as they are
*
* @param: Sonos player, alarm as returned by ListAlarms(), 1 = on / 0 = off
* @return: true if the player accepted the change
**/
function s4lox_set_alarm_state($sonos, $alarm, $enabled) {

	try {
		$sonos->UpdateAlarm($alarm['ID'], $alarm['StartTime'], $alarm['Duration'], $alarm['Recurrence'],
		$enabled, $alarm['RoomUUID'], $alarm['ProgramURI'], $alarm['ProgramMetaData'],
		$alarm['PlayMode'], $alarm['Volume'], $alarm['IncludeLinkedZones']);
	} catch (Exception $e) {
		LOGERR("Alarm.php: Sonos alarm ID '".$alarm['ID']."' could not be changed: ".$e->getMessage());
		return false;
	}
	return true;
}


/**
* Function: turn_off_alarms --> turns off all Sonos alarms
*
* @param: empty
* @return: disabled alarms
**/
function turn_off_alarms() {
	global $sonoszone, $master, $psubfolder, $home, $alarm_off_file;
	
	$sonos = new SonosAccess($sonoszone[$master][0]);
	$alarm = $sonos->ListAlarms();
	$backup = $alarm;
	
	// If the alarms are already turned off, the backup file knows which ones have been on before.
	$saved = is_file($alarm_off_file) ? json_decode(file_get_contents($alarm_off_file), TRUE) : null;
	if (is_array($saved)) {
		foreach ($backup as $key => $value) {
			$savedkey = s4lox_find_alarm($saved, $value['ID']);
			if ($savedkey !== false && $saved[$savedkey]['Enabled'] == 1) {
				$backup[$key]['Enabled'] = $saved[$savedkey]['Enabled'];
			}
		}
	}
	if (file_put_contents($alarm_off_file, json_encode($backup, JSON_PRETTY_PRINT)) === false) {
		LOGERR("Alarm.php: Sonos alarms have not been turned off because the backup file could not be written.");
		return;
	}
	
	$failed = 0;
	foreach ($alarm as $value) {
		if ($value['Enabled'] == 1 && !s4lox_set_alarm_state($sonos, $value, 0)) {
			$failed++;
		}
	}
	if ($failed > 0) {
		LOGWARN("Alarm.php: ".$failed." Sonos alarm(s) could not be turned off.");
		return;
	}
	LOGOK("Alarm.php: All Sonos alarms have been turned off.");
}


/**
* Function: restore_alarms --> turns on all previous saved Sonos alarms
*
* @param: empty
* @return: disabled alarms
**/
function restore_alarms() {
	global $sonos, $sonoszone, $psubfolder, $home, $master, $alarm_off_file;
	
	$saved = is_file($alarm_off_file) ? json_decode(file_get_contents($alarm_off_file), TRUE) : null;
	if (!is_array($saved)) {
		LOGERR("Alarm.php: Sonos alarms could not be restored because the backup file could not be opened.");
		exit;
	}
	
	$sonos = new SonosAccess($sonoszone[$master][0]);
	$alarm = $sonos->ListAlarms();
	$failed = 0;
	foreach ($saved as $value) {
		if ($value['Enabled'] != 1) {
			continue;
		}
		$key = s4lox_find_alarm($alarm, $value['ID']);
		if ($key === false) {
			LOGWARN("Alarm.php: Sonos alarm ID '".$value['ID']."' does not exist anymore and has been skipped.");
			continue;
		}
		if ($alarm[$key]['Enabled'] != 1 && !s4lox_set_alarm_state($sonos, $alarm[$key], 1)) {
			$failed++;
		}
	}
	if ($failed > 0) {
		LOGWARN("Alarm.php: ".$failed." Sonos alarm(s) could not be restored. The backup file has been kept, please try again.");
		return;
	}
	@unlink($alarm_off_file);
	LOGOK("Alarm.php: Previously saved Sonos alarms have been restored.");
		
}



/**
* Function: sleeptimer --> setzt einen Sleeptimer
*
* @param: empty
* @return: 
**/
function sleeptimer() {
	
	global $sonoszone, $master;
	
	if(isset($_GET['timer']) && is_numeric($_GET['timer']) && $_GET['timer'] > 0 && $_GET['timer'] <= 120) {
		$timer = $_GET['timer'];
		if($_GET['timer'] < 10) {
			$hours = "00";
			$minutes = "0".$_GET['timer'];
			$seconds = "00";
		} else if ($_GET['timer'] > 60) {
			$hours = "0".intval($timer / 60);
			$minutes = intval($timer % 60);
			if ($minutes < 10)  {
				$minutes = "0".$minutes;
			} else {
				$minutes;
			}
			$seconds = "00";
		} else {
			$hours = "00";
			$minutes = $_GET['timer'];
			$seconds = "00";
		}
		# a grouped player rejects the timer, only the group master accepts it
		$sonos = new SonosAccess($sonoszone[checkifmaster($master)][0]);
		$sonos->SetSleeptimer($hours, $minutes, $seconds);
		LOGOK("Alarm.php: Sleep timer has been switched on. Time to sleep for zone '".$master."' is '".$timer."' minute(s).");
	} else {
		LOGWARN('Alarm.php: The entered time is not correct. Please use minutes between 1 and 120.');
	}
}


/**
* Function: delay --> verzögert die Ausführung des Scriptes
*
* @param: empty
* @return: 
**/
function delay() {
	
	global $sonoszone, $master;
	
	if(isset($_GET['wait']) && is_numeric($_GET['wait']) && $_GET['wait'] > 0 && $_GET['wait'] <= 900) {
		$timer = $_GET['wait'];
		$sonos = new SonosAccess($sonoszone[$master][0]);
		sleep($timer);
		LOGOK("Alarm.php: Delay for zone '".$master."' finished after '".$timer."' second(s).");
	} else {
		LOGWARN('Alarm.php: The entered delay is not correct. Please use seconds between 1 and 900.');
	}
}


/**
* Function: turn_off_alarm --> disable specific Sonos alarms
*
* @param: empty
* @return: disable alarm
**/
function turn_off_alarm() {
	
	global $master, $sonoszone, $lbpdatadir, $psubfolder, $home, $single_alarm_off;
	
	$alarmid = $_GET['id'];
	$single_alarm_off = $lbpdatadir."/s4lox_alarm_ID_".$alarmid."_off.json";				// path/file for specific Alarm turned off
	$sonos = new SonosAccess($sonoszone[$master][0]);
	$alarm = $sonos->ListAlarms();
	foreach ($alarm as $key => $value)    {
		$rinc = $value['RoomUUID'];
		$search = recursive_array_search($rinc, $sonoszone);
		if ($search === false)    {
			$alarm[$key]['Room'] = "NO ROOM";
		} else {
			$alarm[$key]['Room'] = $search;
		}
	}
	if (file_put_contents($single_alarm_off, json_encode($alarm, JSON_PRETTY_PRINT)) === false) {
		LOGERR("Alarm.php: Sonos alarm ID '".$alarmid."' has not been turned off because the backup file could not be written.");
		return;
	}
	LOGOK("Alarm.php: Alarm backup file has been saved.");
	$alarmi = str_replace(' ','',$alarmid); 
	$alarmarr = explode(',', $alarmi);
	foreach ($alarmarr as $alarmid)  {
		$arrid = s4lox_find_alarm($alarm, $alarmid);
		if ($arrid === false) {
			LOGWARN("Alarm.php: The entered alarm ID 'ID=".$alarmid."' seems to be invalid. Please run '...action=listalarms' in the browser and check your syntax.");
			continue;
		}
		if (!s4lox_set_alarm_state($sonos, $alarm[$arrid], 0)) {
			continue;
		}
		LOGOK("Alarm.php: Sonos alarm ID '".$alarmid."' for player '".$alarm[$arrid]['Room']."' has been turned off.");
	}
}


/**
* Function: restore_alarm --> enable specific Sonos alarms
*
* @param: empty
* @return: enable alarm
**/
function restore_alarm() {
	
	global $sonoszone, $psubfolder, $lbpdatadir, $home, $master, $single_alarm_off;
	
	$alarmid = $_GET['id'];
	$single_alarm_off = $lbpdatadir."/s4lox_alarm_ID_".$alarmid."_off.json";				// path/file for specific Alarm turned off
	if (!file_exists($single_alarm_off))   {
		LOGERR("Alarm.php: File for alarm ID '".$alarmid."' does not exist. The request was aborted.");
		exit(1);
	}
	$sonos = new SonosAccess($sonoszone[$master][0]);
	$alarm = $sonos->ListAlarms();
	$failed = 0;
	$alarmi = str_replace(' ','',$alarmid); 
	$alarmarr = explode(',', $alarmi);
	foreach ($alarmarr as $alarmid)  {
		$arrid = s4lox_find_alarm($alarm, $alarmid);
		if ($arrid === false) {
			LOGWARN("Alarm.php: The entered alarm ID 'ID=".$alarmid."' seems to be invalid. Please run '...action=listalarms' in the browser and check your syntax.");
			continue;
		}
		if (!s4lox_set_alarm_state($sonos, $alarm[$arrid], 1)) {
			$failed++;
			continue;
		}
		$room = recursive_array_search($alarm[$arrid]['RoomUUID'], $sonoszone);
		LOGOK("Alarm.php: Sonos alarm ID '".$alarmid."' for player '".($room === false ? "NO ROOM" : $room)."' has been enabled.");
	}
	if ($failed > 0) {
		LOGWARN("Alarm.php: ".$failed." Sonos alarm(s) could not be enabled. The backup file has been kept, please try again.");
		return;
	}
	@unlink($single_alarm_off);
}



?>