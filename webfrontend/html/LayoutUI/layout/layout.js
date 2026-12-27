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
	Array.prototype.forEach.call(document.querySelectorAll('#tblzonen, table[id^="tblsb_"], table[id^="tblvol_prof"]'), s4lLabelCells);
});
