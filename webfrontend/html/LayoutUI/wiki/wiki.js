// Sonos4Lox - page "Wiki": table of contents, search, links and copy buttons.
// Without this script all texts can still be read and opened.
(() => {
	const root = document.getElementById('s4w');
	if (!root) return;
	const all = (selector, from = root) => [...from.querySelectorAll(selector)];
	const items = all('.s4w-item');
	const chapters = all('.s4w-chapter');
	const toc = document.getElementById('s4w-toc');
	const search = document.getElementById('s4w-search');
	const narrow = matchMedia('(max-width: 1179px)');

	// Next to the texts the contents are always useful, above them only on request.
	toc.open = !narrow.matches;
	all('.s4w-host').forEach((place) => { place.textContent = root.dataset.host; });

	// Every example gets a button to copy it.
	const button = document.getElementById('s4w-copy').content.firstElementChild;
	all('.s4w pre').filter((pre) => pre.textContent.startsWith('/plugins/')).forEach((pre) => {
		const line = document.createElement('div');
		line.className = 's4w-line';
		pre.replaceWith(line);
		line.append(pre, button.cloneNode(true));
	});
	async function copy(source) {
		const text = source.previousElementSibling;
		let done = false;
		// The clipboard only exists with HTTPS, most LoxBerrys use HTTP.
		if (navigator.clipboard) done = await navigator.clipboard.writeText(text.textContent).then(() => true, () => false);
		if (!done) {
			getSelection().selectAllChildren(text);
			done = document.execCommand('copy');
		}
		if (!done) return;
		const label = button.textContent;
		source.textContent = root.dataset.tCopied;
		setTimeout(() => { source.textContent = label; }, 1500);
	}

	function here(chapter) {
		all('.s4w-toc-chapter').forEach((entry) => {
			const active = entry.dataset.chapter === chapter.id;
			entry.classList.toggle('s4w-here', active);
			if (active) entry.open = true;
		});
	}
	function show(id) {
		const target = id && document.getElementById(id);
		if (!target || !root.contains(target)) return false;
		if (target.closest('[hidden]')) { search.value = ''; filter(); }
		if (target.matches('.s4w-item')) target.open = true;
		here(target.closest('.s4w-chapter'));
		target.scrollIntoView({ block: 'start' });
		(target.querySelector('summary') || target).focus({ preventScroll: true });
		return true;
	}

	function filter() {
		const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
		const matches = (node) => words.every((word) => node.textContent.toLowerCase().includes(word));
		chapters.forEach((chapter) => {
			const parts = all('.s4w-item', chapter);
			parts.forEach((item) => { item.hidden = !matches(item); });
			const table = chapter.querySelector(':scope > .s4w-scroll');
			chapter.hidden = words.length > 0 && parts.every((item) => item.hidden) && !(table && matches(table));
		});
		all('.s4w-toc-chapter').forEach((entry) => {
			entry.hidden = document.getElementById(entry.dataset.chapter).hidden;
			entry.open = words.length > 0 && !entry.hidden;
			all('li', entry).forEach((line) => {
				const target = document.getElementById(line.firstElementChild.hash.slice(1));
				line.hidden = target.hidden;
			});
		});
		document.getElementById('s4w-none').hidden = chapters.some((chapter) => !chapter.hidden);
		if (words.length) toc.open = true;
	}
	search.addEventListener('input', filter);

	// jQuery Mobile would load a link inside the page as a new page.
	root.addEventListener('click', (event) => {
		const link = event.target.closest('a[href^="#"]');
		const pressed = event.target.closest('button');
		if (link) {
			event.preventDefault();
			event.stopPropagation();
			if (narrow.matches && toc.contains(link)) toc.open = false;
			if (show(link.hash.slice(1))) history.replaceState(history.state, '', link.hash);
		} else if (pressed && pressed.matches('.s4w-copy')) {
			copy(pressed);
		} else if (pressed && pressed.dataset.open) {
			items.forEach((item) => { item.open = pressed.dataset.open === '1'; });
		}
	});

	// jQuery Mobile scrolls to the top once the page is ready, so wait for that.
	const wanted = location.hash.slice(1);
	if (wanted) addEventListener('load', () => setTimeout(show, 200, wanted));
})();
