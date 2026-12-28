/* Tooltips of all plugin pages. Included by main.js and profiles.js. */

/**
 * getSonosTooltipStyle()
 * -----------------------------------------------------------------------------
 * Returns the inline tooltip style for the currently effective Sonos theme.
 * This is intentionally handled here and not as a CSS override because many
 * tooltips are generated as inline HTML snippets with their own base style.
 *
 * SonosThemeSelector V07:
 * - liquid-glass: light blue background with black text
 * - classic-mac: white background with black text
 * - all other themes: plugin green background with white text
 */
function getSonosTooltipStyle() {
	var body = document.body;
	var isLiquidGlass = !!(body && body.classList && body.classList.contains('theme-liquid-glass'));
	var isClassicMac = !!(body && body.classList && body.classList.contains('theme-classic-mac'));

	if (isLiquidGlass) {
		return {
			background: '#8fc7ff',
			color: '#000000',
			border: 'none',
			borderRadius: '6px',
			boxShadow: '0 2px 10px rgba(0,0,0,0.18)',
			arrowColor: '#8fc7ff'
		};
	}

	if (isClassicMac) {
		return {
			background: '#ffffff',
			color: '#000000',
			border: '2px solid #000000',
			borderRadius: '0',
			boxShadow: '2px 2px 0 #000000',
			arrowColor: '#ffffff'
		};
	}

	return {
		background: '#6dac20',
		color: '#ffffff',
		border: 'none',
		borderRadius: '6px',
		boxShadow: '0 2px 10px rgba(0,0,0,0.18)',
		arrowColor: '#6dac20'
	};
}

let anchoredSonosTooltip;

function positionSonosTooltip() {
	if (!anchoredSonosTooltip) return;
	const { element, anchor } = anchoredSonosTooltip;
	if (!anchor.isConnected) {
		hideSonosTooltip();
		return;
	}
	const rect = anchor.getBoundingClientRect();
	const gap = 8;
	const viewportWidth = document.documentElement.clientWidth;
	const center = rect.left + rect.width / 2;
	const left = Math.max(gap, Math.min(center - element.offsetWidth / 2, viewportWidth - element.offsetWidth - gap));
	const above = rect.top >= element.offsetHeight + 2 * gap;
	element.style.left = left + 'px';
	element.style.top = (above ? rect.top - element.offsetHeight - gap : rect.bottom + gap) + 'px';

	// The text may contain line breaks, the arrow is always the last element.
	const arrow = element.lastElementChild;
	if (!arrow) return;
	const arrowInset = Math.min(element.offsetWidth - 12, Math.max(12, center - left));
	arrow.style.left = arrowInset + 'px';
	arrow.style.top = above ? '100%' : '-8px';
	arrow.style.bottom = 'auto';
	arrow.style.transform = 'translateX(-50%)';
	arrow.style.borderLeft = arrow.style.borderRight = '8px solid transparent';
	arrow.style.borderTop = above ? '8px solid ' + anchoredSonosTooltip.arrowColor : '0';
	arrow.style.borderBottom = above ? '0' : '8px solid ' + anchoredSonosTooltip.arrowColor;
}

function hideSonosTooltip() {
	if (!anchoredSonosTooltip) return;
	const { element, placeholder } = anchoredSonosTooltip;
	element.style.display = 'none';
	element.classList.remove('s4l-anchored-tooltip');
	if (placeholder.isConnected) {
		placeholder.replaceWith(element);
	} else {
		element.remove();
	}
	anchoredSonosTooltip = undefined;
}

window.addEventListener('scroll', positionSonosTooltip, { capture: true, passive: true });
window.addEventListener('resize', positionSonosTooltip);

/**
 * Shows custom tooltip and applies its visual styling. It is moved to the body,
 * so that no frame can clip or cover it, and placed at the anchor. Without an
 * anchor it is placed at the element that contains the tooltip.
 */
function showTooltip(selector, anchor) {
	const element = document.querySelector(selector);
	if (!element) return;
	var style = getSonosTooltipStyle();

	$(selector).css({
		"background": style.background,
		"background-color": style.background,
		"color": style.color,
		"-webkit-text-fill-color": style.color,
		"border": style.border,
		"border-radius": style.borderRadius,
		"text-shadow": "none",
		"box-shadow": style.boxShadow,
		"display": "inline-block",
		"width": "max-content",
		"min-width": "220px",
		"max-width": "420px",
		"white-space": "normal",
		"pointer-events": "none"
	});

	$(selector + " div").css({
		"border-top-color": style.arrowColor
	});

	if (anchoredSonosTooltip?.element !== element) {
		hideSonosTooltip();
		anchor = anchor || element.parentElement;
		// Keep the font of the original place, the body can have a different one.
		const { fontFamily, fontSize, lineHeight } = getComputedStyle(element);
		Object.assign(element.style, { fontFamily, fontSize, lineHeight });
		const placeholder = document.createComment('Sonos tooltip');
		element.before(placeholder);
		anchoredSonosTooltip = { element, placeholder, anchor, arrowColor: style.arrowColor };
		element.classList.add('s4l-anchored-tooltip');
		document.body.append(element);
	}
	positionSonosTooltip();
}

/**
 * Hides a tooltip.
 */
function hideTooltip(selector) {
	if (anchoredSonosTooltip?.element === document.querySelector(selector)) {
		hideSonosTooltip();
	}
}
