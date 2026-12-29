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
				const row = indicator.closest('tr');
				const room = row.querySelector('.player-zone-input');
				// true, false or "restricted": online, but outside its active hours
				const state = status[room?.value];
				const online = state === true || state === 'restricted';
				if (!online && state !== false) return;

				const kind = !online ? 'offline' : state === true ? 'online' : 'restricted';
				const label = table.dataset[`${kind}Label`];
				indicator.textContent = table.dataset[`${kind}Symbol`];
				indicator.setAttribute('aria-label', label);
				indicator.title = label;
				room.classList.toggle('zone-online', online);
				if (online) row.querySelectorAll('.player-time-cell').forEach(cell => cell.classList.toggle('player-time-outside', kind === 'restricted'));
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
