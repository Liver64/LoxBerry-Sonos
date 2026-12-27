/* Sonos4Lox - page "Rooms": shows what plays where and sends the known plugin commands (index.php?zone=...&action=...) */
(function () {
	'use strict';

	var root = document.getElementById('s4r');
	var state = null, shown = '', busy = {}, wanted = {}, hold = false, note = '', timer = 0, loading = false;

	var ICONS = {
		play: 'M8 5v14l11-7z',
		pause: 'M7 5h4v14H7zM13 5h4v14h-4z',
		previous: 'M7 6h2v12H7zM19 6v12l-9-6z',
		next: 'M15 6h2v12h-2zM5 6v12l9-6z',
		group: 'M4 5h7v14H4zM13 5h7v14h-7zM7.5 13.5a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6zm9 0a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6z',
		sound: 'M4 9v6h4l5 4V5L8 9zM15.5 8.5v7a4 4 0 0 0 0-7z',
		mute: 'M4 9v6h4l5 4V5L8 9zM20.5 9.6l-1.1-1.1-1.9 1.9-1.9-1.9-1.1 1.1 1.9 1.9-1.9 1.9 1.1 1.1 1.9-1.9 1.9 1.9 1.1-1.1-1.9-1.9z',
		music: 'M9 4v10.6A3.5 3.5 0 1 0 11 17.7V8h7V4z',
		radio: 'M20 7H9.6l7.7-3.2L16.6 2 4 7.3V20h16zM8.5 18a3.5 3.5 0 1 1 0-7 3.5 3.5 0 0 1 0 7zM18 12h-4v-2h4z',
		tv: 'M3 4h18v13H3zM8 19h8v2H8z',
		linein: 'M11 2h2v6h2v5a3 3 0 0 1-2 2.8V22h-2v-6.200A3 3 0 0 1 9 13V8h2z'
	};

	function t(key, room) { return (root.getAttribute('data-t-' + key) || '').replace('%s', room === undefined ? '' : room); }

	function el(tag, cls, text) {
		var e = document.createElement(tag);
		if (cls) { e.className = cls; }
		if (text !== undefined) { e.textContent = text; }
		return e;
	}

	/* no h2/h3: the plugin themes give them their own frame */
	function heading(level, cls, text) {
		var e = el('div', cls, text);
		e.setAttribute('role', 'heading');
		e.setAttribute('aria-level', level);
		return e;
	}

	function icon(name) {
		var ns = 'http://www.w3.org/2000/svg', s = document.createElementNS(ns, 'svg'), p = document.createElementNS(ns, 'path');
		s.setAttribute('viewBox', '0 0 24 24');
		s.setAttribute('aria-hidden', 'true');
		p.setAttribute('d', ICONS[name]);
		p.setAttribute('fill-rule', 'evenodd');
		s.appendChild(p);
		return s;
	}

	function button(name, label, key, action, disabled) {
		var b = el('button', 's4r-round');
		b.type = 'button';
		b.title = label;
		b.setAttribute('aria-label', label);
		b.setAttribute('data-role', 'none');
		b.setAttribute('data-key', key);
		b.disabled = !!disabled;
		b.appendChild(icon(name));
		b.addEventListener('click', action);
		return b;
	}

	function room(name) { return state.rooms.filter(function (r) { return r.name === name; })[0]; }
	function group(name) { return state.groups.filter(function (g) { return g.rooms.indexOf(name) >= 0; })[0]; }
	function names(g) { return g.rooms.join(' + '); }
	function title(g) { return g.title || (g.source === 'tv' || g.source === 'linein' ? t(g.source) : g.source === 'none' ? t('nothing') : ''); }
	/* why the plugin would refuse a command for this group */
	function locked(g) {
		if (g.coordinator === null) { return t('foreign'); }
		var h = room(g.coordinator).hours;
		return h ? t('hours', h[0] + ' - ' + h[1]) : '';
	}

	/* ---------- commands ---------- */

	function send(zone, action, params) {
		var q = '?zone=' + encodeURIComponent(zone) + '&action=' + action;
		Object.keys(params || {}).forEach(function (k) { q += '&' + k + '=' + encodeURIComponent(params[k]); });
		return fetch(root.getAttribute('data-api') + q, { credentials: 'same-origin' }).then(function (r) {
			if (!r.ok) { throw new Error('HTTP ' + r.status); }
		});
	}

	/* The commands do not report a result, so the page looks at the players until they show it. */
	function run(name, work, done, end) {
		if (busy[name]) { return; }
		busy[name] = true;
		note = '';
		draw(true);
		work().then(function () {
			var tries = 0;
			return (function look() {
				return load().then(function () {
					if (done() || ++tries > 4) { return; }
					return new Promise(function (go) { setTimeout(go, 700); }).then(look);
				});
			}());
		}).catch(function () { return null; }).then(function () {
			delete busy[name];
			if (!done()) { note = t('noanswer', name); }
			if (end) { end(); }
			if (name in wanted) { sendVolume(name); } else { draw(true); }
		});
	}

	function toggle(g) {
		var name = g.coordinator, play = !g.playing;
		run(name, function () { return send(name, play ? 'play' : 'pause'); }, function () {
			var now = group(name);
			return !!now && now.playing === play;
		});
	}

	function skip(g, action) {
		var name = g.coordinator, before = g.title;
		run(name, function () { return send(name, action); }, function () {
			var now = group(name);
			return !!now && now.title !== before;
		});
	}

	function mute(r) {
		var on = !r.mute;
		run(r.name, function () { return send(r.name, 'mute', { mute: on }); }, function () { return room(r.name).mute === on; });
	}

	/* A volume chosen while a command still runs is not lost: the newest one is sent afterwards. */
	function volume(r, value) {
		wanted[r.name] = value;
		if (!busy[r.name]) { sendVolume(r.name); }
	}

	function sendVolume(name) {
		var value = wanted[name];
		run(name, function () { return send(name, 'volume', { volume: value }); }, function () {
			return wanted[name] !== value || room(name).volume === value;
		}, function () {
			if (wanted[name] === value) { delete wanted[name]; }
		});
	}

	/* ---------- drawing ---------- */

	function picture(cls, src, fallback) {
		if (!src) { return fallback(); }
		var url;
		try { url = new URL(src, window.location.href); } catch (e) { return fallback(); }
		if (!/^https?:$/.test(url.protocol)) { return fallback(); }
		var i = el('img', cls);
		i.alt = '';
		i.addEventListener('error', function () { if (i.parentNode) { i.parentNode.replaceChild(fallback(), i); } });
		i.src = url.href;
		return i;
	}

	function volumeRow(r, many, off) {
		var row = el('div', 's4r-volume'), s = el('input'), o = el('output'), max = Math.max(r.max, r.volume, 1);
		row.appendChild(button(r.mute ? 'mute' : 'sound', t(r.mute ? 'unmute' : 'mute', r.name), 'mute ' + r.name, function () { mute(r); }, off || busy[r.name]));
		if (many) { row.appendChild(el('b', '', r.name)); }
		s.type = 'range';
		s.min = 0;
		s.max = max;
		s.value = r.name in wanted ? wanted[r.name] : r.volume;
		s.disabled = !!off;
		s.setAttribute('data-role', 'none');
		s.setAttribute('data-key', 'volume ' + r.name);
		s.setAttribute('aria-label', t('volume', r.name));
		function paint() { s.style.setProperty('--p', s.value / max * 100 + '%'); o.textContent = s.value; }
		paint();
		s.addEventListener('input', function () { hold = true; paint(); });
		s.addEventListener('change', function () { hold = false; volume(r, Number(s.value)); });
		row.appendChild(s);
		row.appendChild(o);
		return row;
	}

	function card(g) {
		var why = locked(g), wait = busy[g.coordinator], many = g.rooms.length > 1;
		var c = el('article', 's4r-card' + (many ? ' s4r-many' : '') + (wait ? ' s4r-busy' : ''));
		var top = el('div', 's4r-top'), about = el('div', 's4r-about'), bar = el('div', 's4r-controls'), vol = el('div', 's4r-volumes');
		c.appendChild(picture('s4r-back', g.cover, function () { return document.createTextNode(''); }));
		top.appendChild(picture('s4r-cover', g.cover, function () {
			var f = el('div', 's4r-cover');
			f.appendChild(icon(g.source === 'none' ? 'music' : g.source));
			return f;
		}));
		about.appendChild(heading(3, 's4r-names', names(g)));
		about.appendChild(el('p', 's4r-title', title(g)));
		if (g.text) { about.appendChild(el('p', 's4r-text', g.text)); }
		if (why) { about.appendChild(el('p', 's4r-text', why)); }
		if (g.source === 'music') { bar.appendChild(button('previous', t('previous'), 'previous ' + g.coordinator, function () { skip(g, 'previous'); }, why || wait || !g.previous)); }
		if (g.source === 'music' || g.source === 'radio') {
			var p = button('pause', t('pause', names(g)), 'play ' + g.coordinator, function () { toggle(g); }, why || wait);
			p.className += ' s4r-main';
			bar.appendChild(p);
		}
		if (g.source === 'music') { bar.appendChild(button('next', t('next'), 'next ' + g.coordinator, function () { skip(g, 'next'); }, why || wait || !g.next)); }
		var b = button('group', t('group', names(g)), 'group ' + g.coordinator, function () { choose(g); }, why || wait);
		b.className += ' s4r-group';
		bar.appendChild(b);
		top.appendChild(about);
		(window.matchMedia('(max-width: 480px)').matches ? top : about).appendChild(bar);
		c.appendChild(top);
		g.rooms.forEach(function (n) { vol.appendChild(volumeRow(room(n), many, why || room(n).hours)); });
		c.appendChild(vol);
		return c;
	}

	function row(name, text, image, buttons, away) {
		var li = el('li', 's4r-row' + (away ? ' s4r-away' : '')), d = el('div'), b = el('div', 's4r-buttons');
		var own = function () { var i = el('img'); i.alt = ''; i.src = root.getAttribute('data-images') + image; return i; };
		li.appendChild(own());
		d.appendChild(heading(3, 's4r-name', name));
		var p = el('p', '', text);
		p.title = text;
		d.appendChild(p);
		li.appendChild(d);
		buttons.forEach(function (x) { b.appendChild(x); });
		li.appendChild(b);
		return li;
	}

	function quiet(g) {
		var why = locked(g), wait = busy[g.coordinator], b = [];
		if (!why) {
			b.push(button('group', t('group', names(g)), 'group ' + g.coordinator, function () { choose(g); }, wait));
			if (g.source === 'music' || g.source === 'radio') {
				b.push(button('play', t('play', names(g)), 'play ' + g.coordinator, function () { toggle(g); }, wait));
				b[1].className += ' s4r-main';
			}
		}
		var li = row(names(g), why || [title(g), g.text].filter(Boolean).join(', '), room(g.rooms[0]).image, b, !!why);
		if (wait) { li.className += ' s4r-busy'; }
		return li;
	}

	function draw(force) {
		if (hold || !state) { return; }
		var now = JSON.stringify([state, note]);
		if (!force && now === shown) { return; }
		shown = now;
		var key = root.contains(document.activeElement) ? document.activeElement.getAttribute('data-key') : null;
		var out = document.createDocumentFragment();
		var hint = note || (state.off ? t('off') : '');
		if (hint) {
			var n = el('p', 's4r-note', hint);
			n.setAttribute('role', 'status');
			out.appendChild(n);
		}
		if (!state.rooms.length) {
			var a = el('a', 'lb-btn lb-btn-primary', t('add'));
			a.href = './index.cgi';
			a.setAttribute('data-role', 'none');
			out.appendChild(el('p', 's4r-lead', t('empty')));
			out.appendChild(a);
		} else {
			var play = state.groups.filter(function (g) { return g.playing; });
			var rest = state.groups.filter(function (g) { return !g.playing; });
			var away = state.rooms.filter(function (r) { return !r.online; });
			var grid = el('div', 's4r-playing');
			play.forEach(function (g) { grid.appendChild(card(g)); });
			out.appendChild(play.length ? grid : el('p', 's4r-lead', t('allquiet')));
			if (rest.length || away.length) {
				var q = el('section', 's4r-quiet'), ul = el('ul', 's4r-list');
				if (play.length) { q.appendChild(heading(2, 's4r-head', t('quiet'))); }
				rest.forEach(function (g) { ul.appendChild(quiet(g)); });
				away.forEach(function (r) { ul.appendChild(row(r.name, t('offline'), r.image, [], true)); });
				q.appendChild(ul);
				out.appendChild(q);
			}
		}
		root.textContent = '';
		root.appendChild(out);
		if (key) {
			Array.prototype.some.call(root.querySelectorAll('[data-key]'), function (e) {
				if (e.getAttribute('data-key') === key) { e.focus({ preventScroll: true }); return true; }
				return false;
			});
		}
	}

	/* ---------- group dialog ---------- */

	function choose(g) {
		var name = g.coordinator, d = el('dialog', 's4r-dialog'), f = el('form'), ul = el('ul'), foot = el('footer'), box = {};
		f.appendChild(heading(2, 's4r-head', t('grouptitle', name)));
		state.rooms.forEach(function (r) {
			if (!r.online || r.hours) { return; }
			var li = el('li'), l = el('label'), c = el('input'), other = group(r.name);
			c.type = 'checkbox';
			c.checked = g.rooms.indexOf(r.name) >= 0;
			c.disabled = r.name === name;
			c.setAttribute('data-role', 'none');
			box[r.name] = c;
			l.appendChild(c);
			l.appendChild(el('span', '', r.name));
			if (r.name === name) { l.appendChild(el('small', '', t('leads'))); }
			else if (other && other !== g && other.playing) { l.appendChild(el('small', '', title(other))); }
			li.appendChild(l);
			ul.appendChild(li);
		});
		f.appendChild(ul);
		var no = el('button', 'lb-btn', t('cancel')), yes = el('button', 'lb-btn lb-btn-primary', t('apply'));
		no.type = 'button';
		yes.type = 'submit';
		[no, yes].forEach(function (b) { b.setAttribute('data-role', 'none'); foot.appendChild(b); });
		no.addEventListener('click', function () { d.close(); });
		d.addEventListener('close', function () { d.remove(); });
		f.addEventListener('submit', function (e) {
			e.preventDefault();
			var want = Object.keys(box).filter(function (n) { return box[n].checked; });
			var add = want.filter(function (n) { return g.rooms.indexOf(n) < 0; });
			var remove = Object.keys(box).filter(function (n) { return !box[n].checked && g.rooms.indexOf(n) >= 0; });
			d.close();
			if (!add.length && !remove.length) { return; }
			run(name, function () {
				return (add.length ? send(name, 'addmember', { member: add.join(',') }) : Promise.resolve()).then(function () {
					return remove.length ? send(name, 'removemember', { member: remove.join(',') }) : null;
				});
			}, function () {
				var now = group(name);
				return !!now && add.every(function (n) { return now.rooms.indexOf(n) >= 0; }) && remove.every(function (n) { return now.rooms.indexOf(n) < 0; });
			});
		});
		f.appendChild(foot);
		d.appendChild(f);
		document.body.appendChild(d);
		d.showModal();
	}

	/* ---------- data ---------- */

	function load() {
		return fetch('./rooms.php', { credentials: 'same-origin', cache: 'no-store' }).then(function (r) {
			if (!r.ok) { throw new Error('HTTP ' + r.status); }
			return r.json();
		}).then(function (s) {
			state = s;
			if (note === t('failed')) { note = ''; }
			draw();
		});
	}

	function tick() {
		clearTimeout(timer);
		if (document.hidden) { return; }
		var next = function () { loading = false; timer = setTimeout(tick, 5000); };
		if (loading || Object.keys(busy).length) { timer = setTimeout(tick, 1000); return; }
		loading = true;
		load().catch(function () {
			note = t('failed');
			if (state) { draw(); } else { root.textContent = ''; root.appendChild(el('p', 's4r-note', note)); }
		}).then(next);
	}

	root.appendChild(el('p', 's4r-lead', t('loading')));
	document.addEventListener('visibilitychange', tick);
	tick();
}());
