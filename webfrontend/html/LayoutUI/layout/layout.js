/* Sonos4Lox - on narrow screens the tables are shown as cards (layout.css). Each cell then needs the name of its column. */
function s4lLabelCells(table) {
	var rows = Array.prototype.slice.call(table.rows);
	var head = rows.filter(function (r) { return r.cells.length > 2 && r.cells[1].tagName === 'TH'; })[0];
	if (!head) { return; }
	rows.slice(rows.indexOf(head) + 1).forEach(function (r) {
		if (r.cells.length < 3) { return; }
		Array.prototype.forEach.call(r.cells, function (c, i) {
			if (head.cells[i]) { c.setAttribute('data-label', head.cells[i].textContent.trim()); }
		});
	});
}
document.addEventListener('DOMContentLoaded', function () {
	Array.prototype.forEach.call(document.querySelectorAll('#tblzonen, #tblBasic2, table[id^="tblsb_"], table[id^="tblvol_prof"]'), s4lLabelCells);
	// a new radio station is a new row
	var add = document.getElementById('btnaddradio');
	if (add) { add.addEventListener('click', function () { setTimeout(function () { s4lLabelCells(document.getElementById('tblBasic2')); }, 50); }); }
});

document.addEventListener('DOMContentLoaded', function () {
	const table = document.getElementById('tblzonen');
	const indicators = table?.querySelectorAll('td.player-online-status [role="img"]');
	if (!indicators?.length) return;

	const endpoint = new URL('index.cgi?action=player_online_status', window.location.href);
	let refreshing = false;

	async function refreshOnlineStatus() {
		if (document.hidden || refreshing) return;
		refreshing = true;
		const controller = new AbortController();
		const timeout = setTimeout(() => controller.abort(), 5000);
		try {
			const response = await fetch(endpoint, { cache: 'no-store', signal: controller.signal });
			if (!response.ok) return;
			const status = await response.json();
			if (!status || typeof status !== 'object') return;

			indicators.forEach(indicator => {
				const room = indicator.closest('tr').querySelector('.player-zone-input');
				const online = status[room?.value];
				if (typeof online !== 'boolean') return;

				const label = online ? table.dataset.onlineLabel : table.dataset.offlineLabel;
				indicator.textContent = online ? table.dataset.onlineSymbol : table.dataset.offlineSymbol;
				indicator.setAttribute('aria-label', label);
				indicator.title = label;
				room.classList.toggle('zone-online', online);
			});
		} catch {
			// Preserve the last displayed status when a refresh fails.
		} finally {
			clearTimeout(timeout);
			refreshing = false;
		}
	}

	refreshOnlineStatus();
	setInterval(refreshOnlineStatus, 10000);
	document.addEventListener('visibilitychange', refreshOnlineStatus);
});
