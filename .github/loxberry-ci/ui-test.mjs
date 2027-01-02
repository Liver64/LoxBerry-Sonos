// Browser test of the installed plugin pages. seed-ui.sh provides the players.
// Usage: node ui-test.mjs <base url> <screenshot folder> [chrome|firefox|webkit]
import assert from 'node:assert/strict';
import path from 'node:path';
import { chromium, firefox, webkit } from 'playwright-core';

const [origin, shots, browserName = 'chrome'] = process.argv.slice(2);
const settings = `${origin}/admin/plugins/sonos4lox/index.cgi`;
const details = `${settings}?do=details`;
const profiles = `${settings}?do=volume`;
const testing = `${origin}/admin/plugins/sonos4lox/testing.cgi`;

// Chrome comes with the runner, the other two are the builds of Playwright.
const browsers = {
    chrome: { title: 'Chrome', launch: () => chromium.launch({ channel: 'chrome' }) },
    firefox: { title: 'Firefox', launch: () => firefox.launch() },
    webkit: { title: 'WebKit', launch: () => webkit.launch() },
};
assert.ok(browsers[browserName], `unknown browser ${browserName}`);
const { title, launch } = browsers[browserName];

const browser = await launch();
console.log(`${title} ${browser.version()}`);
const context = await browser.newContext({
    viewport: { width: 1500, height: 1000 },
    httpCredentials: { username: 'loxberry', password: process.env.UI_PASSWORD, origin },
});
// LoxBerry polls its notifications and icons without handling an interruption by
// a page change, which some browsers report as an error. It can hit the request or
// the reading of the answer. Ignore only that: an invalid answer is still reported.
await context.addInitScript(() => {
    const originalFetch = window.fetch;
    window.fetch = (resource, options) => {
        const request = originalFetch.call(window, resource, options);
        if (!String(resource).startsWith('/admin/system/ajax/')) return request;
        const never = new Promise(() => {});
        return request.then((response) => {
            const json = response.json.bind(response);
            response.json = () => json().catch((error) => {
                if (error.name === 'SyntaxError') throw error;
                return never;
            });
            return response;
        }, () => never);
    };
});
const page = await context.newPage();
page.setDefaultTimeout(15000);

const scriptErrors = [];
const missingFiles = [];
page.on('pageerror', (error) => scriptErrors.push(`${page.url()}: ${error.message}`));
page.on('response', (response) => {
    if (response.status() >= 400 && response.url().startsWith(origin)) {
        console.log(`HTTP ${response.status()} ${response.url()}`);
        if (['stylesheet', 'script'].includes(response.request().resourceType())) missingFiles.push(response.url());
    }
});

let failed = false;
async function check(label, run) {
    try {
        await run();
        console.log(`| ${title}: ${label} | OK |`);
    } catch (error) {
        failed = true;
        console.log(`| ${title}: ${label} | FEHLER |`);
        console.log(error.stack);
        await page.screenshot({ path: path.join(shots, `fehler-${label.replace(/\W+/g, '-')}.png`), fullPage: true })
            .catch(() => {});
    }
}

const toggle = (id) => page.locator(`#${id}`);
const press = (id) => page.locator(`.lb-flipswitch[data-input="${id}"] .lb-toggle`).click();
const shot = (name) => page.screenshot({ path: path.join(shots, `${name}.png`), fullPage: true });

// The page fills the soundbar fields itself, so wait until it has finished.
async function openSettings() {
    const ready = page.waitForEvent('console', (message) => message.text().includes('get Soundbars Config executed'));
    await Promise.all([ready, page.goto(settings)]);
    await page.waitForTimeout(300);
}

// The answer arrives before the browser replaces the page, so wait for the new page.
async function saveForm(submit = () => page.locator('#btnsubmit').click()) {
    await page.evaluate(() => { window.pageBeforeSaving = true; });
    const saved = page.waitForResponse((response) =>
        response.request().method() === 'POST' && response.request().isNavigationRequest());
    await submit();
    assert.equal((await saved).status(), 200);
    await page.waitForFunction(() => !window.pageBeforeSaving && document.readyState === 'complete');
}

async function labelWidths() {
    return page.evaluate(() => Object.fromEntries([...document.querySelectorAll('.s4l-card')].map((card) => {
        const cell = [...card.querySelectorAll(':scope .s4l-settings > tbody > tr > td:first-child:not([colspan])')]
            .find((td) => td.offsetParent && td.parentElement.cells.length > 1);
        return [card.id, cell ? Math.round(cell.getBoundingClientRect().width) : null];
    })));
}

async function assertCardsFit() {
    const outside = await page.evaluate(() => [...document.querySelectorAll('.s4l-card')]
        .filter((card) => card.offsetParent && card.getBoundingClientRect().right > innerWidth + 1)
        .map((card) => card.id));
    assert.deepEqual(outside, []);
}

await check('Einstellungen öffnen', async () => {
    await openSettings();
    for (const id of ['s4l_players', 's4l_t2s', 's4l_tv', 's4l_loxone', 's4l_options']) {
        assert.ok(await page.locator(`#${id}`).isVisible(), `${id} is not visible`);
    }
});

await check('Surround und Subwoofer bedienbar', async () => {
    for (const id of ['tvmonsurr', 'tvmonnightsub', 'tvmonnightsubn']) {
        assert.ok(await toggle(`${id}_wohnzimmer`).isEnabled(), `${id}_wohnzimmer is disabled`);
        assert.ok(await toggle(`${id}_schlafzimmer`).isDisabled(), `${id}_schlafzimmer is enabled`);
    }
    assert.ok(await page.locator('#tvsurrlevel_wohnzimmer').isHidden());
    assert.ok(await page.locator('#tvsublevel_wohnzimmer').isHidden());

    await press('tvmonsurr_wohnzimmer');
    await page.locator('#tvsurrlevel_wohnzimmer').selectOption('5');
    await press('tvmonnightsub_wohnzimmer');
    await page.locator('#tvsublevel_wohnzimmer').selectOption('-3');
    await page.locator('#fromtime_wohnzimmer').fill('20:00');
    await press('tvmonnightsubn_wohnzimmer');
    await page.locator('#tvmonnightsublevel_wohnzimmer').selectOption('2');
});

await check('Einstellungen speichern und neu laden', async () => {
    await saveForm();

    await openSettings();
    const stored = await page.evaluate(() => Object.fromEntries(
        ['tvmonsurr', 'tvmonnightsub', 'tvmonnightsubn', 'tvsurrlevel', 'tvsublevel', 'fromtime', 'tvmonnightsublevel']
            .map((id) => {
                const field = document.getElementById(`${id}_wohnzimmer`);
                return [id, field.type === 'checkbox' ? field.checked : field.value];
            })));
    assert.deepEqual(stored, {
        tvmonsurr: true, tvmonnightsub: true, tvmonnightsubn: true,
        tvsurrlevel: '5', tvsublevel: '-3', fromtime: '20:00', tvmonnightsublevel: '2',
    });
    for (const id of ['tvsurrlevel', 'tvsublevel', 'tvmonnightsublevel']) {
        assert.ok(await page.locator(`#${id}_wohnzimmer`).isVisible(), `${id}_wohnzimmer is hidden`);
    }
});

// The settings have been saved once before, so these values survived it.
await check('Sender mit Sonderzeichen bleiben erhalten', async () => {
    const fields = await page.locator('#tblBasic2 input[type="text"]').evaluateAll((all) => all.map((field) => field.value));
    assert.deepEqual(fields, ["Rock'n'Roll <1>", 'http://127.0.0.1/a?b=1&amp=2', 'http://127.0.0.1/"c".png']);
});

// The form has the path as one field, whatever the storage selection looks like.
const saveStoragePath = (value) => saveForm(() => page.evaluate((path) => {
    const form = document.getElementById('main_form');
    form.querySelectorAll('[name="STORAGEPATH"]').forEach((field) => field.removeAttribute('name'));
    form.append(Object.assign(document.createElement('input'), { type: 'hidden', name: 'STORAGEPATH', value: path }));
    HTMLFormElement.prototype.submit.call(form);
}, value));

await check('Speicherpfad wird geprüft', async () => {
    const plugin = '/opt/loxberry/data/plugins/sonos4lox';
    const found = async (file) => (await context.request.get(`${origin}/plugins/sonos4lox/${file}`)).status();
    await saveStoragePath(`${plugin}; touch /opt/loxberry/webfrontend/html/plugins/sonos4lox/unerlaubt.txt`);
    assert.ok(await page.locator('#main_form [role="alert"]').isVisible());
    assert.equal(await found('unerlaubt.txt'), 404);
    for (const folder of [`${plugin}/Meine Dateien`, plugin]) {
        await openSettings();
        await saveStoragePath(folder);
        assert.equal(await found('interfacedownload/mp3/2_Airport_gong.mp3'), 200);
        await openSettings();
        assert.ok((await page.locator('#s4l_t2s').textContent()).includes(`${folder}/tts/`), folder);
    }
});

await check('Einstellungen in Desktop- und Handybreite', async () => {
    const { s4l_players: players, ...others } = await labelWidths();
    assert.notEqual(players, 360);
    assert.deepEqual(others, { s4l_t2s: 360, s4l_tv: 360, s4l_loxone: 360, s4l_options: 360 });
    await assertCardsFit();
    const soundbar = await page.locator('.sb_single_table').first().evaluate((table) => [table.offsetWidth, table.parentElement.clientWidth]);
    assert.ok(soundbar[0] >= soundbar[1] - 2, `The soundbar table is ${soundbar[0]}px wide, its frame ${soundbar[1]}px`);
    await shot('einstellungen-desktop');
    await page.setViewportSize({ width: 390, height: 844 });
    await openSettings();
    await assertCardsFit();
    await shot('einstellungen-handy');
});

await check('Optionen in Desktop- und Handybreite', async () => {
    await page.setViewportSize({ width: 1500, height: 1000 });
    await page.goto(details);
    assert.deepEqual(await labelWidths(), { s4l_audio_options: 360, s4l_more_options: 360, s4l_layout_options: 360 });
    await assertCardsFit();
    await shot('optionen-desktop');
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(details);
    await assertCardsFit();
    await shot('optionen-handy');
});

// Showing the block again rewrites its style, so switch it off and on before looking.
await check('Auto Update in Handybreite vollständig', async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(details);
    if (await toggle('hw_update').isChecked()) await press('hw_update');
    assert.ok(await page.locator('#hw_update_day').isHidden());
    await press('hw_update');
    const outside = await page.evaluate(() => {
        const card = document.querySelector('.update').closest('.s4l-card').getBoundingClientRect();
        return ['#hw_update_day', '#hw_update_time', '#lupdatepower', 'label[for="hw_update_power"]', 'label[for="volmax"]']
            .filter((field) => {
                const { left, right, width } = document.querySelector(field).getBoundingClientRect();
                return !width || left < card.left || right > card.right;
            });
    });
    assert.deepEqual(outside, []);
    await shot('auto-update-handy');
});

// The tooltip ignores the mouse, so make it clickable to see what is on top of it.
async function assertTooltipOnTop(host, tooltip) {
    await page.mouse.move(0, 0);
    await host.hover();
    await page.waitForTimeout(200);
    const visible = await page.locator(`#${tooltip}`).evaluate((tip) => {
        tip.style.pointerEvents = 'auto';
        const { left, top, width, height } = tip.getBoundingClientRect();
        return width > 0 && [[0.1, 0.2], [0.9, 0.2], [0.5, 0.5], [0.1, 0.8], [0.9, 0.8]].every(([x, y]) =>
            tip.contains(document.elementFromPoint(left + width * x, top + height * y)));
    });
    assert.ok(visible, `${tooltip} is covered or clipped`);
}

// Checks every tooltip that the open page can show, and that it knows all expected ones.
async function assertAllTooltipsOnTop(expected) {
    const hosts = await page.locator('[onmouseenter*="showTooltip"]:visible').all();
    const checked = [];
    for (const host of hosts) {
        const tooltip = (await host.getAttribute('onmouseenter')).match(/#([\w-]+)/)[1];
        await assertTooltipOnTop(host, tooltip);
        checked.push(tooltip);
    }
    assert.deepEqual(checked.sort(), [...expected].sort());
}

await check('Online-Punkt bei Zeitbeschränkung orange', async () => {
    await page.setViewportSize({ width: 1500, height: 1000 });
    const outside = () => page.locator('#tblzonen tr:has(.player-zone-input)').evaluateAll((rows) =>
        rows.map((row) => row.querySelectorAll('.player-time-outside').length));
    const dots = () => page.locator('td.player-online-status [role="img"]').allTextContents();
    const status = `**/index.cgi?action=player_online_status`;
    // What the server draws: only the first player is outside its active hours.
    await page.route(status, (route) => route.abort());
    await openSettings();
    assert.deepEqual(await outside(), [2, 0, 0]);
    await page.unroute(status);
    // What the regular query changes: free again, restricted, offline.
    await page.route(status, (route) => route.fulfill({ json: { bad: true, schlafzimmer: 'restricted', wohnzimmer: false } }));
    await openSettings();
    assert.deepEqual(await dots(), ['🟢', '🟠', '🔴']);
    assert.deepEqual(await outside(), [0, 2, 0]);
    await page.unroute(status);
    await shot('zeitbeschraenkung');
});

await check('Tooltips der Einstellungen sichtbar', async () => {
    for (const [name, width] of [['desktop', 1500], ['handy', 390]]) {
        await page.setViewportSize({ width, height: 900 });
        await openSettings();
        if (!await toggle('sendlox').isChecked()) await press('sendlox');
        await page.locator('#udpPortTooltip').locator('..').waitFor();
        await assertAllTooltipsOnTop(['sendlox_tooltip', 'udpPortTooltip', 'sonosHealthTooltip',
            'tvgrpstop_tip_wohnzimmer', 'tvgrpstop_tip_schlafzimmer']);
        await shot(`tooltips-einstellungen-${name}`);
    }
});

await check('Tooltips der Audio Profile sichtbar', async () => {
    for (const [name, width] of [['desktop', 1500], ['handy', 390]]) {
        await page.setViewportSize({ width, height: 900 });
        await page.goto(profiles);
        const existing = ['btnload_tip_1', 'btndel_tip_1', 'btnload_tip_2', 'btndel_tip_2'];
        await assertAllTooltipsOnTop(existing);
        await page.locator('button[onclick^="create_new_profile"]').click();
        await assertAllTooltipsOnTop([...existing, 'btnclone_tip_3', 'btnload_tip_3']);
        await shot(`audio-profile-${name}`);
    }
});

// The wiki stands between Testing and the MQTT connection, which the sample config leaves out.
await check('Wiki mit Inhaltsverzeichnis und Suche', async () => {
    for (const [name, width] of [['desktop', 1500], ['handy', 390]]) {
        await page.setViewportSize({ width, height: 900 });
        await page.goto('about:blank');
        await page.goto(`${settings}?do=wiki#cmd-say`);
        const item = (id) => page.locator(`#cmd-${id}`);
        const inView = (id) => page.waitForFunction((command) => {
            const { top } = document.getElementById(command).getBoundingClientRect();
            return document.getElementById(command).open && top >= 0 && top < 100;
        }, `cmd-${id}`);
        await inView('say');
        const broken = await page.evaluate(() => [...document.querySelectorAll('#s4w a[href^="#"]')]
            .map((link) => link.hash).filter((hash) => !document.getElementById(hash.slice(1))));
        assert.deepEqual(broken, [], 'links without a target');
        if (width < 1180) await page.locator('#s4w-toc > summary').click();
        await page.locator('[data-chapter="k-gruppen"] > summary').click();
        await page.locator('#s4w-toc a[href="#cmd-addmember"]').click();
        await inView('addmember');
        await page.locator('#s4w-search').fill('spotify');
        assert.ok(await item('spotify').isVisible());
        assert.ok(await item('play').isHidden());
        await page.locator('#s4w-search').fill('');
        await page.locator('[data-open="1"]').click();
        const wide = await page.evaluate(() => [...document.querySelectorAll('.s4w-card')]
            .filter((card) => card.scrollWidth > card.clientWidth + 1).map((card) => card.id));
        assert.deepEqual(wide, [], 'cards with text outside');
        await page.locator('[data-open="0"]').click();
        await shot(`wiki-${name}`);
    }
});

await check('Seite Testing bedienbar', async () => {
    await page.setViewportSize({ width: 1500, height: 1000 });
    await page.goto(testing);
    assert.ok(await page.locator('link[href*="/LayoutUI/layout/layout.css"]').count(), 'layout.css is not linked');
    const editor = page.locator('.testing-json-toggle-content');
    assert.ok(await editor.isHidden());
    await page.locator('label.lb-toggle[for="testing_json_toggle"]').click();
    await editor.waitFor();
    await shot('testing-desktop');
});

// The wallpaper is fixed to the window, so a full page picture would show it only at the top.
const windowShot = (name) => page.screenshot({ path: path.join(shots, `${name}.png`) });

// The page saves a selected theme by itself.
async function useTheme(name) {
    await page.setViewportSize({ width: 1500, height: 1000 });
    await page.goto(details);
    await saveForm(() => page.locator('select[name="sonostheme"]').selectOption(name));
}

// The page sets the class of the theme with a timer, which can be later than the load event.
const themeActive = (name) => page.waitForFunction((theme) => document.body.classList.contains(theme), `theme-${name}`);

await check('Liquid Glass mit Effekt und Slider', async () => {
    await useTheme('liquid-glass');

    await page.goto(details);
    await themeActive('liquid-glass');
    // Without a fade the selection never shows the white default, even if the theme comes late.
    const rampto = await page.locator('#rampto-selector label').evaluateAll((labels) => labels.map((label) =>
        ({ top: Math.round(label.getBoundingClientRect().top), fade: getComputedStyle(label).transitionProperty })));
    assert.equal(rampto.length, 3);
    assert.equal(new Set(rampto.map(({ top }) => top)).size, 1, 'Sleep / Alarm / Auto is not on one line');
    assert.ok(rampto.every(({ fade }) => fade === 'none'), 'Sleep / Alarm / Auto fades from the default look');
    await page.locator('.lb-lg-real-glass > .lb-lg-glass-filter').first().waitFor({ state: 'attached' });
    const thumb = page.locator('.s4lox-glass-slider:has(#volume__glass) [role="slider"]');
    await thumb.waitFor();
    assert.equal(await page.locator('.irs:visible').count(), 0, 'the old slider is still visible');
    const before = Number(await toggle('volume').inputValue());
    await thumb.focus();
    await page.keyboard.press('ArrowRight');
    assert.equal(Number(await toggle('volume').inputValue()), before + 2, 'one step is 2 %');
    await assertCardsFit();
    await windowShot('liquid-glass-optionen');

    for (const [name, width] of [['desktop', 1500], ['handy', 390]]) {
        await page.setViewportSize({ width, height: 900 });
        await openSettings();
        await page.locator('.lb-lg-real-glass > .lb-lg-glass-filter').first().waitFor({ state: 'attached' });
        if (!await toggle('sendlox').isChecked()) await press('sendlox');
        await page.locator('#udpPortTooltip').locator('..').waitFor();
        await assertAllTooltipsOnTop(['sendlox_tooltip', 'udpPortTooltip', 'sonosHealthTooltip',
            'tvgrpstop_tip_wohnzimmer', 'tvgrpstop_tip_schlafzimmer']);
        await assertCardsFit();
        await page.locator('.sb_player_details summary').first().click();
        await page.mouse.move(0, 0);
        await page.waitForTimeout(300);
        const menuOnTop = await page.locator('.sb_player_details[open] .sb_player_details_content').evaluate((menu) => {
            menu.scrollIntoView({ block: 'center' });
            const { left, top, width, height } = menu.getBoundingClientRect();
            return [0.1, 0.3, 0.5, 0.7, 0.9].every((y) => [0.1, 0.5, 0.9].every((x) =>
                menu.contains(document.elementFromPoint(left + width * x, top + height * y))));
        });
        assert.ok(menuOnTop, 'the open player menu is covered');
        await windowShot(`liquid-glass-einstellungen-${name}`);
    }
});

// The page draws the symbols first and a script refreshes them, so check both.
await check('Classic Mac mit Quadraten für Online', async () => {
    await useTheme('classic-mac');
    const symbols = () => page.locator('td.player-online-status [role="img"]').allTextContents();
    const status = `**/index.cgi?action=player_online_status`;
    await page.route(status, (route) => route.abort());
    await openSettings();
    const drawn = await symbols();
    assert.equal(drawn.length, 3);
    assert.ok(drawn.every((symbol) => ['■', '▢'].includes(symbol)), drawn.join(' '));
    await page.unroute(status);
    await page.route(status, (route) => route.fulfill({ json: { bad: true, schlafzimmer: false, wohnzimmer: true } }));
    await openSettings();
    assert.deepEqual(await symbols(), ['■', '▢', '■']);
    await page.unroute(status);
    await windowShot('classic-mac-einstellungen');
});

await check('Alle Stylesheets und Skripte vorhanden', async () => assert.deepEqual(missingFiles, []));

await check('Keine JavaScript-Fehler', async () => assert.deepEqual(scriptErrors, []));

await browser.close();
process.exitCode = failed ? 1 : 0;
