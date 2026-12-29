<?php

/**
* Submodul: Info
*
**/

/**
/* Funktion : info --> zeigt visuelle Informationen bzlg. Titel/Sender an
/*
/* @param: 	empty
/* @return: 
**/	

function info()  {
	global $sonos;
	
    $PositionInfo = $sonos->GetPositionInfo();
	$GetMediaInfo = $sonos->GetMediaInfo();
	$radio = $sonos->RadiotimeGetNowPlaying();
	$title = $PositionInfo["title"];
	$album = $PositionInfo["album"];
	$artist = $PositionInfo["artist"];
	$albumartist = $PositionInfo["albumArtist"];
	$reltime = $PositionInfo["RelTime"];
	$bild = $PositionInfo["albumArtURI"];
	$streamContent = $PositionInfo["streamContent"];
	if($sonos->GetTransportInfo() == 1 )  {
		# Play
		$status = 'Play';
	} else {
		# Pause
		$status = 'Pause';
	}  
	if($PositionInfo["albumArtURI"] == '')  {
		# Kein Cover - Dann Radio Cover
		$bild = $radio["logo"];
	}
	if($PositionInfo["albumArtURI"] == '')  {
		# Kein Title - Dann Radio Title
		$title = $GetMediaInfo["title"];
	}   
	if($PositionInfo["album"] == '')  {
		# Kein Album - Dann Radio Stream Info
		$album = $PositionInfo["streamContent"];
	}  
	echo'
		cover: <tab>' . $bild . '<br>   
		title: <tab>' . $title . '<br>
		album: <tab>' . $album . '<br>
		artist: <tab>' . $artist . '<br>
		time: <tab>' . $reltime . '<br>
		status: <tab>' . $status . '<br>
		';
}
      

/**
/* Funktion : cover --> zeigt visuelle Informationen bzgl. Cover an
/*
/* @param: 	empty
/* @return: 
**/	

function cover() {
	global $sonos;

	$PositionInfo = $sonos->GetPositionInfo();
	$radio = $sonos->RadiotimeGetNowPlaying();
	$bild = $PositionInfo["albumArtURI"];
	if($PositionInfo["albumArtURI"] == '')  {
		# Kein Cover - Dann Radio Cover
		$bild = $radio["logo"];
	}
	echo' ' . $bild . ' ';
}
		

/**
/* Funktion : titel --> zeigt Titel Informationen an
/* 
/* @param: 	empty
/* @return: 
**/	
		
function title()  {
	global $sonos;
	
	$PositionInfo = $sonos->GetPositionInfo();
	$GetMediaInfo = $sonos->GetMediaInfo();
	$radio = $sonos->RadiotimeGetNowPlaying();
	$title = $PositionInfo["title"];
	if($PositionInfo["albumArtURI"] == '')  {
		# Kein Title - Dann Radio Title
		$title = $GetMediaInfo["title"];
	}
	echo' ' . $title . ' ';
}



/**
/* Funktion : artist --> zeigt Artist Informationen an
/*
/* @param: 	empty
/* @return: 
**/	
		
function artist()  {
	global $sonos;
	
	$PositionInfo = $sonos->GetPositionInfo();
	$GetMediaInfo = $sonos->GetMediaInfo();
	$title = $PositionInfo["title"];
	$album = $PositionInfo["album"];
	$artist = $PositionInfo["artist"];
	$albumartist = $PositionInfo["albumArtist"];
	$reltime = $PositionInfo["RelTime"];
	$bild = $PositionInfo["albumArtURI"];
	echo' ' . $artist . ' ';      
}
		
/**
/* Funktion : album --> zeigt Album Informationen an
/*
/* @param: 	empty
/* @return: 
**/	
		 
function album()  {
	global $sonos;
	
	$PositionInfo = $sonos->GetPositionInfo();
	$GetMediaInfo = $sonos->GetMediaInfo();
	$radio = $sonos->RadiotimeGetNowPlaying();
	$album = $PositionInfo["album"];
	if($PositionInfo["album"] == '')  {
		# Kein Album - Dann Radio Stream Info
		$album = $PositionInfo["streamContent"];
	}
	echo'' . $album . '';
}


/**
/* Funktion : titelinfo --> zeigt Informationen bzgl. Tiel/Interpret etc. an
/*
/* @param: 	empty
/* @return: 
**/	
		
function titelinfo()  {
	global $sonos;
	
	if($debug == 1) {
		#echo debug();
	}
	$PositionInfo = $sonos->GetPositionInfo();
	$GetMediaInfo = $sonos->GetMediaInfo();
	$title = $PositionInfo["title"];
	$album = $PositionInfo["album"];
	$artist = $PositionInfo["artist"];
	$albumartist = $PositionInfo["albumArtist"];
	$reltime = $PositionInfo["RelTime"];
	$bild = $PositionInfo["albumArtURI"];
		echo'
			<table>
				<tr>
					<td><img src="' . $bild . '" width="200" height="200" border="0"></td>
					<td>
					Titel: ' . $title . '<br><br>
					Album: ' . $album . '<br><br>
					Artist: ' . $artist . '</td>
				</tr>
				<tr>
				<td>
					<a href="'.$_SERVER['SCRIPT_NAME'].'?zone='.$master.'&action=previous" target="_blank">Back</a>
					<a href="'.$_SERVER['SCRIPT_NAME'].'?zone='.$master.'&action=play" target="_blank">Cancel</a>
					<a href="'.$_SERVER['SCRIPT_NAME'].'?zone='.$master.'&action=pause" target="_blank">Pause</a>
					<a href="'.$_SERVER['SCRIPT_NAME'].'?zone='.$master.'&action=stop" target="_blank">Stop</a>
					<a href="'.$_SERVER['SCRIPT_NAME'].'?zone='.$master.'&action=next" target="_blank">Next</a>
					</table>
				';
}


/**
/* Funktion : s4lox_info_log_tail --> liefert das Ende einer Protokolldatei
/*
/* @param: 	Datei
/* @return: Text
**/	

function s4lox_info_log_tail($file)  {
	
	if (!is_readable($file))  {
		return "";
	}
	return (string)file_get_contents($file, false, null, max(0, filesize($file) - 500000));
}


/**
/* Funktion : debugInfo --> erstellt notwendige Informationen zum debugging
/*
/* @param: 	empty
/* @return: 
**/	

function debugInfo()     {
	
	global $config, $sonoszone, $master, $lbversion, $plugindata, $level, $ms, $heute, $lbpdatadir, $debuggingfile, $lbplogdir, $folfilePlOn, $lbhomedir;
	
	require_once __DIR__ . '/src/Support/Xml/XmlToArray.php';
	
	$debugconfig = $config;
	
	$context = stream_context_create(array('http' => array('timeout' => 3)));
	$sw = @file_get_contents("http://".$sonoszone[$master][0].":1400/xml/device_description.xml", false, $context);
	$swv = $sw ? simplexml_load_string($sw) : false;
	
	$debugconfig['GENERAL']['Loxberry Version'] = $lbversion;
	$debugconfig['GENERAL']['Loxberry IPv4'] = LBSystem::get_localip();
	$debugconfig['GENERAL']['Plugin Version'] = $plugindata['PLUGINDB_VERSION'] ?? '';
	$debugconfig['GENERAL']['Sonos Version'] = $swv ? (string)$swv->device->displayVersion : '';
	$debugconfig['GENERAL']['Plugin Loglevel'] = $level;
	$debugconfig['GENERAL']['Installed Plugins'] = array();
	foreach (LBSystem::get_plugins() as $plugin)    {
		$debugconfig['GENERAL']['Installed Plugins'][] = $plugin['PLUGINDB_TITLE'] ?? '';
	}
	
	# Personal data and settings which are not required for the analysis
	unset($debugconfig['LOCATION']);
	$remove = array(
		'MP3'     => array('volumeup', 'volumedown', 'cachesize', 'MP3store'),
		'SYSTEM'  => array('httpinterface', 'httpsinterface', 'checkt2s', 'smbinterface', 'hw_update_day', 'hw_update_power',
						   'hw_update_time', 'path', 'ttspath'),
		'TTS'     => array('phonemute', 'volrampto', 'audiocodec', 'sleeptimegong', 'lamePath', 'rampto', 'correction', 'regionms',
						   'hostip', 'apikeys', 'secretkeys', 'API-key', 'secret-key', 'responsivevoice_key'),
		'VARIOUS' => array('phonestop', 'donate', 'CALDav2', 'CALDavMuell', 'cron'),
	);
	foreach ($remove as $section => $keys)    {
		foreach ($keys as $key)    {
			unset($debugconfig[$section][$key]);
		}
	}
	# Never write the keys itself
	foreach (array('apikey', 'secretkey') as $key)    {
		$debugconfig['TTS'][$key] = empty($config['TTS'][$key]) ? "" : "entered";
	}
	
	$engines = array(
		'1001' => 'Voice RSS',
		'4001' => 'AWS Polly',
		'6001' => 'Responsive Voice',
		'8001' => 'Google Cloud',
		'9001' => 'MS Azure',
		'9011' => 'ElevenLabs',
		'9012' => 'Piper',
	);
	$debugconfig['TTS']['t2s_engine'] = $engines[$config['TTS']['t2s_engine'] ?? ''] ?? "No TTS Provider selected";
	
	foreach (($config['sonoszonen'] ?? array()) as $zonepl => $val)    {
		$debugconfig['sonoszonen'][$zonepl] = array(
			'STATUS'       => is_file($folfilePlOn.$zonepl.".txt") ? "Online" : "Offline",
			'T2S SELECTED' => is_enabled($val[6] ?? '') ? "Yes" : "No",
			'MODEL NO'     => $val[7] ?? '',
			'PLAYER TYPE'  => $val[2] ?? '',
			'SOUNDBAR'     => ($val[13] ?? '') == "SB" ? "Yes" : "No",
			'SUB'          => ($val[8] ?? '') == "SUB" ? "Yes" : "No",
			'SURROUND'     => ($val[10] ?? '') == "SUR" ? "Yes" : "No",
			'AUDIO'        => is_enabled($val[11] ?? '') ? "Yes" : "No",
			'VOICE'        => is_enabled($val[12] ?? '') ? "Yes" : "No",
			'ACTIVE FROM'  => $val[15] ?? '',
			'ACTIVE TO'    => $val[16] ?? '',
		);
	}
	
	foreach (array('announceradio', 'announceradio_always', 'volmax') as $key)    {
		$debugconfig['VARIOUS'][$key] = is_enabled($config['VARIOUS'][$key] ?? '') ? "enabled" : "disabled";
	}
	
	$debugconfig['LOXONE'] = array(
		'Miniserver' => empty($ms) ? "Not available" : "available",
		'LoxDaten'   => is_enabled($config['LOXONE']['LoxDaten'] ?? '') ? "enabled" : "disabled",
	);
	if ($debugconfig['LOXONE']['LoxDaten'] == "enabled")    {
		$debugconfig['LOXONE']['LoxDatenProtocol'] = is_enabled($config['LOXONE']['LoxDatenMQTT'] ?? '') ? "MQTT" : "UDP";
	}
	
	foreach (identSB($sonoszone, $folfilePlOn) as $key => $value)   {
		$debugconfig['SOUNDBARS']['TV_MONITOR_STATUS'] = $config['VARIOUS']['tvmon'] ?? '';
		$debugconfig['SOUNDBARS']['START_TIME'] = $config['VARIOUS']['starttime'] ?? '';
		$debugconfig['SOUNDBARS']['END_TIME'] = $config['VARIOUS']['endtime'] ?? '';
		try {
			$soundbar = new SonosAccess($sonoszone[$key][0]);
			$autoplay = $soundbar->GetAutoplayRoomUUID();
			$room = is_array($autoplay) ? ($autoplay['RoomUUID'] ?? '') : $autoplay;
			$debugconfig['SOUNDBARS'][$key]['AUTOPLAY'] = empty($room) ? "Off" : "On";
			$debugconfig['SOUNDBARS'][$key]['AUTOPLAY_LINKED_ZONES'] = $soundbar->GetAutoplayLinkedZones() ? "On" : "Off";
		} catch (Exception $e) {
			LOGWARN("Info.php: TV Autoplay settings of player '".$key."' could not be read: ".$e->getMessage());
		}
		$tv = $config['sonoszonen'][$key][14] ?? array();
		$tv = is_array($tv) ? $tv : array();
		$debugconfig['SOUNDBARS'][$key]['DETAILS'] = array(
			'NIGHT_FROM_TIME' => $tv['fromtime'] ?? '',
			'SUB_LEVEL'       => $tv['tvmonnightsublevel'] ?? '',
			'SUBWOOFER'       => $tv['tvmonnightsub'] ?? '',
			'NIGHT_MODE'      => $tv['tvmonnight'] ?? '',
			'SPEECH_MODE'     => $tv['tvmonspeech'] ?? '',
			'SURROUND'        => $tv['tvmonsurr'] ?? '',
			'TV_VOLUME'       => $tv['tvvol'] ?? '',
			'ZONE_STATUS'     => $tv['usesb'] ?? '',
		);
	}
	
	$debugconfig['SNAPSHOT CURRENT'] = saveZonesStatus();
	
	try {
		$player = new SonosAccess($sonoszone[$master][0]);
		$xml = $player->GetZoneStates();
		$states = (is_string($xml) && $xml !== '') ? XmlToArray::convert($xml) : array();
		$debugconfig['ZONE INFOS'] = $states['ZoneGroupState']['ZoneGroups']['ZoneGroup'] ?? array();
	} catch (Exception $e) {
		LOGWARN("Info.php: Group information could not be read: ".$e->getMessage());
	}
	
	# With parameter 'debug' the current request has its own log file
	$logfile = isset($_GET['debug']) ? "s4lox_debug_".$heute.".log" : "sonos.log";
	$debugconfig['SONOS_LOG'] = s4lox_info_log_tail($lbplogdir."/".$logfile);
	$debugconfig['PHP_LOG'] = s4lox_info_log_tail($lbhomedir."/log/system_tmpfs/apache2/php.log");
	
	# Anonymize last digits of local IP addresses
	$text = preg_replace('/(?<!\d)((?:10|127)\.\d+\.\d+|192\.168\.\d+|172\.(?:1[6-9]|2\d|3[01])\.\d+)\.\d+(?!\d)/', '$1.xxx', print_r($debugconfig, true));
	if (file_put_contents($debuggingfile, $text) === false)    {
		LOGERR("Info.php: Debug file '".$debuggingfile."' could not be written.");
		echo "Debug file could not be written. Please check the log.";
		return;
	}
	echo "A full snapshot of your system/command has been executed...<br><br>";
	echo "Please check debug file 's4lox_debug_config.json' in '$lbpdatadir' for further analysis! API keys have been removed and local IP addresses have been shortened.<br>";
	echo "Please check the file for personal data like room names before you post it into the Forum.";
	
}

/**
/* Funktion : batteryinfo --> zeigt Informationen bzgl. Ladestatus ROAM oder MOVE an
/*
/* @param: 	empty
/* @return: 
**/	
		
function batteryinfo()  {
	
	global $sonoszone;
	
	$abbr = "batt";
	foreach ($sonoszone as $zone => $player) {
		$src = $sonoszone[$zone][7];
		$ip = $sonoszone[$zone][0];
		$stype = $sonoszone[$zone][2];
		
		# only check MOVE or ROAM devices
		if ($src == "S27" or $src == "S17")   {
			LOGDEB('info.php: Mobile Player "'.$src.' - '.$stype.'" called "'.$zone.'" has been found.');
			$port = 1400;
			$timeout = 3;
			$handle = @stream_socket_client("$ip:$port", $errno, $errstr, $timeout);
			# if Online check battery status
			if($handle) {
				# get battery status
				$url = "http://".$ip.":1400/status/batterystatus";
				$xml = simpleXML_load_file($url);
				$batlevel = $xml->LocalBatteryStatus->Data[1];
				#echo 'The battery level of "'.$zone.'" is about '.$batlevel.'%. Please charge your device!';
				sendInfoMS($abbr, $zone, $batlevel);
			}
		}
	}
}






?>
