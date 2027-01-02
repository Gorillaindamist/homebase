// Browser checks against a local Homebase started by serve.sh (:8091). See docs/testing.md.
// node tests/browser/check.js [group…]
const { chromium } = require('playwright-core');
const BASE = 'http://127.0.0.1:8091';
const results = [];
function ok(name, cond, detail) { results.push([cond ? 'PASS' : 'FAIL', name, cond ? '' : (detail || '')]); }

async function login(browser, viewport, opts) {
  const ctx = await browser.newContext(Object.assign({ viewport }, opts || {}));
  const page = await ctx.newPage();
  page.errors = [];
  page.on('pageerror', e => page.errors.push(e.message));
  await page.goto(BASE + '/login');
  await page.fill('#username', 'admin');
  await page.fill('#password', 'password-12345');
  await Promise.all([page.waitForURL(u => !String(u).includes('/login')), page.press('#password', 'Enter')]);
  await page.waitForSelector('#board .card', { state: 'attached' });
  return page;
}
const visible = (page, sel) => page.$eval(sel, e => !!(e.offsetWidth || e.offsetHeight) && getComputedStyle(e).visibility !== 'hidden').catch(() => false);
const named = page => page.$eval('#tab-tasks .tab-label', e => e.offsetWidth > 2);   // labels fold to 1px, not hidden
const hash = page => page.evaluate(() => location.hash);
const shown = (page, view) => page.$eval('#view-' + view, e => !e.hidden);
// Tasks → Board: the board is one of the Tasks tab's three views.
const board = async page => { await page.click('#tab-tasks'); await page.click('#tasks-switch [data-mode="kanban"]'); await page.waitForTimeout(150); };

const checks = {
  async desktop(browser) {
    const page = await login(browser, { width: 1440, height: 900 });
    for (const v of ['ideas', 'tasks', 'collections', 'calendar', 'systems', 'home']) {
      await page.click('#tab-' + v);
      await page.waitForTimeout(150);
      ok(`desktop: sidebar tab ${v} opens its view`, await shown(page, v) && (await hash(page)) === '#' + (v === 'ideas' ? 'notes' : v));
    }
    ok('desktop: no Kanban, Table or Automation tab', !(await page.$('#tab-kanban, #tab-table, #tab-automation')));
    await page.click('#tab-tasks'); await page.waitForTimeout(150);
    for (const [mode, view] of [['kanban', 'kanban'], ['table', 'table'], ['tasks', 'tasks']]) {
      await page.click(`#tasks-switch [data-mode="${mode}"]`); await page.waitForTimeout(150);
      ok(`desktop: Tasks switch ${mode} shows it, Tasks tab stays active`, await shown(page, view)
        && await page.$eval('#tab-tasks', e => e.classList.contains('is-active'))
        && await page.$eval(`#view-${view} #tasks-switch [data-mode="${mode}"]`, e => e.getAttribute('aria-current') === 'page'));
    }
    const circle = '#tasks-root .task-row:not(.is-done) .task-circle[data-fill="0"]';
    const id = await page.$eval(circle, e => e.closest('.task-row').dataset.id);
    await page.click(circle); await page.waitForTimeout(600);
    ok('desktop: tapping a circle moves the task to On it', await page.evaluate(id => Homebase.state.cards.find(c => String(c.id) === id).status === 'in_progress', id)
      && await page.$eval(`#tasks-root .task-row[data-id="${id}"] .task-circle`, e => e.dataset.fill === '1'));
    await page.click(`#tasks-root .task-row[data-id="${id}"] .task-circle`); await page.waitForTimeout(600);
    await page.click(`#tasks-root .task-row[data-id="${id}"] .task-circle`); await page.waitForTimeout(600);
    ok('desktop: Done goes back round to Not yet', await page.evaluate(id => Homebase.state.cards.find(c => String(c.id) === id).status === 'todo', id));
    ok('desktop: tasks grouped by project, loose last', await page.$$eval('.task-group-title', els => els.length > 1 && els[els.length - 1].textContent === 'Loose tasks'));
    const lefts = {};
    for (const v of ['home', 'tasks', 'kanban', 'table', 'calendar', 'ideas', 'automation', 'attic', 'hall', 'settings', 'systems']) {
      await page.goto(BASE + '/#' + v); await page.waitForTimeout(200);
      lefts[v] = await page.$eval('#view-' + v, e => {
        const wrap = e.querySelector('.board, .tasks-wrap, .table-wrap, .auto-wrap') || e.firstElementChild;
        return Math.round(Math.min(...[...wrap.children].map(c => c.getBoundingClientRect()).filter(r => r.width > 2).map(r => r.left)));
      });
    }
    // Page flow (CONTRIBUTING.md, Spacing): the blocks stacked down a page sit 16px apart, on every page.
    const flowGaps = {};
    for (const v of ['ideas', 'automation', 'attic', 'hall', 'systems', 'settings']) {
      await page.goto(BASE + '/#' + v); await page.waitForTimeout(700);
      flowGaps[v] = await page.$eval('#view-' + v, view => [...view.querySelectorAll('.auto-wrap, .page-flow')].filter(w => w.offsetHeight)
        .flatMap(w => { const shown = [...w.children].filter(c => c.offsetHeight);
          return shown.slice(1).map((c, i) => Math.round(c.getBoundingClientRect().top - shown[i].getBoundingClientRect().bottom)); }));
    }
    ok('desktop: blocks down every page are 16px apart', Object.values(flowGaps).flat().every(g => g === 16), JSON.stringify(flowGaps));
    ok('desktop: every page starts at the same left edge', new Set(Object.values(lefts)).size === 1, JSON.stringify(lefts));
    await page.setViewportSize({ width: 2560, height: 1300 });
    const gaps = {};
    for (const [v, sel] of [['home', '.home-grid'], ['tasks', '.task-group'], ['kanban', '.column:last-child'], ['table', '.table-card'], ['calendar', '.calendar-card'], ['ideas', '.idea-canvas'], ['automation', '.auto-list'], ['hall', '.hall-counters'], ['settings', '.settings-item:last-child']]) {
      await page.goto(BASE + '/#' + v); await page.waitForTimeout(250);
      gaps[v] = await page.$eval('#view-' + v + ' ' + sel, e => Math.round(innerWidth - e.getBoundingClientRect().right));
    }
    ok('desktop: every page fills a 1440p screen', new Set(Object.values(gaps)).size === 1, JSON.stringify(gaps));
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(BASE + '/#table'); await page.waitForTimeout(250);
    ok('desktop: table status and dates stay on one line', await page.$$eval('.card-table tbody :is(.cell-status, .cell-due) > span', els => els.length > 0 && els.every(e => e.getClientRects().length === 1 && e.offsetHeight < 26)));
    const column = n => page.$$eval(`.card-table tbody tr td:nth-child(${n})`, tds => tds.map(td => td.textContent));
    const titles = await column(1);
    await page.click('.card-table th[data-sort="title"] .sort-button');
    const az = await column(1);
    ok('desktop: table sorts by title A to Z', az.join('|') === [...titles].sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base', numeric: true })).join('|')
      && (await page.$eval('.card-table th[data-sort="title"]', th => th.getAttribute('aria-sort'))) === 'ascending', az.join('|'));
    await page.click('.card-table th[data-sort="title"] .sort-button');
    ok('desktop: then Z to A', (await column(1)).join('|') === [...az].reverse().join('|'));
    await page.click('.card-table th[data-sort="title"] .sort-button');
    ok('desktop: then back to board order', (await column(1)).join('|') === titles.join('|')
      && !(await page.$('.card-table th[aria-sort]')));
    await page.click('.card-table th[data-sort="due"] .sort-button');
    const dues = (await column(8)).filter(d => d !== '\u2014');
    ok('desktop: table sorts by due date, empty ones last', dues.join() === [...dues].sort().join()
      && (await column(8)).slice(dues.length).every(d => d === '\u2014'));
    await page.click('.card-table th[data-sort="due"] .sort-button'); await page.click('.card-table th[data-sort="due"] .sort-button');
    ok('desktop: long titles and descriptions stay on one line', await page.$$eval('.card-table tbody :is(td.cell-title, td.cell-description)',
      tds => tds.length > 0 && tds.every(td => getComputedStyle(td).whiteSpace === 'nowrap' && td.title === td.textContent)));
    await page.goto(BASE + '/#home'); await page.reload(); await page.waitForSelector('.home-tile'); await page.waitForTimeout(600);
    ok('desktop: refreshing Home stays at the top', (await page.evaluate(() => scrollY)) === 0);
    ok('desktop: active tab marked', await page.$eval('#tab-home', e => e.classList.contains('is-active') && e.getAttribute('aria-selected') === 'true'));
    ok('desktop: no Attic or Settings in sidebar', !(await page.$('.sidebar #menu-attic, #side-settings')));
    await page.click('#tab-tasks'); await page.click('#tasks-switch [data-mode="attic"]'); await page.waitForTimeout(200);
    ok('desktop: Tasks → Attic', await shown(page, 'attic') && await page.$eval('#tab-tasks', e => e.classList.contains('is-active')));
    await page.click('#user-menu-button'); await page.click('#menu-settings'); await page.waitForTimeout(150);
    ok('desktop: avatar → Settings', await shown(page, 'settings'));
    ok('desktop: admin sees admin settings', await visible(page, '#menu-updates'));
    ok('desktop: no Epics in sidebar', !(await page.$('#side-epics')));
    ok('desktop: sidebar shows names', await named(page) && !(await page.$('#nav-workspace')));
    await page.click('#sidebar-toggle');
    ok('desktop: toggle folds sidebar to icons', !(await named(page)) && (await page.$eval('#sidebar-toggle', e => e.getAttribute('aria-expanded'))) === 'false');
    await page.reload(); await page.waitForTimeout(500);
    ok('desktop: folded sidebar kept after reload', !(await named(page)));
    await page.click('#sidebar-toggle');
    ok('desktop: toggle shows names again', await named(page));
    ok('desktop: selects hidden until Filters', !(await visible(page, '#owner-filter')));
    await page.click('#filters-button');
    ok('desktop: Filters shows owner, category, epic', await visible(page, '#owner-filter') && await visible(page, '#category-filter') && await visible(page, '#epic-filter'));
    await page.selectOption('#owner-filter', { index: 1 }); await page.selectOption('#epic-filter', { index: 1 });
    ok('desktop: Filters counts two', (await page.$eval('#filters-count', e => !e.hidden && e.textContent)) === '2');
    await page.click('#filters-clear');
    ok('desktop: Clear filters', (await page.$eval('#filters-count', e => e.hidden)));
    await page.keyboard.press('Escape');
    ok('desktop: Escape closes Filters', !(await visible(page, '#owner-filter')));
    ok('desktop: Categories in the top bar, no Projects button', await visible(page, '#categories-button') && !(await page.$('#epics-button')));
    await page.click('#user-menu-button');
    ok('desktop: avatar menu has Settings, Profile, Themes, Logout only',
      (await page.$$eval('#user-menu .user-menu-item', els => els.map(e => e.id + ':' + e.textContent).join())) === 'menu-settings:Settings,menu-hall:Profile,menu-themes:Themes,menu-logout:Logout');
    await page.click('#menu-themes'); await page.waitForTimeout(150);
    ok('desktop: Themes shows eight themes',
      (await page.$$eval('[data-theme-choice]', els => els.map(e => e.dataset.themeChoice).join())) === 'light,dark,slate,forest,ember,obsidian,frost,frost-dark');
    ok('desktop: each theme has five swatches', (await page.$$eval('.theme-swatches span', els => els.length)) === 40);
    ok('desktop: one theme is ticked', (await page.$$eval('[data-theme-choice][aria-pressed="true"]', els => els.length)) === 1);
    ok('desktop: intensity starts at Balanced',
      (await page.$$eval('[data-intensity-choice][aria-pressed="true"]', els => els.map(e => e.dataset.intensityChoice).join())) === 'balanced');
    await page.click('[data-intensity-choice="subtle"]');
    await page.click('.theme-card[data-theme-choice="forest"]');
    ok('desktop: a dark palette is dark plus its palette',
      await page.evaluate(() => document.documentElement.dataset.theme === 'dark' && document.documentElement.dataset.palette === 'forest'));
    ok('desktop: theme saved', (await page.evaluate(() => localStorage.getItem('homebase.theme'))) === 'forest');
    ok('desktop: palette colours applied', (await page.evaluate(() => getComputedStyle(document.body).backgroundColor)) === 'rgb(17, 28, 24)');
    ok('desktop: picked theme ticked', await page.$eval('.theme-card[data-theme-choice="forest"]', e => e.getAttribute('aria-pressed') === 'true'));
    await page.reload(); await page.waitForSelector('#board .card', { state: 'attached' });
    ok('desktop: theme kept after reload', (await page.evaluate(() => document.documentElement.dataset.palette)) === 'forest');
    ok('desktop: intensity kept after reload',
      (await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--tint-strength').trim())) === '5%');
    await page.click('#user-menu-button'); await page.click('#menu-themes'); await page.waitForTimeout(150);
    await page.click('.theme-card[data-theme-choice="light"]');
    ok('desktop: light clears theme and palette',
      await page.evaluate(() => !document.documentElement.dataset.theme && !document.documentElement.dataset.palette));
    await page.keyboard.press('Escape'); await page.waitForTimeout(150);
    ok('desktop: Escape closes Themes', !(await page.$('.theme-grid')));
    await page.click('#user-menu-button'); await page.click('#menu-settings'); await page.waitForTimeout(150);
    ok('desktop: avatar → Settings', await shown(page, 'settings'));
    ok('desktop: automation count in sidebar', (await page.$eval('#automation-count', e => !e.hidden && e.textContent)) === '3');
    await page.goto(BASE + '/#archive'); await page.waitForTimeout(300);
    ok('desktop: #archive opens the Attic', await shown(page, 'attic'));
    await page.click('#user-menu-button'); await page.click('#menu-settings'); await page.waitForTimeout(200);
    ok('desktop: no Customize in Settings', !(await page.$('#menu-customize')));
    await page.fill('#card-search', 'boot drives'); await board(page); await page.waitForTimeout(250);
    const vis = await page.$$eval('#board .card', els => els.filter(e => e.offsetParent).length);
    ok('desktop: search narrows the board', vis === 1, 'visible cards ' + vis);
    await page.fill('#card-search', '');
    await page.click('#capture-button');
    ok('desktop: Capture offers Task, Idea, Reminder', (await page.$$eval('#capture-menu [data-create]', els => els.map(e => e.dataset.create).join())) === 'card,idea,reminder');
    const size = page.viewportSize(), off = [];
    for (const width of [size.width, 1920, 1101, 1100, 760]) {
      await page.setViewportSize({ width, height: size.height });
      const [button, menu] = [await page.locator('#capture-button').boundingBox(), await page.locator('#capture-menu').boundingBox()];
      if (!menu || Math.min(Math.abs(menu.x - button.x), Math.abs(menu.x + menu.width - button.x - button.width)) > 1 || menu.x < 0 || menu.y < button.y + button.height || menu.y > button.y + button.height + 16 || menu.x + menu.width > width) off.push(width + ': ' + JSON.stringify([button, menu]));
    }
    await page.setViewportSize(size);
    ok('desktop: the Capture menu opens under its button, at any width', !off.length, off.join(' | '));
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/capture-menu.png' });
    await page.click('#capture-menu [data-create="card"]'); await page.waitForTimeout(200);
    ok('desktop: Capture → Task opens the task dialog', (await page.$eval('#modal-root', e => e.textContent)).includes('New task'));
    ok('desktop: New task offers Task | Project', await visible(page, '.card-kind'));
    await page.fill('#modal-root input[name="title"]', 'Garage remodel');
    await page.click('.card-kind .cal-mode:nth-child(2)'); await page.waitForTimeout(300);
    ok('desktop: Project switches to the Projects dialog with the title',
      (await page.$eval('#modal-root', e => e.textContent)).includes('Projects') && !(await page.$('.card-kind'))
      && (await page.$eval('input[aria-label="New project title"]', e => e.value === 'Garage remodel' && document.activeElement === e)));
    await page.keyboard.press('Escape');
    ok('desktop: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();
  },

  async phone(browser) {
    const page = await login(browser, { width: 390, height: 844 }, { hasTouch: true, isMobile: true });
    ok('phone: sidebar hidden', !(await visible(page, '.sidebar')));
    ok('phone: bottom bar shown', await visible(page, '.mobile-bar'));
    const slots = await page.$$eval('#mobile-tabs [data-view]', els => els.map(e => e.dataset.view).join());
    ok('phone: bottom bar = first two tabs', slots === 'home,ideas', slots);
    // A note dragged far right and down on a PC still lists in place on a phone.
    await page.evaluate(async () => {
      const notes = await Homebase.api.getIdeas('mine');
      for (const n of notes) await Homebase.api.request('PUT', '/api/ideas/' + n.id + '/position', { x: 0.95, y: 600 });
    });
    await page.click('#mobile-tabs [data-view="ideas"]'); await page.waitForSelector('#ideas-open .idea-tile'); await page.waitForTimeout(300);
    ok('phone: notes fit the screen, whatever their spot on a PC', await page.$$eval('#ideas-open .idea-tile', tiles => tiles.length > 0
      && tiles.every(t => { const r = t.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; }))
      && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    ok('phone: notes stay above what follows them', await page.evaluate(() => {
      const list = document.getElementById('ideas-open').getBoundingClientRect();
      return [...document.querySelectorAll('#ideas-open .idea-tile')].every(t => t.getBoundingClientRect().bottom <= list.bottom + 1);
    }));
    await page.click('#mobile-tabs-end [data-view="tasks"]'); await page.waitForTimeout(200);
    ok('phone: bar opens Tasks', await shown(page, 'tasks'));
    ok('phone: bar marks Tasks active', await page.$eval('#mobile-tabs-end [data-view="tasks"]', e => e.classList.contains('is-active')));
    await page.click('#tasks-switch [data-mode="kanban"]'); await page.waitForTimeout(200);
    ok('phone: Board keeps Tasks active', await shown(page, 'kanban') && await page.$eval('#mobile-tabs-end [data-view="tasks"]', e => e.classList.contains('is-active')));
    await page.click('#mobile-more');
    ok('phone: More opens', await visible(page, '#more-menu'));
    ok('phone: More lists the rest', (await page.$$eval('#more-menu [data-view]', els => els.map(e => e.dataset.view).join())) === 'collections,calendar,systems,epics,hall');
    ok('phone: admin sees Categories in More', await visible(page, '#more-menu [data-action="categories"]'));
    ok('phone: decisions count on Home in the bar', (await page.$eval('#mobile-tabs [data-view="home"] .js-automation-count', e => !e.hidden && e.textContent)) === '3');
    await page.click('#more-menu [data-view="calendar"]'); await page.waitForTimeout(200);
    ok('phone: More → Calendar', await shown(page, 'calendar'));
    ok('phone: More closes after a choice', !(await visible(page, '#more-menu')));
    // The dialog's × sat on top of the Add button in Epics and Categories.
    for (const [view, sel] of [['epics', '[data-view="epics"]'], ['categories', '[data-action="categories"]']]) {
      await page.click('#mobile-more'); await page.click('#more-menu ' + sel); await page.waitForTimeout(300);
      const gap = await page.evaluate(() => {
        const x = document.querySelector('#modal-root .sheet-close').getBoundingClientRect();
        const add = document.querySelector('#modal-root .category-add-form button').getBoundingClientRect();
        return add.top - x.bottom;
      });
      ok('phone: ' + view + ' add row below the ×', gap >= 0, gap);
      await page.click('#modal-root .sheet-close'); await page.waitForTimeout(300);
    }
    await page.click('#mobile-more'); await page.keyboard.press('Escape');
    ok('phone: Escape closes More', !(await visible(page, '#more-menu')));
    await page.click('#mobile-more'); await page.click('#more-menu [data-action="search"]');
    ok('phone: Search row appears', await visible(page, '#card-search'));
    await page.click('#mobile-create');
    ok('phone: Create menu opens', await visible(page, '#create-menu'));
    await page.click('#create-menu [data-create="reminder"]'); await page.waitForTimeout(200);
    ok('phone: Create → Reminder dialog', (await page.$eval('#modal-root', e => e.textContent)).includes('New reminder'));
    await page.fill('#modal-root input[type="text"]', 'Smoke test reminder');
    await page.click('#modal-root button[type="submit"]'); await page.waitForTimeout(500);
    ok('phone: reminder saved and dialog closed', !(await page.$('#modal-root .modal')));
    await page.click('#mobile-create'); await page.click('#create-menu [data-create="idea"]'); await page.waitForTimeout(200);
    await page.fill('#modal-root input[type="text"]', 'Smoke test idea');
    await page.click('#modal-root button[type="submit"]'); await page.waitForTimeout(500);
    ok('phone: idea saved and dialog closed', !(await page.$('#modal-root .modal')));
    await page.click('#mobile-create'); await page.click('#create-menu [data-create="card"]'); await page.waitForTimeout(200);
    ok('phone: Create → Task', (await page.$eval('#modal-root', e => e.textContent)).includes('New task'));
    await page.keyboard.press('Escape');
    await page.click('#notif-button'); await page.waitForTimeout(400);
    ok('phone: header bell opens notifications', (await page.$eval('#modal-root', e => e.textContent)).includes('Notifications'));
    await page.keyboard.press('Escape');
    ok('phone: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();
  },

  async sheets(browser) {
    const page = await login(browser, { width: 390, height: 844 }, { hasTouch: true, isMobile: true });
    await page.click('#mobile-tabs-end [data-view="tasks"]'); await page.click('#tasks-switch [data-mode="kanban"]'); await page.waitForTimeout(200);
    await page.click('#board .card'); await page.waitForTimeout(300);
    const box = await page.$eval('#modal-root .modal', e => { const r = e.getBoundingClientRect(); return [r.width, r.height]; });
    ok('sheets: card fills the phone screen', box[0] === 390 && box[1] === 844, box.join('x'));
    ok('sheets: × shown', await visible(page, '#modal-root .sheet-close'));
    const underX = () => page.evaluate(() => {
      const x = document.querySelector('#modal-root .sheet-close').getBoundingClientRect();
      return [...document.querySelectorAll('#modal-root .modal :is(button, input, select, label, h2):not(.sheet-close)')].filter(e => {
        const r = e.getBoundingClientRect();
        return r.width && r.left < x.right && r.right > x.left && r.top < x.bottom && r.bottom > x.top;
      }).map(e => e.tagName + '.' + e.className).join();
    });
    ok('sheets: nothing under the × on a card', (await underX()) === '', await underX());
    await page.goBack(); await page.waitForTimeout(300);
    ok('sheets: Back closes the card', !(await page.$('#modal-root .modal')));
    ok('sheets: Back keeps the view', (await hash(page)) === '#kanban' && await shown(page, 'kanban'), await hash(page));
    await page.click('#board .card'); await page.waitForTimeout(300);
    await page.fill('#modal-root input[name="title"]', 'Edited but not saved');
    await page.goBack(); await page.waitForTimeout(300);
    ok('sheets: Back on unsaved edits asks first', (await page.$eval('#confirm-root', e => e.textContent)).includes('Discard'));
    ok('sheets: card still open while asking', !!(await page.$('#modal-root .modal')));
    await page.click('#confirm-root .btn:not(.btn-danger)'); await page.waitForTimeout(200);
    ok('sheets: Cancel keeps the edits', (await page.$eval('#modal-root input[name="title"]', e => e.value)) === 'Edited but not saved');
    await page.goBack(); await page.waitForTimeout(300);
    await page.click('#confirm-root .btn-danger'); await page.waitForTimeout(300);
    ok('sheets: Discard closes the card', !(await page.$('#modal-root .modal')));
    ok('sheets: still on Kanban after discard', (await hash(page)) === '#kanban', await hash(page));
    await page.click('#board .card'); await page.waitForTimeout(300);
    await page.click('#modal-root .sheet-close'); await page.waitForTimeout(300);
    ok('sheets: × closes', !(await page.$('#modal-root .modal')));
    await page.evaluate(() => document.getElementById('menu-themes').click()); await page.waitForTimeout(400);
    ok('sheets: nothing under the × in Themes', (await underX()) === '', await underX());
    await page.click('#modal-root .sheet-close'); await page.waitForTimeout(300);
    await page.click('#mobile-tabs [data-view="home"]'); await page.waitForTimeout(200);
    await page.goBack(); await page.waitForTimeout(300);
    ok('sheets: Back after closing returns to the previous view', (await hash(page)) === '#kanban', await hash(page));
    await page.click('#notif-button'); await page.waitForTimeout(300);
    const inbox = await page.$eval('#modal-root .modal', e => e.getBoundingClientRect().height);
    ok('inbox: full screen on phones', inbox === 844, String(inbox));
    await page.goBack(); await page.waitForTimeout(300);
    ok('inbox: Back closes it', !(await page.$('#modal-root .modal')));
    ok('sheets: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();

    const desk = await login(browser, { width: 1440, height: 900 });
    await board(desk);
    await desk.click('#board .card'); await desk.waitForTimeout(300);
    ok('morph: the card is the dialog while open', await desk.$eval('#board .card', e => getComputedStyle(e).visibility) === 'hidden');
    const w = await desk.$eval('#modal-root .modal', e => e.getBoundingClientRect().width);
    ok('sheets: desktop keeps a centred modal', w <= 760, String(w));
    ok('sheets: no × on desktop', !(await visible(desk, '#modal-root .sheet-close')));
    await desk.keyboard.press('Escape'); await desk.waitForTimeout(300);
    ok('sheets: Escape closes on desktop', !(await desk.$('#modal-root .modal')));
    ok('morph: the card is back after closing, with focus', await desk.$eval('#board .card', e => getComputedStyle(e).visibility === 'visible' && document.activeElement === e));
    ok('sheets: Escape leaves the view alone', (await hash(desk)) === '#kanban');
    await desk.click('#tasks-switch [data-mode="table"]'); await desk.waitForTimeout(200);
    await desk.goBack(); await desk.waitForTimeout(300);
    ok('sheets: desktop Back still moves between views', (await hash(desk)) === '#kanban', await hash(desk));
    await desk.context().close();
  },

  async home(browser) {
    for (const [w, cols] of [[2560, 4], [1440, 3], [900, 2], [390, 1]]) {
      const page = await login(browser, { width: w, height: 900 });
      await page.waitForSelector('.home-grid');
      ok(`home ${w}: ${cols} column(s)`, (await page.$$('.home-col')).length === cols);
      ok(`home ${w}: 11 panels`, (await page.$$('.home-section')).length === 11);
      ok(`home ${w}: 2 tiles`, (await page.$$('.home-tile')).length === 2);
      if (w === 390) {
        const order = await page.$$eval('.home-section', els => els.map(e => e.className.match(/home-(\w+)$/)[1]).join());
        ok('home phone: panel order', order === 'myday,weather,automation,reminders,momentum,systems,cards,epics,activity,ideas,watching', order);
      }
      await page.context().close();
    }
    {
      // Open tasks tile: Tasks filtered to me, other filters cleared, same count as the tile.
      const page = await login(browser, { width: 1440, height: 900 });
      await page.waitForSelector('.home-tile');
      await page.evaluate(() => { const c = document.getElementById('category-filter'); c.value = c.options[1].value; c.dispatchEvent(new Event('change')); });
      const count = Number(await page.$eval('.home-tile b', e => e.textContent));
      await page.click('.home-tile'); await page.waitForTimeout(300);
      ok('home: Open tasks goes to Tasks', await page.evaluate(() => location.hash === '#tasks'));
      ok('home: Open tasks filters to me', await page.evaluate(() => document.getElementById('owner-filter').value === String(Homebase.state.user.id)));
      ok('home: Open tasks clears other filters', await page.$eval('#category-filter', e => e.value === ''));
      const shown = await page.$$eval('#tasks-root .task-row:not(.is-done)', els => els.length);
      ok('home: Tasks shows the tile\'s count', shown === count, shown + ' vs ' + count);
      await page.context().close();
    }
    const page = await login(browser, { width: 1440, height: 900 });
    await page.waitForSelector('.home-grid');
    ok('home: greeting kept', (await page.$eval('.home-intro h2', e => e.textContent)).startsWith('Hi, '));
    ok('home: decisions count = 3', (await page.$eval('.home-automation .home-count', e => e.textContent)) === '3');
    ok('home: epics with progress', (await page.$$('.home-epics .epic-bar')).length === 2);
    ok('home: Momentum counts the three seeded Done cards', /3 tasks completed this week/.test(await page.$eval('.home-momentum', e => e.textContent)));
    ok('home: Momentum has seven days, today marked', (await page.$$('.momentum-day')).length === 7 && (await page.$$('.momentum-day.is-today')).length === 1);
    const day = () => page.$eval('.home-myday', e => [...e.querySelectorAll('b')].map(b => b.textContent).concat(e.querySelector('.day-ring').textContent, parseInt(e.querySelector('.day-head span').textContent, 10)).map(v => parseInt(v, 10)));
    const dayBefore = await day();
    ok('home: My day adds up', dayBefore[2] === 3 && dayBefore[0] === dayBefore[2] + dayBefore[4] && dayBefore[1] > 0
      && dayBefore[3] === Math.floor(100 * dayBefore[2] / dayBefore[0]), dayBefore.join());
    {
      // A browser on another date than the server (UTC here): the same numbers, and a line saying whose day it is.
      const far = new Date().getUTCHours() >= 10 ? 'Pacific/Kiritimati' : 'Pacific/Pago_Pago';
      const away = await login(browser, { width: 1440, height: 900 }, { timezoneId: far });
      await away.waitForSelector('.home-myday .day-ring');
      const numbers = p => p.$$eval('.home-myday b', els => els.map(e => e.textContent).join());
      ok('home: My day is the server\'s day in any time zone', (await numbers(away)) === (await numbers(page))
        && /the server’s date \(UTC\)/.test(await away.textContent('.home-myday')), await away.textContent('.home-myday'));
      await away.context().close();
    }
    const mentions = await page.$$eval('.home-activity-list, .home-section.home-activity .home-item', els => els.filter(e => /Jamie/.test(e.textContent) && /Review Homebase release notes/.test(e.textContent)).length);
    ok('home: mention shown once in Recent activity', mentions === 1, String(mentions));
    await page.click('.home-section.home-watching .home-toggle');
    await page.reload(); await page.waitForSelector('.home-grid');
    ok('home: collapsed panel stays collapsed', await page.$eval('.home-section.home-watching', e => e.classList.contains('is-collapsed')));
    await page.click('.home-section.home-watching .home-toggle');
    ok('home: Show all expands open cards', await (async () => {
      const before = await page.$$eval('.home-section.home-cards .home-item', els => els.length);
      await page.click('.home-section.home-cards .home-more');
      const after = await page.$$eval('.home-section.home-cards .home-item', els => els.length);
      return after > before;
    })());
    // Weather: no place yet, so the admin gets the town search; the search and forecast are faked (no internet needed).
    ok('home: weather asks the admin for the town', !!(await page.$('.home-weather .weather-pick input[type=search]')));
    await page.route('**/api/weather/places*', r => r.fulfill({ json: [{ name: 'Springfield, Illinois, US', latitude: 39.8, longitude: -89.6 }] }));
    await page.fill('.home-weather .weather-pick input[type=search]', 'Springfield');
    await page.click('.home-weather .weather-pick button[type=submit]');
    await page.click('.home-weather .weather-results .home-link');
    await page.waitForTimeout(400);
    ok('home: picking a town saves it', (await page.$eval('.home-weather', e => e.textContent)).includes('Springfield'));
    await page.route('**/api/weather', r => r.fulfill({ json: { place: { name: 'Springfield, Illinois, US', latitude: 39.8, longitude: -89.6, units: 'fahrenheit' },
      reading: { fetched_at: Math.floor(Date.now() / 1000), temperature: 42, code: 61, days: [
        { date: '2026-12-18', code: 61, high: 51, low: 38 }, { date: '2026-12-19', code: 0, high: 48, low: 30 }, { date: '2026-12-20', code: 71, high: 33, low: 25 }] } } }));
    await page.reload(); await page.waitForSelector('.home-weather .weather-temp');
    ok('home: weather shows now and three days', (await page.$eval('.home-weather .weather-temp', e => e.textContent)) === '42°F'
      && (await page.$$('.home-weather .weather-day')).length === 3, await page.$eval('.home-weather', e => e.textContent));
    await page.unroute('**/api/weather');
    await page.evaluate(() => Homebase.api.clearWeatherPlace());
    ok('home: My day lists today\'s reminder with a lock', await page.$$eval('.home-myday .day-list .rem-row', els =>
      els.some(e => e.textContent.includes('Review backup report') && e.querySelector('.rem-lock'))));
    ok('home: My day lists your tasks with circles', (await page.$$('.home-myday .day-list .task-row .task-circle')).length > 0);
    ok('home: Coming up has only what is after today', !(await page.$eval('.home-section.home-reminders', e => e.textContent)).includes('Review backup report')
      && (await page.$eval('.home-section.home-reminders', e => e.textContent)).includes('Order printer filament'));
    const remBefore = await page.$$eval('.home-section.home-reminders .rem-row', els => els.length);
    const oneOff = await page.$$('.home-section.home-reminders .rem-row');
    for (const row of oneOff) { if (!(await row.$('.rem-repeat'))) { await (await row.$('.home-check')).click(); break; } }
    await page.waitForTimeout(800);
    const remAfter = await page.$$eval('.home-section.home-reminders .rem-row:not(.rem-done)', els => els.length);
    ok('home: ticking a reminder removes it', remAfter === remBefore - 1, `${remBefore} -> ${remAfter}`);
    const dayAfter = await day();
    ok('home: finishing a reminder moves My day on', dayAfter[0] === dayAfter[2] + dayAfter[4] && dayAfter[2] === dayBefore[2] + 1 && dayAfter[3] > dayBefore[3], dayBefore + ' -> ' + dayAfter);
    ok('home: Done recently lists it', (await page.$eval('.home-section.home-reminders', e => e.textContent)).includes('Done recently'));
    await page.click('.home-section.home-reminders .home-add-wrap summary');
    ok('home: Add reminder form opens', await visible(page, '.home-section.home-reminders .rem-form input[type="text"]'));
    await page.click('.home-epic-link'); await page.waitForTimeout(400);
    ok('home: project opens Tasks filtered', (await hash(page)) === '#tasks' && (await page.$eval('#epic-filter', e => e.value)) !== '');
    await page.$eval('#epic-filter', e => { e.value = ''; e.dispatchEvent(new Event('change')); }); await page.click('#tab-home'); await page.waitForTimeout(400);
    await page.click('.home-section.home-automation .home-head-link'); await page.waitForTimeout(200);
    ok('home: See all → findings', (await hash(page)) === '#automation');
    await page.click('#tab-home'); await page.waitForTimeout(400);
    ok('home: second tile counts open notes', (await page.$eval('.home-tile:nth-child(2)', e => e.textContent)).startsWith('Notes'));
    await page.click('.home-tile:nth-child(2)'); await page.waitForTimeout(300);
    ok('home: Notes tile opens Notes', (await hash(page)) === '#notes');
    ok('home: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();
  },

  async calendar(browser) {
    const page = await login(browser, { width: 390, height: 844 }, { hasTouch: true, isMobile: true });
    await page.evaluate(() => localStorage.setItem('homebase.calendarMode', 'week'));
    await page.goto(BASE + '/#calendar'); await page.reload(); await page.waitForTimeout(600);
    ok('calendar: remembers the last mode (not forced to Agenda)', await page.$eval('#cal-mode-week', e => e.getAttribute('aria-pressed') === 'true'));
    await page.click('#cal-mode-agenda'); await page.waitForTimeout(300);
    ok('calendar: Agenda mode shows days', (await page.$$('.cal-agenda-day')).length > 0);
    const titles = await page.$$eval('.cal-agenda .cal-item-title', els => els.map(e => e.textContent));
    ok('calendar: each card once in Agenda', titles.length === new Set(titles).size, titles.join('|'));
    await page.reload(); await page.waitForTimeout(500);
    ok('calendar: Agenda remembered', await page.$eval('#cal-mode-agenda', e => e.getAttribute('aria-pressed') === 'true'));
    const label1 = await page.$eval('#cal-month-label', e => e.textContent);
    await page.click('#cal-next'); await page.waitForTimeout(200);
    ok('calendar: arrows move four weeks', (await page.$eval('#cal-month-label', e => e.textContent)) !== label1);
    await page.click('#cal-today'); await page.waitForTimeout(200);
    ok('calendar: Today returns', (await page.$eval('#cal-month-label', e => e.textContent)) === label1);
    await page.click('#mobile-more'); await page.click('#more-menu [data-action="search"]');
    await page.fill('#card-search', 'boot drives'); await page.waitForTimeout(400);
    ok('calendar: search narrows Agenda', (await page.$$eval('.cal-agenda .cal-item-title', els => els.length)) === 1);
    await page.fill('#card-search', ''); await page.waitForTimeout(300);
    await page.click('.cal-agenda .cal-item'); await page.waitForTimeout(300);
    ok('calendar: tapping a card opens it', !!(await page.$('#modal-root .modal')));
    await page.goBack(); await page.waitForTimeout(300);
    await page.click('.cal-agenda-more .cal-add'); await page.waitForTimeout(300);
    ok('calendar: add card from Agenda', (await page.$eval('#modal-root', e => e.textContent)).includes('New task'));
    await page.goBack(); await page.waitForTimeout(300);
    // Overdue from before the four weeks shown: an open card is listed, a Done one never is.
    const old = await page.evaluate(async () => {
      const day = new Date(Date.now() - 60 * 864e5).toISOString().slice(0, 10);
      const flows = Homebase.state.workflows;   // what Agenda itself uses: the last status is Done
      const doneKey = flows[flows.length - 1].status;
      const cards = await Homebase.api.getCards();
      const open = cards.find(c => c.status !== doneKey);
      const closed = cards.find(c => c.status !== doneKey && c.id !== open.id);
      const keep = [open, closed].map(c => ({ id: c.id, status: c.status, start_date: c.start_date, due_date: c.due_date }));
      await Homebase.api.updateCard(open.id, { start_date: null, due_date: day });
      await Homebase.api.updateCard(closed.id, { start_date: null, due_date: day, status: doneKey });
      return { keep, open: open.title, closed: closed.title };
    });
    await page.reload(); await page.waitForTimeout(600);
    const overdue = () => page.$$eval('.cal-agenda-day--overdue .cal-item-title', els => els.map(e => e.textContent));
    ok('calendar: old open card under Overdue', (await overdue()).includes(old.open), (await overdue()).join('|'));
    ok('calendar: old Done card not under Overdue', !(await overdue()).includes(old.closed));
    ok('calendar: old Done card nowhere in Agenda', !(await page.$$eval('.cal-agenda .cal-item-title', els => els.map(e => e.textContent))).includes(old.closed));
    await page.click('#cal-next'); await page.waitForTimeout(200);
    ok('calendar: no Overdue in the next four weeks', !(await page.$('.cal-agenda-day--overdue')));
    await page.evaluate(async keep => { for (const c of keep) await Homebase.api.updateCard(c.id, c); }, old.keep);
    await page.evaluate(() => localStorage.setItem('homebase.calendarMode', 'month'));
    ok('calendar: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();
  },

  async kanban(browser) {
    const page = await login(browser, { width: 390, height: 844 }, { hasTouch: true, isMobile: true });
    await page.click('#mobile-tabs-end [data-view="tasks"]'); await page.click('#tasks-switch [data-mode="kanban"]'); await page.waitForTimeout(300);
    ok('kanban phone: status chips', (await page.$$('#board-strip button')).length === 3);
    ok('kanban phone: first chip current', await page.$eval('#board-strip button', e => e.getAttribute('aria-current') === 'true'));
    const width = await page.$eval('#board .column', e => e.getBoundingClientRect().width);
    ok('kanban phone: one column fills the screen', width > 330 && width < 390, String(width));
    ok('kanban phone: page does not scroll sideways', await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    await page.click('#board-strip button:nth-child(2)'); await page.waitForTimeout(800);
    ok('kanban phone: chip jumps to its column', await page.$eval('#board-strip button:nth-child(2)', e => e.getAttribute('aria-current') === 'true'));
    const lit = await page.evaluate(() => { const b = document.querySelector('#board-strip button:nth-child(3)'); b.click(); return b.getAttribute('aria-current'); });
    ok('kanban phone: tapped chip lights at once', lit === 'true');
    await page.waitForTimeout(800);
    ok('kanban phone: tapped chip stays lit after the slide', await page.$eval('#board-strip button:nth-child(3)', e => e.getAttribute('aria-current') === 'true'));
    await page.click('#board-strip button:nth-child(2)'); await page.waitForTimeout(800);
    ok('kanban phone: no drag between columns', await page.evaluate(() => {
      const s = Sortable.get(document.querySelector('#board .card-list'));
      const g = s.option('group');
      return g.checkPull === undefined ? (g.pull === false) : !g.checkPull(s, s, null, null);
    }));
    ok('kanban phone: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();

    const desk = await login(browser, { width: 1440, height: 900 });
    await board(desk);
    ok('kanban desktop: no chips', !(await visible(desk, '#board-strip')));
    ok('kanban desktop: drag between columns allowed', await desk.evaluate(() => {
      const s = Sortable.get(document.querySelector('#board .card-list'));
      const g = s.option('group'); return g.checkPull ? !!g.checkPull(s, s, null, null) : g.pull !== false;
    }));
    const title = await desk.$eval('#board .column:nth-child(1) .card .card-title, #board .column:nth-child(1) .card h3', e => e.textContent).catch(() => null);
    const ipBefore = await desk.$$eval('#board .column:nth-child(2) .card', els => els.length);
    const src = await desk.$('#board .column:nth-child(1) .card');
    const dst = await desk.$('#board .column:nth-child(2) .card-list');
    const a = await src.boundingBox(); const b = await dst.boundingBox();
    await desk.mouse.move(a.x + 40, a.y + 20); await desk.mouse.down();
    await desk.mouse.move(a.x + 60, a.y + 40, { steps: 5 });
    await desk.mouse.move(b.x + 60, b.y + 30, { steps: 20 }); await desk.mouse.up();
    await desk.waitForTimeout(1200);
    const inProgress = await desk.$$eval('#board .column:nth-child(2) .card', els => els.length);
    ok('kanban desktop: card dragged to another column', inProgress === ipBefore + 1, 'in progress now ' + inProgress + (title ? ' (' + title + ')' : ''));
    ok('kanban desktop: no page errors', desk.errors.length === 0, desk.errors.join('; '));
    await desk.context().close();
  },

  // The server stops answering: what was tried is undone on screen, and works again once it's back.
  async offline(browser) {
    const page = await login(browser, { width: 1440, height: 900 });
    const cut = () => page.route('**/api/**', r => r.abort());
    const back = () => page.unroute('**/api/**');
    const drag = async (from, x, y) => {
      await page.mouse.move(from.x + 40, from.y + 20); await page.mouse.down();
      await page.mouse.move(from.x + 60, from.y + 40, { steps: 5 });
      await page.mouse.move(x, y, { steps: 20 }); await page.mouse.up(); await page.waitForTimeout(1000);
    };
    await page.click('#tab-tasks'); await page.click('#tasks-switch [data-mode="tasks"]'); await page.waitForTimeout(200);
    const id = await page.$eval('#tasks-root .task-circle[data-fill="0"]', e => e.closest('.task-row').dataset.id);
    const circle = `#tasks-root .task-row[data-id="${id}"] .task-circle`;
    await cut(); await page.click(circle); await page.waitForTimeout(600);
    ok('offline: a circle goes back and can be tapped', await page.$eval(circle, e => e.dataset.fill === '0' && !e.disabled));
    await back(); await page.click(circle); await page.waitForTimeout(600);
    ok('offline: and works once the server is back', await page.$eval(circle, e => e.dataset.fill === '1'));

    await board(page);
    const column = cid => page.$eval(`#board .card[data-id="${cid}"]`, e => [...document.querySelectorAll('#board .column')].indexOf(e.closest('.column')));
    const card = await page.$('#board .column:nth-child(1) .card');
    const cid = await card.evaluate(e => e.dataset.id);
    const to = await (await page.$('#board .column:nth-child(2) .card-list')).boundingBox();
    await cut(); await drag(await card.boundingBox(), to.x + 60, to.y + 30);
    ok('offline: a dragged card goes back to its column', await column(cid) === 0, 'column ' + await column(cid));
    await back();

    await page.click('#tab-ideas'); await page.waitForTimeout(600);
    const note = '#ideas-open > li';
    const nid = await page.$eval(note, e => e.dataset.id);
    const spot = () => page.$eval(`#ideas-open > li[data-id="${nid}"]`, e => [e.offsetLeft, e.offsetTop].join());
    const before = await spot(), box = await (await page.$(note)).boundingBox();
    await cut(); await drag(box, box.x + 300, box.y + 200);
    ok('offline: a dragged note goes back to its spot', await spot() === before, before + ' → ' + await spot());
    await back(); await drag(await (await page.$(note)).boundingBox(), box.x + 300, box.y + 200);
    ok('offline: and can be moved once the server is back', await spot() !== before);
    await page.evaluate(() => Homebase.api.request('POST', '/api/users', { username: 'den', password: 'den-screen-password', role: 'dashboard' }));
    ok('offline: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();

    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const tab = await ctx.newPage();
    tab.errors = []; tab.on('pageerror', e => tab.errors.push(e.message));
    await tab.goto(BASE + '/login');
    await tab.fill('#username', 'den'); await tab.fill('#password', 'den-screen-password');
    await Promise.all([tab.waitForURL(u => !String(u).includes('/login')), tab.press('#password', 'Enter')]);
    await tab.waitForSelector('.dash-person, .dash-empty');
    await tab.route('**/api/dashboard/calendar*', r => r.abort());
    await tab.click('[data-show="calendar"]'); await tab.waitForTimeout(200);
    await tab.click('#dash-cal-next'); await tab.waitForTimeout(200);
    await tab.unroute('**/api/dashboard/calendar*');
    await tab.click('#dash-cal-next'); await tab.waitForTimeout(400);
    const now = new Date();
    const wanted = new Date(now.getFullYear(), now.getMonth() + 2, 1).toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
    ok('offline: the screen\u2019s calendar buttons work after a failed load', await tab.textContent('#dash-cal-month') === wanted, await tab.textContent('#dash-cal-month'));
    ok('offline: no page errors on the screen', tab.errors.length === 0, tab.errors.join('; '));
    await ctx.close();
  },

  async select(browser) {
    const page = await login(browser, { width: 1440, height: 900 });
    const text = sel => page.$eval(sel, e => e.textContent);
    const status = () => page.evaluate(() => Homebase.state.cards.reduce((n, c) => { n[c.status] = (n[c.status] || 0) + 1; return n; }, {}));
    await board(page);
    const before = await status();
    await page.click('#select-start');
    await page.click('#board .column:nth-child(1) .card'); await page.waitForTimeout(300);
    ok('select: a click picks the task, no dialog', !(await page.$('#modal-root .modal')) && await text('#select-count') === '1 task selected');
    ok('select: a task that isn\u2019t Done can\u2019t be archived', await page.$eval('#select-archive', e => e.disabled));
    await page.focus('#board .column:nth-child(1) .card'); await page.keyboard.press('Enter');
    ok('select: Enter unpicks it', await text('#select-count') === '0 tasks selected' && !(await page.$('#modal-root .modal')));
    await page.click('#select-done');
    ok('select: all Done picked', await text('#select-archive') === 'Archive ' + before.done, await text('#select-archive'));
    await page.fill('#card-search', 'Ship 1.0'); await page.waitForTimeout(400);
    ok('select: tasks hidden by a filter are left out', await text('#select-archive') === 'Archive 1', await text('#select-archive'));
    await page.click('#select-archive'); await page.waitForTimeout(800);
    const after = await status();
    ok('select: only the shown one was archived', after.done === before.done - 1 && after.todo === before.todo, JSON.stringify(after));
    ok('select: selecting ends', !(await visible(page, '#select-bar')) && await visible(page, '#select-start'));
    await page.fill('#card-search', ''); await page.waitForTimeout(400);
    await page.click('#tasks-switch [data-mode="table"]'); await page.click('#select-start');
    await page.click('#card-table-body tr:nth-child(1)'); await page.click('#card-table-body tr:nth-child(2)');
    await page.click('#tasks-switch [data-mode="tasks"]'); await page.waitForTimeout(300);
    ok('select: the choice follows to the list', await page.$$eval('#tasks-root .is-picked', els => els.length) === 2);
    await page.click('#tasks-root .is-picked .task-circle'); await page.waitForTimeout(300);
    ok('select: a circle picks instead of advancing', await text('#select-count') === '1 task selected' && (await status()).todo === after.todo);
    await page.click('#select-delete'); await page.waitForTimeout(200);
    ok('select: delete asks first', (await status()).todo === after.todo && await visible(page, '#confirm-root .btn-danger'));
    await page.click('#confirm-root .btn-danger'); await page.waitForTimeout(800);
    ok('select: deleted after confirming', (await status()).todo === after.todo - 1);
    await page.click('#select-start'); await page.click('#tab-home'); await page.waitForTimeout(300);
    ok('select: leaving Tasks ends it', !(await visible(page, '#select-bar')));
    ok('select: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();
    const phone = await login(browser, { width: 390, height: 844 }, { hasTouch: true, isMobile: true });
    await phone.goto(BASE + '/#kanban'); await phone.waitForTimeout(300);
    await phone.click('#select-start'); await phone.waitForTimeout(200);
    ok('select phone: the bar can be tapped', await phone.$eval('#select-cancel', e => { const r = e.getBoundingClientRect(); return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === e; }));
    ok('select phone: nothing wider than the screen', await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    if (process.env.SHOTS) await phone.screenshot({ path: process.env.SHOTS + '/phone.png' });
    await phone.context().close();
    if (process.env.SHOTS) {
      const d = await login(browser, { width: 1440, height: 900 });
      await board(d); await d.click('#select-start'); await d.click('#select-done'); await d.waitForTimeout(300);
      await d.screenshot({ path: process.env.SHOTS + '/desktop.png' }); await d.context().close();
    }
  },

  async arrange(browser) {
    const widgets = (page) => page.$$eval('.home-col', cols => cols.map(c =>
      Array.from(c.querySelectorAll(':scope > .home-section')).map(e => e.dataset.widget)));
    // Phone: arrows, one column.
    const page = await login(browser, { width: 390, height: 844 }, { hasTouch: true, isMobile: true });
    await page.waitForSelector('.home-grid'); await page.waitForTimeout(400);
    ok('arrange: cog shown on phones', await visible(page, '.home-arrange'));
    await page.click('.home-arrange'); await page.waitForTimeout(300);
    ok('arrange: stays on Home, no dialog', !(await page.$('#modal-root .modal')) && await visible(page, '.home-arrange-bar'));
    ok('arrange: widgets show move arrows', await visible(page, '[data-widget="activity"] .home-move-btn[data-move="up"]'));
    ok('arrange: no left/right on phones', !(await visible(page, '[data-widget="activity"] .home-move-btn[data-move="left"]')));
    for (let i = 0; i < 5; i += 1) await page.click('[data-widget="activity"] .home-move-btn[data-move="up"]');
    await page.click('.home-arrange-bar .btn-primary'); await page.waitForTimeout(500);
    const phone = (await widgets(page))[0].join();
    ok('arrange: phone shows the new order', phone.startsWith('myday,weather,automation,activity,attention'), phone);
    ok('arrange: arrange mode ends on Done', !(await page.$('.home-arrange-bar')) && !(await page.$('.is-arranging')));
    await page.reload(); await page.waitForSelector('.home-grid'); await page.waitForTimeout(500);
    ok('arrange: phone order kept after reload', (await widgets(page))[0].join() === phone);
    ok('arrange: phone no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();

    // Desktop: drag with the mouse.
    const desk = await login(browser, { width: 1440, height: 900 });
    await desk.waitForSelector('.home-grid'); await desk.waitForTimeout(500);
    const before = await widgets(desk);
    ok('arrange: desktop layout separate from phone', before[0][0] !== 'activity', JSON.stringify(before));
    await desk.click('.home-arrange'); await desk.waitForTimeout(300);
    const a = await (await desk.$('[data-widget="watching"] .home-section-title')).boundingBox();
    const col3 = await (await desk.$$('.home-col'))[2].boundingBox();
    await desk.mouse.move(a.x + 30, a.y + 10); await desk.mouse.down();
    await desk.mouse.move(a.x + 50, a.y + 30, { steps: 5 });
    await desk.mouse.move(col3.x + 60, col3.y + 15, { steps: 25 });
    await desk.waitForTimeout(200); await desk.mouse.move(col3.x + 70, col3.y + 20, { steps: 3 });
    await desk.waitForTimeout(200); await desk.mouse.up();
    await desk.waitForTimeout(300);
    const moved = await widgets(desk);
    ok('arrange: drag moved Watching to column 3', moved[2].includes('watching') && !moved[0].includes('watching'), JSON.stringify(moved));
    await desk.click('[data-widget="cards"] .home-move-btn[data-move="left"]');
    ok('arrange: left arrow moves to column 1', (await widgets(desk))[0].includes('cards'), JSON.stringify(await widgets(desk)));
    const arranged = await widgets(desk);
    const sideOrder = p => p.$$eval('.sidebar .view-tabs .tab', els => els.map(e => e.id.slice(4)).join());
    const start = (await sideOrder(desk)).split(',');
    const first = start[0];
    await desk.focus('#tab-' + first); await desk.keyboard.press('Alt+ArrowDown'); await desk.keyboard.press('Alt+ArrowDown');
    const expect = start.slice(1, 3).concat(first, start.slice(3)).join();
    ok('arrange: Alt+↓ moves a sidebar view', (await sideOrder(desk)) === expect, await sideOrder(desk) + ' vs ' + expect);
    await desk.click('#tab-' + start[1]); await desk.waitForTimeout(200);
    ok('arrange: clicking a view while arranging stays on Home', await shown(desk, 'home') && await visible(desk, '.home-arrange-bar'));
    const top = (await sideOrder(desk)).split(',')[0];
    await desk.dragAndDrop('#tab-calendar', '#tab-' + top); await desk.waitForTimeout(300);
    ok('arrange: drag moves a sidebar view', (await sideOrder(desk)).startsWith('calendar,' + (top === 'calendar' ? '' : top)), await sideOrder(desk));
    const sideArranged = await sideOrder(desk);
    await desk.click('.home-arrange-bar .btn-primary'); await desk.waitForTimeout(500);
    await desk.goto(BASE + '/#home');   // Home is no longer the first view, so say where
    await desk.waitForSelector('.home-grid'); await desk.waitForTimeout(500);
    ok('arrange: sidebar order kept after reload', (await sideOrder(desk)) === sideArranged, await sideOrder(desk));
    ok('arrange: desktop layout kept after reload', JSON.stringify(await widgets(desk)) === JSON.stringify(arranged), JSON.stringify(await widgets(desk)));
    ok('arrange: content shows again after Done', await visible(desk, '[data-widget="cards"] .home-card, [data-widget="cards"] li, [data-widget="cards"] button.home-item'));
    // Cancel drops changes; Escape too.
    await desk.click('.home-arrange');
    await desk.click('[data-widget="cards"] .home-move-btn[data-move="right"]');
    await desk.focus('#tab-calendar'); await desk.keyboard.press('Alt+ArrowUp');
    await desk.click('.home-arrange-bar .btn:nth-child(2)'); await desk.waitForTimeout(200);
    ok('arrange: Cancel puts it back', JSON.stringify(await widgets(desk)) === JSON.stringify(arranged));
    ok('arrange: Cancel puts the sidebar back', (await sideOrder(desk)) === sideArranged, await sideOrder(desk));
    await desk.click('.home-arrange'); await desk.keyboard.press('Escape'); await desk.waitForTimeout(200);
    ok('arrange: Escape leaves arrange mode', !(await desk.$('.is-arranging')));
    // Tiles: × takes one off, the shelf adds others, kept after a reload; a tile doesn't navigate while arranging.
    const tileNames = () => desk.$$eval('.home-tiles .home-tile', els => els.map(e => e.dataset.tile).join());
    await desk.click('.home-arrange');
    await desk.click('.home-tile[data-tile="tasks"]'); await desk.waitForTimeout(150);
    ok('arrange: clicking a tile while arranging stays on Home', await shown(desk, 'home') && await visible(desk, '.home-arrange-bar'));
    await desk.click('.home-tile[data-tile="ideas"] [data-move="remove"]');
    await desk.click('[data-add-tile="done"]'); await desk.click('[data-add-tile="reminders"]');
    ok('arrange: tiles removed and added', (await tileNames()) === 'tasks,done,reminders', await tileNames());
    await desk.click('.home-arrange-bar .btn-primary'); await desk.waitForTimeout(500);
    await desk.reload(); await desk.waitForSelector('.home-grid'); await desk.waitForTimeout(400);
    ok('arrange: tiles kept after reload', (await tileNames()) === 'tasks,done,reminders', await tileNames());
    await desk.evaluate(() => Homebase.api.updatePreferences({ home_tiles: null }));
    await desk.reload(); await desk.waitForSelector('.home-grid'); await desk.waitForTimeout(400);
    // Remove widgets with ×, add one back, and keep it after a reload.
    const onHome = async () => (await widgets(desk)).flat();
    const take = (name) => desk.click(`[data-widget="${name}"] [data-move="remove"]`);
    await desk.click('.home-arrange');
    ok('arrange: at first only the spare tiles to add back', (await desk.$$eval('.home-shelf button', b => b.map(e => e.dataset.addTile).join())) === 'reminders,projects,done');
    await take('momentum'); await take('ideas');
    ok('arrange: × removes a widget and offers it back', !(await onHome()).includes('momentum') && (await desk.$$eval('.home-shelf button[data-add]', b => b.map(e => e.textContent).join())) === '+ Momentum,+ Notes');
    await desk.keyboard.press('Escape'); await desk.waitForTimeout(200);
    ok('arrange: Escape keeps the removed ones', (await onHome()).includes('momentum'));
    await desk.click('.home-arrange'); await take('momentum'); await take('ideas');
    await desk.click('.home-arrange-bar .btn-primary'); await desk.waitForTimeout(500);
    await desk.reload(); await desk.waitForSelector('.home-grid'); await desk.waitForTimeout(500);
    ok('arrange: removed widgets stay removed', (await onHome()).length === 9 && !(await onHome()).includes('ideas'), (await onHome()).join());
    await desk.click('.home-arrange'); await desk.click('[data-add="ideas"]');
    ok('arrange: an added widget can be moved at once', await visible(desk, '[data-widget="ideas"] [data-move="up"]'));
    await desk.click('.home-arrange-bar .btn-primary'); await desk.waitForTimeout(500);
    await desk.reload(); await desk.waitForSelector('.home-grid'); await desk.waitForTimeout(500);
    ok('arrange: the added one is back, the other isn\'t', (await onHome()).includes('ideas') && !(await onHome()).includes('momentum'), (await onHome()).join());
    // Reset: back to the default layout for 3 columns.
    await desk.click('.home-arrange'); await desk.click('.home-arrange-bar .btn:nth-child(1)'); await desk.waitForTimeout(500);
    ok('arrange: Reset goes back to the default', JSON.stringify(await widgets(desk)) === JSON.stringify(before), JSON.stringify(await widgets(desk)) + ' vs ' + JSON.stringify(before));
    ok('arrange: Reset puts the sidebar back too', (await sideOrder(desk)) === (await desk.evaluate(() => Homebase.TABS.join())), await sideOrder(desk));
    // Escape on a card with edits asks first.
    await desk.goto(BASE + '/#kanban'); await desk.waitForSelector('#board .card');
    await desk.click('#board .card'); await desk.waitForSelector('#modal-root input[name="title"]');
    await desk.fill('#modal-root input[name="title"]', 'edited, not saved');
    await desk.locator('#modal-root .modal').click({ position: { x: 5, y: 5 } }); await desk.keyboard.press('Escape'); await desk.waitForTimeout(200);
    ok('card: Escape with edits asks first', Boolean(await desk.$('#confirm-root .modal')) && Boolean(await desk.$('#modal-root .modal')));
    await desk.keyboard.press('Escape'); await desk.waitForTimeout(200);
    ok('card: Escape on the question keeps the card', !(await desk.$('#confirm-root .modal')) && Boolean(await desk.$('#modal-root .modal')));
    await desk.mouse.click(3, 3); await desk.waitForTimeout(200);
    ok('card: click outside with edits asks too', Boolean(await desk.$('#confirm-root .modal')));
    await desk.click('#confirm-root .btn-primary, #confirm-root .btn-danger'); await desk.waitForTimeout(200);
    ok('card: Discard closes it', !(await desk.$('#modal-root .modal')));
    ok('arrange: desktop no page errors', desk.errors.length === 0, desk.errors.join('; '));
    await desk.context().close();

    // Put the phone order back so other checks see the default.
    const p2 = await login(browser, { width: 390, height: 844 }, { hasTouch: true, isMobile: true });
    await p2.waitForSelector('.home-grid');
    await p2.click('.home-arrange'); await p2.click('.home-arrange-bar .btn:nth-child(1)'); await p2.waitForTimeout(500);
    ok('arrange: phone reset', (await widgets(p2))[0][0] === 'myday');
    await p2.context().close();
  },

  async search(browser) {
    const page = await login(browser, { width: 1440, height: 900 });
    await page.waitForSelector('.home-grid');
    await page.click('#card-search'); await page.keyboard.type('boot');
    await page.waitForTimeout(200);
    const items = await page.$$eval('#search-results .search-title', els => els.map(e => e.textContent));
    ok('search: dropdown lists matching cards', items.length >= 1 && items[0].includes('boot drives'), items.join('|'));
    ok('search: combobox expanded', (await page.$eval('#card-search', e => e.getAttribute('aria-expanded'))) === 'true');
    await page.keyboard.press('ArrowDown');
    ok('search: arrow highlights', (await page.$$('#search-results [aria-selected="true"]')).length === 1);
    await page.keyboard.press('Enter'); await page.waitForTimeout(600);
    ok('search: goes to Kanban', await shown(page, 'kanban'));
    ok('search: opens the card', (await page.$eval('#modal-root input[name="title"]', e => e.value)).includes('boot drives'));
    ok('search: clears the search', (await page.$eval('#card-search', e => e.value)) === '');
    ok('search: card highlighted on board', (await page.$$('#board .card.search-found')).length === 1);
    await page.keyboard.press('Escape'); await page.waitForTimeout(300);
    const all = await page.$$eval('#board .card', els => els.filter(e => e.offsetParent).length);
    ok('search: whole board shows again', all > 3, String(all));
    await page.click('#card-search'); await page.keyboard.type('zzzz'); await page.waitForTimeout(200);
    ok('search: no-match message', (await page.$eval('#search-results', e => e.textContent)).includes('No tasks or notes match'));
    await page.click('.home-grid, #board', { force: true }).catch(() => {});
    await page.keyboard.press('Escape'); await page.waitForTimeout(100);
    ok('search: dropdown closes', await page.$eval('#search-results', e => e.hidden));
    // Mouse pick.
    await page.fill('#card-search', ''); await page.click('#card-search'); await page.keyboard.type('pi-hole');
    await page.waitForTimeout(200);
    await page.click('#search-results .search-item'); await page.waitForTimeout(600);
    ok('search: click opens the card', (await page.$eval('#modal-root input[name="title"]', e => e.value)).toLowerCase().includes('pi-hole'));
    await page.keyboard.press('Escape'); await page.waitForTimeout(300);
    // Notes: under their own heading, opened on the Notes page.
    await page.fill('#card-search', ''); await page.click('#card-search'); await page.keyboard.type('cable'); await page.waitForTimeout(400);
    ok('search: finds notes, under a Notes heading', (await page.textContent('#search-results .search-group')) === 'Notes'
      && (await page.$$eval('#search-results .search-title', els => els.map(e => e.textContent))).includes('Print modular cable organizers'));
    await page.click('#search-results .search-item:has-text("Print modular cable organizers")'); await page.waitForTimeout(600);
    ok('search: a note opens on Notes', await shown(page, 'ideas') && !!(await page.$('#modal-root .modal'))
      && (await page.$eval('#modal-root .modal', m => m.textContent.includes('cable') || [...m.querySelectorAll('input')].some(i => i.value.includes('cable')))));
    ok('search: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();

    const phone = await login(browser, { width: 390, height: 844 }, { hasTouch: true, isMobile: true });
    await phone.waitForSelector('.home-grid');
    await phone.click('#mobile-more'); await phone.click('[data-action="search"]');
    await phone.keyboard.type('boot'); await phone.waitForTimeout(200);
    ok('search phone: dropdown fits the screen', await phone.$eval('#search-results', e => { const r = e.getBoundingClientRect(); return !e.hidden && r.left >= 0 && r.right <= 390; }));
    await phone.tap('#search-results .search-item'); await phone.waitForTimeout(600);
    ok('search phone: opens the card on Kanban', await shown(phone, 'kanban') && !!(await phone.$('#modal-root .modal')));
    ok('search phone: no page errors', phone.errors.length === 0, phone.errors.join('; '));
    await phone.context().close();
  },

  // Ticket 12: a page open since before another device saved must not undo that save.
  async stale(browser) {
    const desk = await login(browser, { width: 1440, height: 900 });
    const phone = await login(browser, { width: 390, height: 844 }, { hasTouch: true, isMobile: true });
    const prefs = () => phone.evaluate(() => Homebase.api.getPreferences());
    await phone.evaluate(() => Homebase.api.updatePreferences({ home_layout: null, tab_order: null }));
    // Both pages are open; now the phone arranges Home and picks its bottom bar.
    await phone.click('.home-arrange'); await phone.click('.home-move-btn[data-move="down"]');
    await phone.click('.home-arrange-actions .btn-primary'); await phone.waitForTimeout(400);
    await phone.click('#mobile-more'); await phone.click('[data-action="edit-bar"]'); await phone.waitForTimeout(300);
    await phone.click('.edit-bar-item[data-tab="tasks"]'); await phone.click('.edit-bar-item[data-tab="calendar"]');
    await phone.click('.modal .btn-primary'); await phone.waitForTimeout(400);
    const bar = (await prefs()).tab_order.join();
    ok('stale: phone saved layout "1" and its bar', '1' in (await prefs()).home_layout && bar.startsWith('home,ideas,calendar'), bar);
    // The desktop page, loaded before all that, arranges Home without touching the sidebar.
    await desk.click('.home-arrange'); await desk.click('.home-move-btn[data-move="down"]');
    await desk.click('.home-arrange-actions .btn-primary'); await desk.waitForTimeout(400);
    const after = await prefs();
    ok('stale: desktop saved layout "3"', '3' in after.home_layout, Object.keys(after.home_layout).join());
    ok('stale: phone layout survives', '1' in after.home_layout, Object.keys(after.home_layout).join());
    ok('stale: phone bottom bar survives', after.tab_order.join() === bar, after.tab_order.join());
    // Reset on the desktop forgets only its own layout.
    await desk.click('.home-arrange'); await desk.click('.home-arrange-actions .btn:first-child'); await desk.waitForTimeout(400);
    const reset = await prefs();
    ok('stale: Reset keeps the phone layout', '1' in reset.home_layout && !('3' in reset.home_layout), Object.keys(reset.home_layout).join());
    await phone.evaluate(() => Homebase.api.updatePreferences({ home_layout: null, tab_order: null }));
    ok('stale: no page errors', desk.errors.length + phone.errors.length === 0, desk.errors.concat(phone.errors).join('; '));
    await desk.context().close(); await phone.context().close();
  },

  async bar(browser) {
    const page = await login(browser, { width: 390, height: 844 }, { hasTouch: true, isMobile: true });
    await page.waitForSelector('.home-grid');
    await page.click('#mobile-more');
    ok('bar: Edit bottom bar in More', await visible(page, '[data-action="edit-bar"]'));
    await page.click('[data-action="edit-bar"]'); await page.waitForTimeout(300);
    const pressed = () => page.$$eval('.edit-bar-item[aria-pressed="true"]', els => els.map(e => e.dataset.tab).join());
    const barNow = () => page.$$eval('.mobile-bar .mobile-label', els => els.map(e => e.textContent).join());
    ok('bar: no Inbox in the bar', !(await barNow()).includes('Inbox'), await barNow());
    ok('bar: three views, Create, More', (await barNow()) === 'Home,Notes,Tasks,More', await barNow());
    ok('bar: current three picked', (await pressed()) === 'home,ideas,tasks', await pressed());
    ok('bar: with three picked, the others are off', await page.$eval('.edit-bar-item[data-tab="calendar"]', e => e.disabled));
    await page.click('.edit-bar-item[data-tab="home"]');
    ok('bar: Save off with two picked', await page.$eval('.modal .btn-primary', e => e.disabled));
    ok('bar: unpicking one turns the others on', !(await page.$eval('.edit-bar-item[data-tab="calendar"]', e => e.disabled)));
    await page.click('.edit-bar-item[data-tab="calendar"]');
    ok('bar: the new pick goes last', (await pressed()) === 'ideas,tasks,calendar', await pressed());
    await page.click('.edit-bar-item[data-tab="ideas"]');
    await page.click('.edit-bar-item[data-tab="systems"]');
    await page.click('.modal .btn-primary'); await page.waitForTimeout(500);
    ok('bar: bottom bar updated', (await barNow()) === 'Tasks,Calendar,Systems,More', await barNow());
    await page.reload(); await page.waitForSelector('#mobile-tabs .mobile-label'); await page.waitForTimeout(300);
    ok('bar: kept after reload', (await barNow()) === 'Tasks,Calendar,Systems,More', await barNow());
    ok('bar: opens on the first one', await shown(page, 'tasks'));
    // Put it back to the default order.
    await page.evaluate(() => Homebase.api.updatePreferences({ tab_order: null }));
    ok('bar: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();
  },
  async motion(browser) {
    for (const reducedMotion of ['no-preference', 'reduce']) {
      const still = reducedMotion === 'reduce';
      const says = still ? 'motion off: ' : 'motion: ';
      const page = await login(browser, { width: 1440, height: 900 }, { reducedMotion });
      await board(page);
      // Runs a change and the refresh after it; returns what is moving on the board right then.
      const change = (method, path, body) => page.evaluate(async ([method, path, body]) => {
        const made = await Homebase.api.request(method, path, body);
        await Homebase.refresh();
        const id = made && made.id;
        const card = id && document.querySelector('#board .card[data-id="' + id + '"]');
        return { id, own: card ? card.getAnimations().map(a => a.effect.getKeyframes()[0].transform || a.animationName) : [],
          check: Boolean(card && card.querySelector('.done-mark')), leaving: document.querySelectorAll('.card-leaving').length };
      }, [method, path, body]);
      const settled = () => page.waitForFunction(() => !document.querySelector('.done-mark, .card-leaving') && !document.querySelector('.is-completed'));

      const made = await change('POST', '/api/cards', { title: 'Motion check' });
      ok(says + 'a new card slides in', made.own.includes('translateY(16px)') === !still, JSON.stringify(made));
      await page.waitForTimeout(400);
      const moved = await change('PATCH', '/api/cards/' + made.id, { status: 'in_progress', position: 0 });
      ok(says + 'a card glides to another column, without a check', moved.own.some(t => /^translate\(-/.test(t)) === !still && !moved.check, JSON.stringify(moved));
      await page.waitForTimeout(400);
      const done = await change('PATCH', '/api/cards/' + made.id, { status: 'done', position: 0 });
      ok(says + 'a finished card gets a check and glows', done.check === !still && done.own.includes('done-glow') === !still, JSON.stringify(done));
      await settled();
      const same = await page.evaluate(async () => { await Homebase.refresh(); return document.querySelectorAll('.done-mark').length
        + [...document.querySelectorAll('#board .card')].filter(c => c.getAnimations().length).length; });
      ok(says + 'nothing moves when nothing changed', same === 0, String(same));
      await page.evaluate(() => { const q = document.getElementById('card-search'); q.value = 'Motion check'; q.dispatchEvent(new Event('input')); });
      await page.waitForTimeout(400);
      const cleared = await page.evaluate(async () => { const q = document.getElementById('card-search'); q.value = ''; q.dispatchEvent(new Event('input'));
        await Homebase.refresh(); return document.querySelectorAll('.card-leaving').length; });
      ok(says + 'searching is not a change', cleared === 0, String(cleared));
      const gone = await change('DELETE', '/api/cards/' + made.id);
      ok(says + 'a deleted card folds up', gone.leaving === (still ? 0 : 1), JSON.stringify(gone));
      await settled();
      ok(says + 'and leaves nothing behind', (await page.$$('body > .card')).length === 0);

      // Through the dialog, as people do it: the save waits for the morph back, then the card gets its check.
      const viaDialog = await change('POST', '/api/cards', { title: 'Finish me' });
      await page.waitForTimeout(400);
      await page.click('#board .card[data-id="' + viaDialog.id + '"]'); await page.waitForSelector('#field-status');
      await page.waitForTimeout(400);
      await page.selectOption('#field-status', 'done'); await page.click('.modal .btn-primary');
      await page.waitForSelector('.card-list[data-status="done"] .card[data-id="' + viaDialog.id + '"]');
      ok(says + 'finishing it in its dialog too', Boolean(await page.$('.card[data-id="' + viaDialog.id + '"] .done-mark')) === !still);
      await settled();
      await page.mouse.move(0, 0);
      const border = () => page.$eval('#board .card', e => getComputedStyle(e).borderLeftColor + getComputedStyle(e).translate);
      const top = () => page.$eval('#board .card', e => getComputedStyle(e).borderTopColor);
      const [plain, stripe] = [await border(), await top()];
      await page.hover('#board .card'); await page.waitForTimeout(250);
      ok(says + 'a card under the pointer rises with a brighter border, and keeps its stripe', (await border()) !== plain
        && (await border()).endsWith('0px -2px') && (await top()) === stripe, plain + ' ' + await border());

      await page.click('#tab-home'); await page.waitForSelector('.rem-row');
      const rows = (await page.$$('.home-reminders .rem-row')).length;
      await page.click('.rem-row .home-check');
      if (!still) ok(says + 'a finished reminder gets a check', Boolean(await page.waitForSelector('.rem-row .done-mark', { timeout: 2000 }).catch(() => null)));
      await page.waitForSelector('.toast:has-text("Done")');
      ok(says + 'then it is done', (await page.$$('.home-reminders .rem-row .home-check:checked')).length === 0, String(rows));

      // Pages: what is moving right after a click on a tab.
      const go = tab => page.evaluate(async tab => {
        document.getElementById('tab-' + tab).click();
        await new Promise(r => window.addEventListener('hashchange', () => setTimeout(r, 0), { once: true }));
        const first = (e, pseudo) => e.getAnimations({ subtree: true }).filter(a => a.effect.target === e && a.effect.pseudoElement === pseudo)
          .map(a => a.effect.getKeyframes()[0].transform).join();
        return { page: first(document.getElementById('view-' + tab), null), glide: first(document.getElementById('tab-' + tab), '::before'),
          leaving: [...document.querySelectorAll('.page-leaving')].map(v => v.id + v.hidden).join(), wide: document.documentElement.scrollWidth > innerWidth };
      }, tab);
      await page.waitForTimeout(400);
      const on = await go('calendar');
      ok(says + 'a new page comes forward, the old one sinks back', still ? !on.page && !on.leaving
        : on.page === 'scale(0.96)' && on.leaving === 'view-hometrue' && !on.wide, JSON.stringify(on));
      ok(says + 'the highlight glides down to its tab', still ? !on.glide : /^translateY\(-\d/.test(on.glide), JSON.stringify(on));
      const back = await go('home');   // before the first change is over
      ok(says + 'and back, straight away', still ? !back.page
        : back.page === 'scale(0.96)' && back.leaving === 'view-calendartrue', JSON.stringify(back));
      // The boxes' delays, in reading order, and how far the first one is.
      const rising = view => page.evaluate(view => {
        const all = [...document.querySelectorAll('#view-' + view + ' :is(.home-tile, .home-section, .sys-window)')].flatMap(b => b.getAnimations()
          .filter(a => a.effect.getKeyframes()[0].transform === 'translateY(16px)').map(a => [b.getBoundingClientRect().top, a.effect.getTiming().delay, a.currentTime]));
        return { delays: all.map(a => a[1]), at: all.length ? all[0][2] : 0 };
      }, view);
      await go('systems'); await go('home');
      const rise = await rising('home');
      ok(says + 'Home’s boxes rise one after another', still ? !rise.delays.length
        : rise.delays.length > 4 && new Set(rise.delays).size === rise.delays.length && Math.max(...rise.delays) <= 200, JSON.stringify(rise));
      // Fresh data redraws Home: the new boxes must not start over.
      const redrawn = await page.evaluate(async () => {
        location.hash = 'kanban'; await new Promise(r => setTimeout(r, 400));
        document.getElementById('tab-home').click(); await new Promise(r => setTimeout(r, 100));
        const old = document.querySelector('.home-tile'); Homebase.home.render(); const box = document.querySelector('.home-tile');
        const a = box.getAnimations()[0]; return { fresh: old !== box, at: a ? a.currentTime : 0 };
      });
      ok(says + 'and carry on when Home is redrawn', redrawn.fresh && (still ? !redrawn.at : redrawn.at > 50), JSON.stringify(redrawn));
      await page.waitForTimeout(700);
      await page.evaluate(() => Homebase.home.render());
      ok(says + 'then later redraws move nothing', !(await rising('home')).delays.length);
      await go('systems'); await page.waitForTimeout(60);
      ok(says + 'the Systems windows rise too', ((await rising('systems')).delays.length > 0) === !still);
      await go('home'); await page.waitForTimeout(700);
      ok(says + 'one page is left, as it was', await page.evaluate(() => !document.querySelector('.page-leaving, .view[inert]')
        && [...document.querySelectorAll('.view')].filter(v => v.offsetWidth).map(v => v.id + v.style.cssText).join() === 'view-home'));
      ok(says + 'no page errors', page.errors.length === 0, page.errors.join('; '));
      await page.context().close();
    }
  },
  async surfaces(browser) {
    const page = await login(browser, { width: 1440, height: 900 });
    await board(page);
    const segments = (sel) => page.$$eval(sel, bars => bars.map(b => [...b.children].map(s => s.className.replace('is-', '')[0] || '-').join('')));
    const epics = await page.evaluate(() => Homebase.state.epics.filter(e => e.card_count).map(e => [e.card_count, e.done_count]));
    await page.evaluate(() => Homebase.epics.open()); await page.waitForSelector('.modal .epic-bar');
    const bars = await segments('.modal .epic-bar');
    ok('surfaces: an epic has one segment per card, done ones first', epics.every(([all, done]) =>
      bars.some(b => b.length === all && b.startsWith('d'.repeat(done)) && b.split('d').length - 1 === done)) && bars.some(b => /^d+s+-+$/.test(b)), bars.join());
    const many = await page.evaluate(() => [[200, 199], [200, 200], [0, 0]].map(([card_count, done_count]) => {
      const bar = Homebase.epicBar({ id: -1, title: 'x', color: 'red', card_count, done_count });
      return [bar.children.length, bar.querySelectorAll('.is-done').length].join('/');
    }).join());
    ok('surfaces: a big epic shares segments, and is only full when finished', many === '40/39,40/40,1/0', many);
    await page.evaluate(() => Homebase.theme.applyIntensity('vibrant'));   // the hardest to read on
    for (const theme of ['light', 'dark', 'slate', 'forest', 'ember', 'obsidian']) {
      const seen = await page.evaluate(theme => {
        Homebase.theme.apply(theme);
        const pen = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
        const light = (color) => { pen.fillStyle = color; pen.fillRect(0, 0, 1, 1);
          const [r, g, b] = [...pen.getImageData(0, 0, 1, 1).data].map(v => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
          return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
        const is = (sel, what) => { const node = document.querySelector(sel); node.style.transition = 'none'; return light(getComputedStyle(node)[what]); };
        const ratio = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
        const [bg, column, card, modal] = ['body', '.column', '#board .card', '.modal'].map(s => is(s, 'backgroundColor'));
        // Text on a box, at the gradient's brightest and darkest: each of its colours over the fill.
        const on = (text, box) => { const fill = getComputedStyle(document.querySelector(box)); const ink = is(text, 'color');
          return Math.min(...['transparent', ...(fill.backgroundImage.match(/(rgba?|color|oklch)\([^)]*\)/g) || [])].map(c => { light(fill.backgroundColor); return ratio(ink, light(c)); })); };
        return { rising: bg < column && column < card && card < modal, apart: ratio(column, card),
          gradient: ['#board .card', '.home-epics', '.home-tile:last-child', '.modal'].every(s => getComputedStyle(document.querySelector(s)).backgroundImage !== 'none'),
          text: Math.min(on('#board .badge-owner', '#board .badge-owner'), on('.card-description', '#board .card'), on('#board .due.overdue', '#board .card'), on('.epic-count', '.modal'),
            on('.home-section .home-head-link', '.home-section:not(.home-epics)'), on('.home-epics .home-head-link', '.home-epics'), on('.home-epic-line span', '.home-epics')) };
      }, theme);
      ok('surfaces: ' + theme + ' keeps cards apart from columns, and text readable',
        seen.gradient && (theme === 'light' || seen.rising) && seen.apart > 1.2 && seen.text >= 4.5, JSON.stringify(seen));
    }
    ok('surfaces: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();
  },
  async hall(browser) {
    const page = await login(browser, { width: 1440, height: 900 });
    // A new epic with one open card, finished the way a drag does it (move, then refresh).
    const ids = await page.evaluate(async () => {
      const epic = await Homebase.api.request('POST', '/api/epics', { title: 'Rack the new server' });
      const card = await Homebase.api.request('POST', '/api/cards', { title: 'Mount the rails', epic: epic.id });
      await Homebase.refresh();
      return { epic: epic.id, card: card.id };
    });
    ok('hall: no celebration while a card is open', !(await page.$('.hall-celebrate')));
    await page.evaluate(async (ids) => {
      await Homebase.api.moveCard(ids.card, { status: 'done', position: 0 });
      await Homebase.refresh();
    }, ids);
    await page.waitForTimeout(300);
    ok('hall: finishing the last card celebrates', await visible(page, '.hall-celebrate'));
    ok('hall: celebration names the epic and its stats',
      (await page.$eval('.hall-celebrate', e => e.querySelector('.hall-title').textContent + '|' +
        Array.from(e.querySelectorAll('.hall-stat strong')).map(s => s.textContent).join())) === 'Rack the new server|1/1,1 day,100%');
    ok('hall: Victory secured has the focus', await page.evaluate(() => document.activeElement.classList.contains('hall-victory')));
    await page.click('.hall-victory'); await page.waitForTimeout(200);
    ok('hall: Victory secured closes it', !(await page.$('.hall-celebrate')));
    await page.evaluate(() => Homebase.refresh());
    await page.waitForTimeout(200);
    ok('hall: celebrates once', !(await page.$('.hall-celebrate')));
    await page.click('#user-menu-button'); await page.click('#menu-hall'); await page.waitForTimeout(400);
    ok('hall: avatar → Profile', await shown(page, 'hall') && (await hash(page)) === '#hall');
    ok('hall: the Profile shows your name and avatar above the Hall', (await page.$eval('#profile-name', e => e.textContent)).includes('Sam')
      && (await page.$eval('#profile-avatar', e => e.textContent.trim())) !== '');
    await page.click('#profile-edit'); await page.waitForTimeout(200);
    ok('hall: Edit profile opens the profile dialog', !!(await page.$('#modal-root #profile-avatar-text')));
    await page.keyboard.press('Escape'); await page.waitForTimeout(200);
    await page.waitForSelector('.hall-achievement'); await page.waitForTimeout(900);   // the numbers roll up
    const counters = () => page.evaluate(() => [document.getElementById('hall-epics-count').textContent, document.getElementById('hall-cards-count').textContent].map(Number));
    const [epicsDone, cardsDone] = await counters();
    ok('hall: counts the finished epic and your cards', epicsDone >= 1 && cardsDone >= 4, epicsDone + ' / ' + cardsDone);
    ok('hall: no list of epics', !(await page.$('.hall-item')));
    ok('hall: gold, silver and bronze medals, each with the trophy',
      (await page.$$eval('.hall-counter', els => els.map(e => e.className.replace('hall-counter ', '') + ':' + !!e.querySelector('.hall-trophy')).join())) === 'is-gold:true,is-silver:true,is-bronze:true');
    ok('hall: bronze counts ideas turned into cards', /^\d+$/.test(await page.$eval('#hall-ideas-count', e => e.textContent)));
    // Reopening the card takes it off the cards; a finished epic stays counted.
    await page.evaluate(async (ids) => { await Homebase.api.moveCard(ids.card, { status: 'todo', position: 0 }); await Homebase.refresh(); }, ids);
    await page.goto(BASE + '/#home'); await page.goto(BASE + '/#hall'); await page.waitForSelector('.hall-achievement'); await page.waitForTimeout(900);
    const after = await counters();
    ok('hall: a reopened card comes off the counters', after[0] === epicsDone && after[1] === cardsDone - 1, after.join(' / '));
    await page.evaluate(async (ids) => { await Homebase.api.request('DELETE', '/api/cards/' + ids.card); await Homebase.api.request('DELETE', '/api/epics/' + ids.epic); }, ids);
    ok('hall: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();
  },
  async achievements(browser) {
    const page = await login(browser, { width: 1440, height: 900 });
    await page.waitForTimeout(500);
    await page.goto(BASE + '/#hall'); await page.waitForSelector('.hall-achievement');
    const count = await page.$eval('#achievements-count', e => e.textContent);
    ok('achievements: Hall counts what you found', /^\d+ of 14 found$/.test(count), count);
    ok('achievements: the seeded Done cards found First of many',
      await page.$$eval('.hall-achievement:not(.is-hidden) strong', els => els.some(e => e.textContent === 'First of many')));
    ok('achievements: the rest are ???', await page.$$eval('.hall-achievement.is-hidden strong', els => els.length > 0 && els.every(e => e.textContent === '???')));
    // Starting an idea finds one, announced by a toast.
    await page.evaluate(async () => {
      const idea = await Homebase.api.request('POST', '/api/ideas', { title: 'Label the patch panel' });
      await Homebase.api.request('POST', '/api/ideas/' + idea.id + '/start', {});
      await Homebase.refresh();
    });
    await page.waitForTimeout(600);
    ok('achievements: a new one is announced', await page.$$eval('.toast', els => els.some(e => /Achievement unlocked: From note to action/.test(e.textContent))));
    ok('achievements: and listed', await page.$$eval('.hall-achievement:not(.is-hidden) strong', els => els.some(e => e.textContent === 'From note to action')));
    await page.evaluate(() => Homebase.refresh()); await page.waitForTimeout(600);
    ok('achievements: announced once', (await page.$$eval('.toast', els => els.filter(e => /From idea to action/.test(e.textContent)).length)) <= 1);
    ok('achievements: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();
  },
  async keys(browser) {
    for (const [where, size] of [['desktop', { width: 1440, height: 900 }], ['phone', { width: 390, height: 844 }]]) {
      const page = await login(browser, size);
      const name = 'pihole ' + where;
      const row = text => page.locator('.user-item', { hasText: text });
      await page.goto(BASE + '/#settings'); await page.waitForTimeout(200);
      await page.click('#menu-users');
      await row('jamie (').getByRole('button', { name: 'API keys' }).click();
      const dialog = page.getByRole('dialog', { name: 'API keys for jamie' });
      await dialog.getByRole('button', { name: 'Add key' }).click();
      await dialog.getByLabel('Key name').fill(name);
      ok(`keys: ${where}: nothing is ticked for a new key`, await dialog.locator('input:checked').count() === 0);
      await dialog.getByRole('button', { name: 'Create key' }).click();
      ok(`keys: ${where}: a key that can do nothing is refused`, /at least one/.test(await dialog.getByRole('alert').textContent()));
      await dialog.getByLabel('Send automation reports').check();
      ok(`keys: ${where}: the form fits`, await dialog.evaluate(e => e.scrollWidth <= e.clientWidth));
      await dialog.getByRole('button', { name: 'Create key' }).click();
      const token = await dialog.locator('.api-key-value').inputValue();
      ok(`keys: ${where}: the new key is shown once`, token.startsWith('hb_'));
      const status = (method, path, body) => page.evaluate(async ([m, p, b, t]) => (await fetch(p, { method: m, credentials: 'omit',
        headers: { Authorization: 'Bearer ' + t, 'Content-Type': 'application/json' }, body: b && JSON.stringify(b) })).status, [method, path, body, token]);
      ok(`keys: ${where}: it sends reports and can't read the board`,
        await status('POST', '/api/automation/report', { source: 'browser-check', findings: [] }) === 200 && await status('GET', '/api/cards') === 403);
      await dialog.locator('.user-item', { hasText: name }).getByRole('button', { name: 'Change' }).click();
      ok(`keys: ${where}: Change shows what it can do`, await dialog.locator('input:checked').count() === 1 && await dialog.getByLabel('Send automation reports').isChecked());
      await dialog.getByLabel('Read everything').check();
      await dialog.getByRole('button', { name: 'Save' }).click();
      await page.waitForTimeout(300);
      ok(`keys: ${where}: a change takes effect at once`, await status('GET', '/api/cards') === 200
        && /Read, Automation reports/.test(await dialog.locator('.user-item', { hasText: name }).textContent()));
      await dialog.getByRole('button', { name: 'Revoke ' + name }).click();
      await page.getByRole('alertdialog').getByRole('button', { name: 'Revoke' }).click();
      await page.waitForTimeout(300);
      ok(`keys: ${where}: a revoked key stops working`, await status('GET', '/api/cards') === 401 && await dialog.locator('.user-item', { hasText: name }).count() === 0);
      await dialog.getByRole('button', { name: 'Back to users' }).click();
      ok(`keys: ${where}: Back returns to the accounts`, /No API key/.test(await row('jamie (').textContent()));
      ok(`keys: ${where}: no page errors`, page.errors.length === 0, page.errors.join('; '));
      await page.context().close();
    }
  },
  async avatar(browser) {
    const page = await login(browser, { width: 1440, height: 900 });
    const avatar = () => page.$eval('#user-avatar', e => [e.textContent, e.style.backgroundColor].join('|'));
    ok('avatar: first letter of the name by default', (await avatar()) === 'S|', await avatar());
    await page.click('#user-menu-button'); await page.click('#menu-settings'); await page.waitForTimeout(150);
    await page.click('#menu-profile'); await page.waitForTimeout(200);
    ok('avatar: Profile shows the default letter as a hint', (await page.$eval('#profile-avatar-text', e => e.placeholder)) === 'S');
    await page.fill('#profile-avatar-text', 'sj');
    await page.fill('.avatar-row input[type="color"]', '#ef5350');
    ok('avatar: preview follows', (await page.$eval('.avatar-row .avatar', e => [e.textContent, e.style.backgroundColor].join('|')))
      === 'SJ|rgb(239, 83, 80)');
    await page.click('.modal .btn-primary'); await page.waitForTimeout(400);
    ok('avatar: saved to the top bar', (await avatar()) === 'SJ|rgb(239, 83, 80)', await avatar());
    await page.reload(); await page.waitForSelector('#board .card', { state: 'attached' }); await page.waitForTimeout(300);
    ok('avatar: kept after reload', (await avatar()) === 'SJ|rgb(239, 83, 80)', await avatar());
    // Put it back.
    await page.evaluate(() => Homebase.api.updatePreferences({ avatar_text: null, avatar_color: null }));
    ok('avatar: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();
  },
  async systems(browser) {
    const page = await login(browser, { width: 1440, height: 900 });
    const report = findings => page.evaluate(async body => (await fetch('/api/automation/report', { method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': Homebase.csrfToken }, body: JSON.stringify(body) })).status,
      { source: 'pihole 10.0.0.2', system: 'Pi-hole', address: '10.0.0.2', close_fixed: true, findings, facts: [['Blocking', 'On']] });
    const light = async () => {
      await page.goto(BASE + '/#home'); await page.reload(); await page.waitForSelector('.sys-row');
      return page.$eval('.sys-row', e => e.querySelector('.sys-icon').className.replace('sys-icon is-', '') + ' | ' + e.querySelector('.home-note').textContent);
    };
    ok('systems: healthy on Home', (await light()) === 'ok | Healthy · no alerts', await light());
    await page.click('.sys-row'); await page.waitForSelector('.sys-fact');
    ok('systems: clicking on Home opens its own page', await shown(page, 'systems') && (await hash(page)) === '#systems/Pi-hole%2010.0.0.2', await hash(page));
    ok('systems: the page shows the facts', (await page.$$('.sys-fact')).length === 5);
    ok('systems: the page says no alerts', (await page.textContent('#systems-root')).includes('No alerts'));
    await page.reload(); await page.waitForSelector('.sys-fact');
    ok('systems: the page survives a reload', await shown(page, 'systems'));
    const fromHome = await page.textContent('#systems-root');
    await page.click('#tab-systems'); await page.waitForSelector('.sys-window');
    ok('systems: Homebase is the first tile', (await page.textContent('.sys-window')).startsWith('Homebase'));
    await page.click('.sys-window'); await page.waitForSelector('.sys-diskbar');
    ok('systems: the Homebase page splits the disk into photos, Homebase, the rest and free',
      (await page.$$('.sys-diskbar > span')).length === 4 && /Photos .*Homebase .*Everything else .*Free /.test(await page.textContent('.sys-disklegend')));
    await page.click('#tab-systems'); await page.waitForSelector('#systems-intro');
    const pihole = page.locator('.sys-window', { hasText: 'Pi-hole' });
    const tile = await pihole.textContent();
    ok('systems: the tab shows a window with state, address and two facts', /Pi-hole.*Healthy.*10\.0\.0\.2.*Blocking.*On.*Blocklists updated/.test(tile)
      && (await pihole.locator('.sys-line').count()) === 3 && !(await page.$('.sys-fact')), tile);
    await pihole.click(); await page.waitForSelector('.sys-fact');
    ok('systems: the window opens the same page as Home', (await page.textContent('#systems-root')) === fromHome);
    await page.click('.sys-back'); await page.waitForSelector('.sys-window');
    ok('systems: All systems goes back to the windows', (await hash(page)) === '#systems' && await visible(page, '#systems-intro'));
    await page.click('#systems-add');
    await page.waitForSelector('#modal-root .integration');
    ok('systems: + opens Add an integration', (await page.textContent('#modal-root .modal h2')) === 'Add an integration');
    await page.fill('#integration-address', '127.0.0.1'); await page.fill('#integration-secret', 'an app password');
    const terms = await page.textContent('.integration-terms');
    ok('systems: it says what it connects, and what it will and won’t do', /Pi-hole at 127\.0\.0\.1.*Homebase will.*Homebase won’t/.test(terms), terms);
    await page.click('.integration .btn:has-text("Test connection")');
    await page.waitForSelector('.integration-result.is-warn', { timeout: 60000 });
    ok('systems: the test reaches the checks process', (await page.textContent('.integration-result')).includes('not answering DNS'));
    await page.click('.integration .btn-primary'); await page.waitForSelector('.sys-window:has-text("127.0.0.1")');
    ok('systems: the new tool waits for its first report', (await page.textContent('.sys-window:has-text("127.0.0.1")')).includes('Waiting'));
    await page.click('.sys-window:has-text("127.0.0.1")'); await page.waitForSelector('.sys-cog');
    await page.click('.sys-cog'); await page.click('#modal-root .btn:has-text("Pause")'); await page.waitForSelector('#systems-root:has-text("Paused")');
    ok('systems: it can be paused', (await page.textContent('#systems-root')).includes('Paused'));
    await page.click('.sys-cog'); await page.click('#modal-root .btn:has-text("Change")'); await page.waitForSelector('#integration-secret');
    ok('systems: a saved password is never shown', (await page.inputValue('#integration-secret')) === '' && !(await page.$('#integration-address')));
    await page.selectOption('#integration-every', '60'); await page.click('.integration .btn-primary'); await page.waitForTimeout(400);
    await page.click('.sys-cog'); await page.click('#modal-root .btn:has-text("Resume")'); await page.waitForSelector('#systems-root:not(:has-text("Paused"))');
    await page.click('.sys-cog'); ok('systems: the cog says how often it is checked', (await page.textContent('#modal-root')).includes('every 60 minutes')); await page.keyboard.press('Escape');
    ok('systems: how often it is checked can change', true);
    await page.click('.sys-cog'); await page.click('.sys-delete'); await page.click('#confirm-root .btn:has-text("Delete")');
    await page.waitForFunction(() => document.querySelectorAll('.sys-window').length === 2);   // Homebase and Pi-hole
    ok('systems: deleting it goes back to the windows', (await hash(page)) === '#systems');
    await page.click('#systems-add'); await page.waitForSelector('.integration');
    await page.selectOption('#integration-tool', 'server'); await page.fill('#integration-name', 'Lab box'); await page.fill('#integration-address', '127.0.0.3');
    await page.click('.integration .btn:has-text("Test connection")'); await page.waitForSelector('.integration-result.is-good', { timeout: 30000 });
    ok('systems: a plain server can be tested', (await page.textContent('.integration-result')).includes('Server: Up'));
    await page.fill('#integration-port', '8092'); await page.click('.integration .btn:has-text("Test connection")');
    await page.waitForSelector('.integration-result.is-warn', { timeout: 30000 });
    ok('systems: a port with nothing on it is a problem', (await page.textContent('.integration-result')).includes('[127.0.0.3:8092] Nothing answers on port 8092'));
    await page.click('.integration .btn-primary'); await page.waitForSelector('.sys-window:has-text("Lab box")');
    await page.click('.sys-window:has-text("Lab box")'); await page.click('.sys-cog'); await page.click('#modal-root .btn:has-text("Change")'); await page.waitForSelector('#integration-name');
    await page.fill('#integration-name', 'Rack box'); await page.click('.integration .btn-primary'); await page.waitForSelector('.sys-window:has-text("Rack box")');
    ok('systems: a server has its own name, which can change', !(await page.textContent('#systems-root')).includes('Lab box'));
    await page.click('.sys-window:has-text("Rack box")'); await page.click('.sys-cog'); await page.click('.sys-delete'); await page.click('#confirm-root .btn:has-text("Delete")');
    await page.waitForFunction(() => document.querySelectorAll('.sys-window').length === 2);   // Homebase and Pi-hole
    await page.click('#systems-add'); await page.waitForSelector('.integration');
    await page.selectOption('#integration-tool', 'ansible'); await page.fill('#integration-address', '127.0.0.2');
    ok('systems: Ansible asks for no password', !(await page.isVisible('#integration-secret')) && (await page.textContent('.integration-terms')).includes('Homebase is the orchestrator'));
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/systems-ansible-about.png' });
    await page.click('.integration .btn-primary'); await page.waitForSelector('.integration-jobs');
    ok('systems: before the key, it asks only whether to set up jobs', !(await page.isVisible('#setup-project')));
    await page.check('.integration-jobs input');
    ok('systems: then where things are, and your own playbook only if you have one', await visible(page, '#setup-project') && await page.inputValue('#setup-group') === 'all'
      && !(await page.isVisible('#setup-path')) && await page.$eval('#setup-run', s => s.selectedOptions[0].textContent) === 'No, previews only');
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/systems-ansible-questions.png' });
    await page.click('.integration .btn-primary'); await page.waitForSelector('.integration-result strong');
    ok('systems: a missing answer is said, and no key is made', /project folder must be a full path/.test(await page.textContent('.integration-result')) && !(await page.$('.integration-script')));
    // Find them for me: a command to paste, then lists to pick from.
    await page.click('.integration-find .btn'); await page.waitForSelector('.integration-find textarea');
    const lookKey = /"key": "(hb_[^"]+)"/.exec(await page.inputValue('.integration-find textarea'))[1];
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/systems-ansible-find.png' });
    await fetch(BASE + '/api/integrations/found', { method: 'POST', headers: { Authorization: 'Bearer ' + lookKey, 'Content-Type': 'application/json' }, body: JSON.stringify({ projects: [
      { path: '/home/me/first', inventories: [{ path: '', groups: { all: 3, web: 1 } }, { path: 'inventory/test.ini', groups: { all: 1, lab: 1 } }], playbooks: [{ path: 'playbooks/maintain.yml', variable: 'host' }] },
      { path: '/home/me/second', inventories: [], playbooks: [] }] }) });
    await page.waitForSelector('select[aria-label="Which servers?"]');
    const texts = (label) => page.$$eval(`select[aria-label="${label}"] option`, os => os.map(o => o.textContent).join('|'));
    ok('systems: what the server has becomes lists', await texts('Which servers?') === 'all (3 servers)|web (1 server)|Something else…'
      && (await texts('Where is your Ansible project?')).startsWith('/home/me/first|/home/me/second') && !(await page.isVisible('#setup-project')));
    await page.selectOption('select[aria-label="Inventory (optional)"]', 'inventory/test.ini');
    await page.selectOption('#setup-playbook', 'playbooks/maintain.yml');
    ok('systems: another inventory has its own groups, and a playbook fills in its variable', (await texts('Which servers?')).includes('lab (1 server)')
      && await page.inputValue('#setup-variable') === 'host' && !(await page.isVisible('#setup-path')));
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/systems-ansible-lists.png' });
    await page.selectOption('select[aria-label="Where is your Ansible project?"]', '/home/me/second');
    ok('systems: a project with nothing found is typed in as before', await visible(page, '#setup-group') && await page.inputValue('#setup-inventory') === '' && await page.inputValue('#setup-group') === 'all');
    await page.selectOption('select[aria-label="Where is your Ansible project?"]', '?');
    await page.fill('#setup-project', '/home/me/lab'); await page.selectOption('#setup-playbook', 'own');
    await page.fill('#setup-path', 'playbooks/mine.yml');
    await page.click('.integration .btn-primary'); await page.waitForSelector('.integration-script');
    const script = await page.inputValue('.integration-script');
    ok('systems: the script has the answers in it', script.includes('cd /home/me/lab') && script.includes('"playbook": "playbooks/mine.yml"') && !script.includes('"run": {}}'));
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/systems-ansible-setup.png' });
    ok('systems: connecting Ansible gives the script for its server', script.includes('"url": "' + BASE + '"'));
    const runKey = /"key": "(hb_[^"]+)"/.exec(script)[1];
    const sendRun = (hosts) => fetch(BASE + '/api/integrations/runs', { method: 'POST', headers: { Authorization: 'Bearer ' + runKey, 'Content-Type': 'application/json' },
      body: JSON.stringify({ playbook: 'playbooks/daily.yml', check: false, limited: false, seconds: 16, hosts }) });
    // Closing a dialog goes back in the history; a reload before that has happened is aborted.
    await Promise.all([page.waitForEvent('framenavigated'), page.keyboard.press('Escape')]);
    await sendRun({ web: { result: 'ok', changed: 2, task: '' }, db: { result: 'failed', changed: 0, task: 'Install it' } });
    await page.reload(); await page.waitForSelector('.sys-window:has-text("127.0.0.2")');
    ok('systems: its window counts failing playbooks', (await page.textContent('.sys-window:has-text("127.0.0.2")')).includes('1 of 1 failing'));
    await page.click('.sys-window:has-text("127.0.0.2")'); await page.waitForSelector('.sys-run[open]');
    ok('systems: its page says which host failed, and at what', (await page.textContent('.sys-hosts')).startsWith('dbFailed at “Install it”webWorked, 2 changed'), await page.textContent('.sys-hosts'));
    await page.selectOption('.sys-expected select', 'day'); await page.waitForSelector('.toast:has-text("Saved.")');
    await page.reload(); await page.waitForSelector('.sys-expected select');
    ok('systems: a playbook can be expected every day', await page.inputValue('.sys-expected select') === 'day');
    await sendRun({ web: { result: 'ok', changed: 0, task: '', updates: { security: ['openssl', 'libc6'], other: ['tmux'], reboot: true } }, db: { result: 'ok', changed: 0, task: '', updates: { security: [], other: [], reboot: false } } });
    await page.reload(); await page.waitForSelector('.sys-packages', { state: 'attached' });
    const waiting = await page.$$eval('.sys-run', all => all.map(d => d.querySelector('summary').textContent));
    ok('systems: its page lists each server’s updates', waiting[0].startsWith('web2 security · 1 other · needs a restart') && waiting[1].startsWith('dbUp to date'), waiting.join(' | '));
    await page.click('.sys-run summary');
    ok('systems: opening a server names the packages', (await page.textContent('.sys-run[open]')).includes('Securitylibc6, openssl'));
    await fetch(BASE + '/api/integrations/runs', { method: 'POST', headers: { Authorization: 'Bearer ' + runKey, 'Content-Type': 'application/json' },
      body: JSON.stringify({ playbook: 'playbooks/pihole.yml', check: false, limited: false, seconds: 3,
        hosts: { dns1: { result: 'ok', changed: 0, task: '', address: '10.0.0.2', updates: { security: [], other: ['curl'], reboot: false } } } }) });
    await page.click('#tab-systems'); await page.waitForSelector('.sys-servers tbody tr');
    const glance = await page.$$eval('.sys-servers tbody tr', rows => rows.map(r => [...r.cells].slice(0, 5).map(c => c.textContent).join(' ')));
    ok('systems: Servers lists each one, security first, with health from a system at its address',
      glance.join(' | ') === 'web 3 2 Needed – | dns1 1 0 – Healthy | db 0 0 – –', glance.join(' | '));
    await page.click('.sys-servers a:has-text("db")'); await page.waitForSelector('.sys-packages', { state: 'attached' });
    ok('systems: a server in the table opens its Ansible page', (await hash(page)).endsWith('127.0.0.2'), await hash(page));
    const now = Math.floor(Date.now() / 1000);
    const guest = (vmid, name, more) => Object.assign({ vmid, name, node: 'pve', type: 'qemu', status: 'running', snapshots: {}, last_backup: null }, more);
    const sendProxmox = last_backup => fetch(BASE + '/api/integrations/runs', { method: 'POST', headers: { Authorization: 'Bearer ' + runKey, 'Content-Type': 'application/json' },
      body: JSON.stringify({ playbook: 'proxmox/proxmox-report.yml', check: false, limited: false, seconds: 4, hosts: { localhost: { result: 'ok', changed: 0, task: '' } },
        proxmox: { guests: [guest(102, 'web', { snapshots: { 'lab-prepatch-20260101-120000': now - 3 * 86400, keep: now - 9 * 86400 },
          expires: { 'lab-prepatch-20260101-120000': now + 4 * 86400 - 60 }, last_backup }), guest(103, 'twin'), guest(104, 'twin')],
          storage: [{ node: 'pve', storage: 'local-lvm', total: 100 * 1e9, used: 90 * 1e9, shared: false, active: true }],
          backup_jobs: [{ node: 'pve', ended: now - 3600, ok: false, status: 'job errors' }] } }) });
    await sendProxmox(now - 86400);
    // db is guest 102 by its proxmox_vmid, so web (same name as 102) gets a line of its own; twin matches two guests, so neither.
    await fetch(BASE + '/api/integrations/runs', { method: 'POST', headers: { Authorization: 'Bearer ' + runKey, 'Content-Type': 'application/json' },
      body: JSON.stringify({ playbook: 'playbooks/more.yml', check: false, limited: false, seconds: 4, hosts: {
        db: { result: 'ok', changed: 0, task: '', vmid: 102, updates: { security: [], other: [], reboot: false } },
        twin: { result: 'ok', changed: 0, task: '', updates: { security: [], other: ['vim'], reboot: false } },
        PVE: { result: 'ok', changed: 0, task: '', updates: { security: [], other: [], reboot: false } } } }) });
    await page.click('#tab-systems'); await page.waitForSelector('.sys-servers th:has-text("Snapshots")');
    const merged = await page.$$eval('.sys-servers tbody tr', rows => rows.map(r => [...r.cells].map(c => c.textContent)));
    ok('systems: with Proxmox, a row per guest with its updates, and every host that has no guest of its own',
      merged.map(r => r.slice(0, 8).join(' ')).join(' | ') === '– web – – 3 2 Needed – | – dns1 – – 1 0 – – | – twin – – 1 0 – – | '
        + '102 web (db) pve running 0 0 – 2 | 103 twin pve running – – – 0 | 104 twin pve running – – – 0 | – PVE pve Proxmox host 0 0 – –'
      && merged[1][11] === 'Healthy', merged.map(r => r.join(' ')).join(' | '));
    ok('systems: Next expiry follows the snapshot policy the report sent', merged[3][9] === 'In 4 days' && merged[4][9] === '–', merged[3].join(' '));
    const tables = await page.$$eval('#systems-root .sys-proxmox', all => all.map(t => [...t.querySelectorAll('tbody tr')].map(r => (r.className ? '! ' : '') + [...r.cells].map(c => c.textContent).join(' ')).join(', ')));
    ok('systems: storage is under it, without a table of backup jobs', (await page.textContent('#systems-root .sys-check .auto-section-title')) === 'Proxmox'
      && tables.join(' | ') === '! local-lvm on pve 10%', tables.join(' | '));
    const heads = () => page.$$eval('.sys-servers th', all => all.map(h => h.textContent).join());
    const withBackups = await heads();
    await sendProxmox(null);
    await page.reload(); await page.waitForSelector('.sys-servers th:has-text("Snapshots")');
    const without = await heads();
    ok('systems: Last backup only shows once a guest has one', withBackups.includes('Next expiry,Last backup,Health') && without.includes('Next expiry,Health'), without);
    ok('systems: the Ansible window leaves Proxmox to that table', !(await page.textContent('.sys-window:has-text("127.0.0.2")')).includes('guests'));
    await page.click('.sys-window:has-text("127.0.0.2")'); await page.waitForSelector('.sys-back');
    ok('systems: full storage and a failed backup are the Ansible server’s alerts', /almost full/.test(await page.textContent('#systems-root'))
      && /backup job on pve failed/.test(await page.textContent('#systems-root')) && !(await page.$('#systems-root .sys-proxmox')));
    ok('systems: jobs wait for the Ansible server to ask', /hasn’t asked for jobs yet/.test(await page.textContent('#systems-root .sys-jobs')));
    const catalog = { jobs: [{ name: 'snapshot-preview', label: 'Snapshot preview', runs: true, inputs: [{ name: 'vmid', label: 'Guest', values: ['100', '102'] }] }] };
    const checker = (path, body) => fetch(BASE + path, { method: 'POST', headers: { Authorization: 'Bearer ' + runKey, 'Content-Type': 'application/json' },
      body: JSON.stringify(body) }).then(r => r.json());
    await checker('/api/integrations/requests/take', catalog);
    await page.reload(); await page.waitForSelector('.sys-job');
    const offered = await page.$$eval('.sys-job option', all => all.map(o => o.textContent).join());
    ok('systems: a guest is offered by name, if Proxmox reported one', offered === '100,web (102)', offered);
    await page.selectOption('.sys-job select', '102'); await page.click('.sys-job .btn:has-text("Ask for a preview")');
    await page.waitForSelector('.sys-jobs .sys-run');
    await page.selectOption('.sys-job select', '100'); await page.click('.sys-job .btn:has-text("Ask for a preview")');
    await page.waitForFunction(() => document.querySelectorAll('.sys-jobs .sys-run').length === 2);
    await page.click('.sys-jobs .sys-run summary'); await page.click('.sys-jobs .sys-run .btn:has-text("Cancel")');
    await page.waitForFunction(() => /Cancelled ·/.test(document.querySelector('.sys-jobs').textContent));
    ok('systems: says when the server\'s scripts are old', /from an older Homebase/.test(await page.textContent('#systems-root')));
    const taken = (await checker('/api/integrations/requests/take', { ...catalog, version: 1000 })).request;
    await checker('/api/integrations/runs', { playbook: 'proxmox/proxmox-snapshots.yml', check: true, limited: false, seconds: 4, request: taken.id,
      hosts: { localhost: { result: 'ok', changed: 0, task: '' } }, messages: [{ task: 'Show target and proposed action', message: '{\n "action": "PREVIEW ONLY"\n}' }] });
    await checker('/api/integrations/requests/' + taken.id + '/finish', { exit_code: 0 });
    await page.reload(); await page.waitForSelector('.sys-jobs .sys-run');
    ok('systems: and stops once they are new', !/from an older Homebase/.test(await page.textContent('#systems-root')));
    const asked = await page.$$eval('.sys-jobs .sys-run summary', all => all.map(s => s.textContent));
    await page.click('.sys-jobs .sys-run:has-text("Done") summary');
    await page.locator('.sys-jobs').screenshot({ path: (process.env.SHOTS || '/tmp') + '/systems-jobs.png' }).catch(() => {});
    ok('systems: an asked preview shows who asked, how it went and what it said',
      /^Snapshot preview · 100Cancelled · asked by /.test(asked[0]) && /^Snapshot preview · web \(102\)Done · asked by /.test(asked[1])
      && (await page.textContent('.sys-jobs .sys-run[open] .sys-message')).includes('PREVIEW ONLY'), asked.join(' | '));
    await page.click('.sys-jobs .sys-run[open] .btn:has-text("Approve & run")');
    ok('systems: running for real asks first', /Not a preview/.test(await page.textContent('#confirm-root')));
    await page.click('#confirm-root .btn:has-text("Approve & run")');
    await page.waitForFunction(() => /Real run · Waiting/.test(document.querySelector('.sys-jobs').textContent));
    const real = (await checker('/api/integrations/requests/take', catalog)).request;
    ok('systems: the approved run is for real, with the same guest', real.run === true && real.inputs.vmid === '102');
    for (const step of ['Preflight', 'Snapshot']) await checker('/api/integrations/requests/' + real.id + '/progress', { step });
    await page.waitForFunction(() => /Running: Snapshot/.test(document.querySelector('.sys-jobs').textContent), null, { timeout: 15000 });
    ok('systems: a running job shows its step by itself, without a reload', true);
    await checker('/api/integrations/runs', { playbook: 'proxmox/proxmox-snapshots.yml', check: false, limited: false, seconds: 9, request: real.id,
      hosts: { localhost: { result: 'ok', changed: 1, task: '' } }, messages: [] });
    await checker('/api/integrations/requests/' + real.id + '/finish', { exit_code: 0 });
    await page.reload(); await page.waitForSelector('.sys-jobs .sys-run');
    ok('systems: and which steps it did', (await page.$$eval('.sys-jobs .sys-run:first-of-type .sys-steps li', all => all.map(l => l.textContent).join())) === 'PreflightDone,SnapshotDone');
    ok('systems: a real run says so, and its preview can\'t be approved twice',
      /Real run · Done · approved by /.test(await page.textContent('.sys-jobs .sys-run summary'))
      && await page.locator('.sys-jobs .btn:has-text("Approve & run")').count() === 0);
    // The Maintain button in the servers table: asks, shows the preview under the table, and runs it once approved.
    const maintain = { jobs: [...catalog.jobs, { name: 'maintain', label: 'Maintain a server', runs: true, inputs: [
      { name: 'target', label: 'Server', values: ['web', 'db'] }, { name: 'snapshot_type', label: 'Snapshot', values: ['prepatch'] }] }] };
    await checker('/api/integrations/requests/take', maintain);
    await page.click('#tab-systems'); await page.reload(); await page.waitForSelector('.sys-servers th:has-text("Maintenance")');
    const cells = () => page.$$eval('.sys-servers tbody tr', rows => rows.map(r => r.cells[1].textContent + ':' + r.cells[7].textContent).join());
    ok('systems: Maintain is offered where something waits and the server allows it', (await cells()).startsWith('web:Maintain,dns1:–,twin:–,web (db):–'), await cells());
    await page.click('.sys-servers .btn:has-text("Maintain")');
    await page.waitForSelector('.sys-servers .btn:has-text("Waiting")');
    const job = (await checker('/api/integrations/requests/take', maintain)).request;
    ok('systems: it asks for a preview of that server', job.run === false && job.inputs.target === 'web' && job.inputs.snapshot_type === 'prepatch', JSON.stringify(job));
    const result = (check, id, message) => checker('/api/integrations/runs', { playbook: 'playbooks/maintain-server.yml', check, limited: false, seconds: 4, request: id,
      hosts: { localhost: { result: 'ok', changed: 0, task: '' } }, messages: message ? [{ task: 'Show the plan', message }] : [] });
    await result(true, job.id, 'THE PLAN'); await checker('/api/integrations/requests/' + job.id + '/finish', { exit_code: 0 });
    await page.click('.sys-servers .btn:has-text("Review")', { timeout: 15000 });
    ok('systems: Review opens the preview under the table', (await page.textContent('#systems-root .sys-run[open] .sys-message')) === 'THE PLAN');
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/systems-maintain.png', fullPage: true });
    await page.click('#systems-root .sys-run[open] .btn:has-text("Approve & run")'); await page.click('#confirm-root .btn:has-text("Approve & run")');
    await page.waitForSelector('.sys-servers .btn:has-text("Waiting")');
    const live = (await checker('/api/integrations/requests/take', maintain)).request;
    await checker('/api/integrations/requests/' + live.id + '/progress', { step: 'Install updates' });
    await page.waitForSelector('.sys-servers .btn:has-text("Running: Install updates")', { timeout: 15000 });
    ok('systems: the approved run shows its step in the table', live.run === true && live.inputs.target === 'web');
    await result(false, live.id); await checker('/api/integrations/requests/' + live.id + '/finish', { exit_code: 2 });
    await page.waitForSelector('.sys-servers .btn:has-text("Failed")', { timeout: 15000 });
    ok('systems: a failed one says so and can be tried again', (await cells()).startsWith('web:Failed (exit 2)Maintain,'), await cells());
    // Maintain all: dns1 is offered first, but Homebase watches it as a Pi-hole, so it goes last.
    const fleet = { jobs: [{ ...maintain.jobs.at(-1), inputs: [{ name: 'target', label: 'Server', values: ['dns1', 'web'] }] }] };
    await checker('/api/integrations/requests/take', fleet);
    await page.reload(); await page.waitForSelector('.sys-all .btn');
    const all = () => page.textContent('.sys-all');
    ok('systems: Maintain all is offered for the servers with something waiting', (await all()) === 'Maintain all (2)', await all());
    const next = async code => {
      const r = (await checker('/api/integrations/requests/take', fleet)).request;
      if (!r) return 'none';
      await result(!r.run, r.id, 'PLAN ' + r.inputs.target); await checker('/api/integrations/requests/' + r.id + '/finish', { exit_code: code });
      return r.inputs.target + (r.run ? '!' : '');
    };
    await page.click('.sys-all .btn'); await page.waitForSelector('.sys-all:has-text("Previewing 2 servers: 0 ready")');
    const looked = [await next(0), await next(0)];
    await page.waitForSelector('.sys-all .btn:has-text("Approve & run all (2)")', { timeout: 15000 });
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/systems-maintain-all.png', fullPage: true });
    await page.click('.sys-all .btn-primary');
    const question = await page.textContent('#confirm-root');
    await page.click('#confirm-root .btn:has-text("Approve & run")'); await page.waitForSelector('.sys-all:has-text("Maintaining 2 servers")');
    ok('systems: one approval for all, and the Pi-hole goes last', looked.join() === 'web,dns1' && question.includes('in this order: web, dns1.'), looked.join() + question);
    const ran = [await next(2), await next(0)];
    await page.waitForSelector('.sys-all:has-text("Stopped")', { timeout: 15000 });
    ok('systems: it stops at the first failure and offers the rest', ran.join() === 'web!,none'
      && (await all()).startsWith('Stopped: web failed. Not started: dns1.Approve & run the rest (1)'), ran.join() + await all());
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/systems-maintain-stopped.png', fullPage: true });
    await page.click('.sys-all .btn-primary'); await page.click('#confirm-root .btn:has-text("Approve & run")');
    await page.waitForSelector('.sys-all:has-text("Maintaining 1 server,")');
    await next(0); await page.waitForSelector('.sys-all:has-text("1 of 1 server maintained.")', { timeout: 15000 });
    // New key asks first: cancelling keeps the key that's there.
    await page.click('.sys-window:has-text("127.0.0.2")'); await page.click('.sys-cog'); await page.click('#modal-root .btn:has-text("New key")'); await page.waitForSelector('.integration-jobs');
    const warned = await page.textContent('#modal-root');
    await page.click('#modal-root .btn:has-text("Cancel")');
    ok('systems: New key warns and asks first, and cancelling keeps the old key', /stops working when you make a new one/.test(warned) && /takes jobs already/.test(warned)
      && (await fetch(BASE + '/api/integrations/runs', { method: 'POST', headers: { Authorization: 'Bearer ' + runKey, 'Content-Type': 'application/json' }, body: '{}' })).status === 200);
    await page.click('.sys-back'); await page.waitForSelector('.sys-servers');
    // A script that reports by itself: no address, no test, its own choices for how often.
    await page.click('#systems-add'); await page.selectOption('#integration-tool', 'script');
    ok('systems: a script needs a name, not an address', !(await visible(page, '#integration-address')) && !(await page.isVisible('.integration .btn:has-text("Test connection")'))
      && await page.$eval('#integration-every', s => s.selectedOptions[0].textContent) === 'day');
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/systems-script.png' });
    await page.selectOption('#integration-tool', 'web');
    ok('systems: a web address does, and is checked every 5 minutes', await visible(page, '#integration-address') && await page.inputValue('#integration-every') === '5'
      && (await page.getAttribute('#integration-address', 'placeholder')).startsWith('http'));
    await page.selectOption('#integration-tool', 'script'); await page.fill('#integration-name', 'Nightly backup');
    await page.click('.integration .btn-primary'); await page.waitForSelector('.integration-script');
    const scriptKey = (await page.inputValue('.integration-script')).match(/Bearer (hb_[^"]+)/)[1];
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/systems-script-setup.png' });
    await page.click('#modal-root .btn:has-text("Close")');
    await fetch(BASE + '/api/integrations/report', { method: 'POST', headers: { Authorization: 'Bearer ' + scriptKey, 'Content-Type': 'application/json' }, body: '{"exit_code": 0}' });
    await page.reload(); await page.click('.sys-window:has-text("Nightly backup")'); await page.waitForSelector('.sys-back');
    await page.click('.sys-cog'); const scriptPage = await page.textContent('#systems-root') + await page.textContent('#modal-root'); await page.keyboard.press('Escape');
    ok('systems: it shows its last run and when it should report', /Last runWorked/.test(scriptPage) && /reports by itself, at least every day/.test(scriptPage)
      && !scriptPage.includes('Nightly backup nightly-backup'), scriptPage);
    await page.click('.sys-cog'); await page.click('.sys-delete'); await page.click('#confirm-root .btn:has-text("Delete")'); await page.waitForSelector('.sys-servers');
    // Watch a server Ansible knows the address of; dns1 already is, as a Pi-hole.
    await checker('/api/integrations/requests/take', { ...fleet, hosts: { web: '127.0.0.3', dns1: '10.0.0.2', twin: '127.0.0.4' } });
    await page.reload(); await page.waitForSelector('.sys-all .btn:has-text("Watch all (2)")');
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/systems-watch.png', fullPage: true });
    await page.click('.sys-servers .btn[aria-label="Watch web"]'); await page.waitForSelector('.sys-window:has-text("127.0.0.3")');
    ok('systems: Watch adds the server, and only one is left to watch', await page.locator('.sys-servers .btn:has-text("Watch")').count() === 1
      && await page.locator('.sys-all .btn:has-text("Watch all")').count() === 0);
    await checker('/api/integrations/requests/take', { ...fleet, hosts: { web: '127.0.0.5' } });
    await page.reload(); await page.waitForSelector('.sys-window:has-text("127.0.0.5")');
    ok('systems: and follows it to its new address', await page.locator('.sys-window:has-text("127.0.0.3")').count() === 0);
    await page.evaluate(async () => {
      const it = (await Homebase.api.getSystems()).find(s => s.address === '127.0.0.5').integration;
      await Homebase.api.request('DELETE', '/api/integrations/' + it.id);
    });
    await page.reload(); await page.waitForSelector('.sys-window');
    await checker('/api/integrations/requests/take', catalog);
    await page.click('.sys-window:has-text("127.0.0.2")'); await page.waitForSelector('.sys-back');
    const at = (sel) => page.$eval(sel, n => n.getBoundingClientRect().toJSON());
    const [ups, plays, work] = [await at('.sys-pair > :first-child'), await at('.sys-pair > :last-child'), await at('.sys-jobs')];
    ok('systems: Ansible has Updates beside Playbooks, and Jobs across the page under them', ups.top === plays.top && ups.right < plays.left && work.top > ups.bottom
      && work.left === ups.left && Math.abs(work.right - plays.right) < 1);
    ok('systems: its alerts are a line under the name, opened with a click', /^Alerts \(\d+\)$/.test(await page.textContent('.sys-alerts > summary')) && !(await page.isVisible('.sys-alerts .auto-item'))
      && (await page.click('.sys-alerts > summary'), await visible(page, '.sys-alerts .auto-item')));
    await page.click('.sys-alerts > summary');
    ok('systems: older requests fold away', await page.locator('.sys-jobs > .sys-run').count() === 3 && /^Earlier \(\d+\)$/.test(await page.textContent('.sys-earlier > summary')));
    if (process.env.SHOTS) {
      await page.screenshot({ path: process.env.SHOTS + '/systems-ansible-page.png', fullPage: true });
      for (const palette of ['slate', 'frost-dark']) {
        await page.evaluate(p => { document.documentElement.dataset.theme = 'dark'; document.documentElement.dataset.palette = p; }, palette);
        await page.waitForTimeout(300); await page.screenshot({ path: process.env.SHOTS + '/systems-ansible-' + palette + '.png', fullPage: true });
      }
      await page.evaluate(() => { document.documentElement.dataset.theme = 'light'; delete document.documentElement.dataset.palette; });
      await page.click('.sys-cog'); await page.screenshot({ path: process.env.SHOTS + '/systems-cog.png' }); await page.keyboard.press('Escape');
      await page.setViewportSize({ width: 390, height: 844 }); await page.screenshot({ path: process.env.SHOTS + '/systems-ansible-phone.png', fullPage: true });
      await page.setViewportSize({ width: 1440, height: 900 });
    }
    // A user who also has Automation: the jobs, and nothing else on the Systems tab.
    await page.evaluate(() => Homebase.users.open());
    await page.click('#modal-root .btn-primary[type=submit]');
    await page.fill('#create-user-fields input[aria-label="Username"]', 'olivia');
    await page.fill('#create-user-fields input[type=password]', 'a-secure-password');
    await page.check('#create-user-fields .user-automation input');
    await page.click('#modal-root .btn-primary[type=submit]'); await page.waitForSelector('.user-item:has-text("olivia (user, automation)")');
    await page.click('.user-kinds [data-kind="automation"]');
    const people = await page.$$eval('.user-item', all => all.map(r => r.textContent));
    ok('systems: User Mgmt makes and filters Automation, without API keys', people.length === 1 && people[0].includes('Make AdminRemove Automation'), people.join(' | '));
    ok('systems: Automation has no API keys button', await page.locator('.user-item button:has-text("API keys")').count() === 0);
    await page.click('.user-kinds [data-kind="user"]');
    ok('systems: a user can be given Automation, and one with it is still a user', await page.locator('.user-item:has-text("jamie") button:has-text("Give Automation")').count() === 1
      && await page.locator('.user-item:has-text("olivia")').count() === 1);
    await page.keyboard.press('Escape');
    const opCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const op = await opCtx.newPage();
    op.on('pageerror', e => page.errors.push(e.message));
    await op.goto(BASE + '/login');
    await op.fill('#username', 'olivia'); await op.fill('#password', 'a-secure-password');
    await Promise.all([op.waitForURL(u => !String(u).includes('/login')), op.press('#password', 'Enter')]);
    await op.waitForSelector('.home-grid');
    await op.goto(BASE + '/#systems'); await op.waitForSelector('.sys-window');
    ok('systems: Automation sees only the Ansible server, and no + or widget', (await op.$$('.sys-window')).length === 1
      && !(await visible(op, '#systems-add')) && !(await op.$('.home-systems, .sys-servers')));
    await op.click('.sys-window'); await op.waitForSelector('.sys-job');
    ok('systems: its page has the jobs and requests, no settings', (await op.$$('.sys-jobs .sys-run')).length === 10
      && !(await op.$('.sys-cog, #systems-root .sys-check:not(.sys-jobs)')));
    await op.click('.sys-job .btn:has-text("Ask for a preview")');
    await op.waitForFunction(() => document.querySelectorAll('.sys-jobs .sys-run').length === 11);
    ok('systems: Automation asks for a preview', /asked by olivia/.test(await op.textContent('.sys-jobs .sys-run summary')));
    await opCtx.close();
    await page.click('.sys-cog'); await page.click('.sys-delete'); await page.click('#confirm-root .btn:has-text("Delete")');
    await page.waitForFunction(() => document.querySelectorAll('.sys-window').length === 2);   // Homebase and Pi-hole
    // Move the tiles: with the mouse, the keyboard, then back. Home's list follows.
    const order = () => page.$$eval('.sys-window', all => all.map(w => w.querySelector('strong').textContent).join());
    const tileOrder = await order();
    await page.click('#systems-arrange');
    const [from, to] = [await (await page.$('.sys-window:nth-child(2)')).boundingBox(), await (await page.$('.sys-window')).boundingBox()];
    await page.mouse.move(from.x + 60, from.y + 40); await page.mouse.down(); await page.mouse.move(from.x + 30, from.y + 45, { steps: 5 });
    await page.mouse.move(to.x + 40, to.y + 40, { steps: 20 }); await page.waitForTimeout(250); await page.mouse.up(); await page.waitForTimeout(250);
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/systems-arrange.png' });
    const flipped = tileOrder.split(',').reverse().join();
    ok('systems: a tile can be dragged, without opening it', (await order()) === flipped && (await hash(page)) === '#systems', await order());
    await page.click('.home-arrange-bar .btn-primary'); await page.waitForFunction(() => !document.querySelector('.home-arrange-bar'));
    await page.reload(); await page.waitForSelector('.sys-window');
    ok('systems: the order is kept after a reload', (await order()) === flipped, await order());
    await page.click('#systems-arrange'); await page.focus('.sys-window'); await page.keyboard.press('Alt+ArrowRight');
    ok('systems: Alt+arrow moves a tile too', (await order()) === tileOrder, await order());
    await page.keyboard.press('Escape');
    ok('systems: Escape puts it back', (await order()) === flipped && !(await page.$('.is-arranging')), await order());
    await page.click('#systems-arrange'); await page.click('.home-arrange-bar .btn:has-text("Reset")'); await page.waitForFunction(() => !document.querySelector('.home-arrange-bar'));
    ok('systems: Reset goes back to the default order', (await order()) === tileOrder, await order());
    const device = (ip, name, dhcp, reserved) => ({ ip, name, dhcp, reserved, vendor: 'Raspberry Pi Trading Ltd', mac: 'b8:27:eb:00:00:' + ip.split('.')[3].padStart(2, '0') });
    await page.route('**/api/systems', async route => {
      const answer = await route.fetch(); const json = await answer.json();
      json[0].integration = { id: 99, tool: 'pihole', name: '', every: 5, owner: 'admin', paused: false, error: '',
        devices: [device('10.0.0.10', '<b>tv</b>', true, false), device('10.0.0.9', 'nas', true, true), device('10.0.0.1', '', false, false)] };
      await route.fulfill({ response: answer, json });
    });
    await page.reload(); await page.waitForSelector('.sys-window'); await page.click('.sys-window:has-text("Pi-hole")'); await page.waitForSelector('.sys-devices');
    const listed = await page.$$eval('.sys-run', all => all.map(d => d.open + ' ' + d.querySelector('summary').textContent + ': ' + [...d.querySelectorAll('tbody tr')].map(r => r.cells[0].textContent + ' ' + r.cells[1].textContent).join(', ')));
    ok('systems: a Pi-hole lists who has which address', listed.join(' | ') === 'true Address from Pi-hole’s DHCP (2): 10.0.0.9 (reserved) nas, 10.0.0.10 <b>tv</b> | false Other devices Pi-hole has seen (1): 10.0.0.1 –', listed.join(' | '));
    await page.setViewportSize({ width: 375, height: 800 });
    ok('systems: the device list scrolls by itself on a phone', await page.evaluate(() => document.documentElement.scrollWidth <= 375));
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.unroute('**/api/systems');
    await page.goto(BASE + '/#systems/gone'); await page.waitForTimeout(300);
    ok('systems: an unknown system says so', (await page.textContent('#systems-root')).includes('any more'));
    await report([{ fingerprint: 'lists', title: 'Lists are old', severity: 'medium' }]);
    ok('systems: yellow with an alert', (await light()) === 'warning | Needs attention: Lists are old', await light());
    await page.click('.sys-row'); await page.waitForSelector('#systems-root .auto-item');
    await page.click('#systems-root .auto-actions .btn:has-text("Dismiss")'); await page.click('#confirm-root .btn:has-text("Dismiss")');
    await page.waitForFunction(() => document.querySelector('#systems-root').textContent.includes('No alerts'));
    ok('systems: dismissing the alert turns it healthy', await page.$('#systems-root .sys-icon.is-ok') !== null);
    await report([{ fingerprint: 'dns', title: 'DNS is down', severity: 'critical' }]);
    ok('systems: red when critical', (await light()) === 'critical | Critical: DNS is down', await light());
    await report([]);
    ok('systems: green again once fixed', (await light()).startsWith('ok'));
    await page.goto(BASE + '/#systems'); await page.waitForSelector('.sys-window'); await page.click('.sys-window:has-text("Pi-hole")'); await page.click('.sys-cog'); await page.click('.sys-delete');
    ok('systems: deleting a script’s system says it can come back', (await page.textContent('#confirm-root')).includes('comes back'));
    await page.click('#confirm-root .btn:has-text("Delete")'); await page.waitForSelector('#systems-root:has-text("Nothing else connected yet")');
    ok('systems: a script’s system can be deleted', true);
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const other = await ctx.newPage();
    other.on('pageerror', e => page.errors.push(e.message));
    await other.goto(BASE + '/login');
    await other.fill('#username', 'jamie'); await other.fill('#password', 'a-secure-password');
    await Promise.all([other.waitForURL(u => !String(u).includes('/login')), other.press('#password', 'Enter')]);
    await other.waitForSelector('.home-grid'); await other.waitForTimeout(300);
    ok('systems: no tab, menu entry or widget for a regular user',
      !(await other.$('#tab-systems, [data-view="systems"], .home-systems')) && await visible(other, '#tab-tasks'));
    await ctx.close();
    ok('systems: no page errors', page.errors.length === 0, page.errors.join());
    await page.context().close();
  },

  async dashboard(browser) {
    // The admin adds a dashboard account in User Mgmt; the tablet signs in and sees one full screen.
    const page = await login(browser, { width: 1440, height: 900 });
    await page.evaluate(() => Homebase.users.open());
    await page.click('#modal-root .btn-primary[type=submit]');   // opens the new-user fields
    await page.fill('#create-user-fields input[aria-label="Username"]', 'kitchen');
    await page.fill('#create-user-fields input[type=password]', 'kitchen-screen-pass');
    ok('dashboard: User Mgmt offers the dashboard role', await page.$eval('#create-user-fields select', s => [...s.options].some(o => o.value === 'dashboard')));
    await page.selectOption('#create-user-fields select', 'dashboard');
    await page.click('#modal-root .btn-primary[type=submit]'); await page.waitForTimeout(500);
    const row = page.locator('.user-item', { hasText: 'kitchen (dashboard)' });
    ok('dashboard: listed, with no Make Admin or API keys', await row.count() === 1
      && await row.locator('button:has-text("Make Admin"), button:has-text("API keys")').count() === 0);
    const listed = () => page.$$eval('#users-list .user-item .category-name', els => els.map(e => e.textContent));
    await page.click('.user-kinds [data-kind="dashboard"]');
    ok('dashboard: the Dashboards filter shows only screens', (await listed()).join() === 'kitchen (dashboard)');
    await page.click('.user-kinds [data-kind="admin"]');
    ok('dashboard: the Admins filter shows only admins', (await listed()).every(n => n.endsWith('(admin)')));
    await page.click('.user-kinds [data-kind="user"]');
    ok('dashboard: the Users filter leaves out admins and screens', (await listed()).every(n => /\(user(, automation)?\)$/.test(n)) && (await listed()).length > 0);
    await page.click('.user-kinds [data-kind="all"]');
    await row.locator('select[aria-label="Theme for kitchen"]').selectOption('frost-dark'); await page.waitForTimeout(300);
    ok('dashboard: User Mgmt sets the screen\'s theme', (await page.evaluate(() => Homebase.api.request('GET', '/api/users')))
      .find(u => u.username === 'kitchen').theme === 'frost-dark');
    ok('dashboard: not offered as an owner', !(await page.evaluate(() => Homebase.api.request('GET', '/api/users/active'))).some(u => u.username === 'kitchen'));
    await page.context().close();

    for (const [w, h] of [[1280, 800], [390, 844]]) {
      const ctx = await browser.newContext({ viewport: { width: w, height: h } });
      const tab = await ctx.newPage();
      tab.errors = []; tab.on('pageerror', e => tab.errors.push(e.message));
      await tab.goto(BASE + '/login');
      await tab.fill('#username', 'kitchen'); await tab.fill('#password', 'kitchen-screen-pass');
      await Promise.all([tab.waitForURL(u => !String(u).includes('/login')), tab.press('#password', 'Enter')]);
      await tab.waitForSelector('.dash-person, .dash-empty'); await tab.waitForTimeout(300);
      ok(`dashboard ${w}: shows the theme set in User Mgmt`, await tab.evaluate(() => document.documentElement.dataset.palette === 'frost-dark'));
      ok(`dashboard ${w}: clock and date`, /\d/.test(await tab.textContent('#dash-time')) && (await tab.textContent('#dash-date')).length > 5);
      ok(`dashboard ${w}: today for everyone, by person`, (await tab.$$('.dash-person h2')).length > 0, await tab.textContent('#dash-people'));
      ok(`dashboard ${w}: no sidebar or tabs`, !(await tab.$('#tab-home, .sidebar, #capture-button')));
      ok(`dashboard ${w}: fits the width`, await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      ok(`dashboard ${w}: can't open tasks`, (await tab.evaluate(() => fetch('/api/cards').then(r => r.status))) === 403);
      await tab.click('.dash-task'); await tab.waitForSelector('#dash-task[open]');
      ok(`dashboard ${w}: a tapped task opens`, (await tab.textContent('#dash-task-title')).length > 0
        && (await tab.textContent('#dash-task-meta')).length > 0);
      await tab.click('#dash-task button[type=submit]'); await tab.waitForTimeout(150);
      ok(`dashboard ${w}: and closes`, !(await tab.$('#dash-task[open]')));
      await tab.click('#dash-note'); await tab.waitForSelector('#dash-note-dialog[open]');
      await tab.fill('#dash-note-title', 'Kitchen note ' + w);
      if (w === 1280) await tab.selectOption('#dash-note-for', { label: 'Jamie' });
      await tab.click('#dash-note-form button[type=submit]'); await tab.waitForTimeout(400);
      ok(`dashboard ${w}: a note is left`, !(await tab.$('#dash-note-dialog[open]')) && (await tab.textContent('.dash-toast')).includes('Note left'));
      await tab.click('[data-show="notes"]'); await tab.waitForSelector('.dash-note, #dash-notes .dash-empty');
      ok(`dashboard ${w}: shared notes board, pinned paper notes`, (await tab.$$('.dash-note .idea-pin svg')).length > 0
        && !(await tab.textContent('#dash-notes')).includes('undefined')
        && await tab.$eval('.dash-note', n => getComputedStyle(n, '::before').clipPath !== 'none'));
      await tab.click('.dash-note-body'); await tab.waitForSelector('#dash-task[open]');
      ok(`dashboard ${w}: a tapped note opens`, (await tab.textContent('#dash-task-meta')).includes('Shared note'));
      await tab.click('#dash-task button[type=submit]'); await tab.click('[data-show="today"]');   // Close, not ✓ Done
      ok(`dashboard ${w}: dialogs fit the screen`, await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await tab.click('[data-show="calendar"]'); await tab.waitForSelector('.dash-cal-day.is-today');
      ok(`dashboard ${w}: a calendar of the month, today marked`, (await tab.$$('.dash-cal-task')).length > 0
        && await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      if (w === 1280) await tab.screenshot({ path: (process.env.SHOTS || '/tmp') + '/dashboard-calendar.png' }).catch(() => {});
      await tab.click('.dash-cal-task'); await tab.waitForSelector('#dash-task[open]');
      ok(`dashboard ${w}: a calendar task opens`, (await tab.textContent('#dash-task-title')).length > 0);
      await tab.click('#dash-task button[type=submit]');
      await tab.click('#dash-cal-next'); await tab.waitForSelector('#dash-cal-today:not([hidden])');
      ok(`dashboard ${w}: next month, and back`, !(await tab.$('.dash-cal-day.is-today')));
      await tab.click('#dash-cal-today'); await tab.waitForSelector('.dash-cal-day.is-today');
      await tab.click('[data-show="today"]');
      ok(`dashboard ${w}: no page errors`, tab.errors.length === 0, tab.errors.join());
      if (w === 1280) await tab.screenshot({ path: (process.env.SHOTS || '/tmp') + '/dashboard.png' }).catch(() => {});
      await ctx.close();
    }
    // The notes reach people: everyone's on Home's Ideas widget, the one for Jamie on Jamie's canvas.
    const me = await login(browser, { width: 1440, height: 900 });
    await me.waitForSelector('.home-grid'); await me.waitForTimeout(400);
    ok('dashboard: a note for everyone shows on Home', (await me.textContent('.home-section.home-ideas')).includes('Kitchen note 390')
      && (await me.textContent('.home-section.home-ideas')).includes('From the Kitchen'));
    await me.goto(BASE + '/#notes'); await me.waitForTimeout(500);
    ok('dashboard: anyone can start a note for everyone', await me.locator('.idea-tile', { hasText: 'Kitchen note 390' }).locator('button:has-text("Start")').count() > 0);
    // A note brought to the front many times (a big saved z) still stays under an open dialog.
    await me.evaluate(() => document.querySelectorAll('#ideas-open .idea-tile').forEach(t => { t.style.zIndex = '99999'; }));
    await me.locator('#ideas-open .idea-tile', { hasText: 'Kitchen note 390' }).click({ position: { x: 20, y: 40 } });
    await me.waitForSelector('#modal-root .modal'); await me.waitForTimeout(400);
    ok('ideas: notes stay under the edit dialog', await me.$eval('#modal-root .modal', m => {
      const r = m.getBoundingClientRect();
      for (let x = r.left + 4; x < r.right; x += 40) for (let y = r.top + 4; y < r.bottom; y += 40) {
        if (!m.contains(document.elementFromPoint(x, y))) return false;
      }
      return true;
    }));
    await me.keyboard.press('Escape');
    ok('dashboard: a note for Jamie is Jamie\'s', (await me.locator('.idea-tile', { hasText: 'Kitchen note 1280' }).textContent()).includes('Jamie'));
    await me.context().close();
  },

  async screensaver(browser) {
    // An admin makes a screen and a folder ticked for it; the screen, left alone, shows the photo.
    const page = await login(browser, { width: 1440, height: 900 });
    const jpeg = '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q==';
    await page.evaluate(async (data) => {
      const screen = await Homebase.api.request('POST', '/api/users', { username: 'hallway', password: 'hallway-screen-pass', role: 'dashboard' });
      const folder = await Homebase.api.request('POST', '/api/collections', { name: 'On the hallway', visibility: 'public', screens: [screen.id] });
      const form = new FormData();
      form.append('photo', new Blob([Uint8Array.from(atob(data), c => c.charCodeAt(0))], { type: 'image/jpeg' }), 'tree.jpg');
      await Homebase.api.upload('/api/collections/' + folder.id + '/photos', form);
    }, jpeg);
    await page.context().close();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const tab = await ctx.newPage();
    tab.errors = []; tab.on('pageerror', e => tab.errors.push(e.message));
    await tab.clock.install();
    await tab.goto(BASE + '/login');
    await tab.fill('#username', 'hallway'); await tab.fill('#password', 'hallway-screen-pass');
    await Promise.all([tab.waitForURL(u => !String(u).includes('/login')), tab.press('#password', 'Enter')]);
    await tab.waitForSelector('.dash-person, .dash-empty');
    ok('screensaver: not while someone is using the screen', await tab.$eval('#dash-saver', s => s.hidden));
    await tab.clock.runFor('05:01');
    await tab.waitForSelector('.dash-saver-photo.is-shown');
    ok('screensaver: after five idle minutes, its folder\'s photo', !(await tab.$eval('#dash-saver', s => s.hidden))
      && /\/api\/dashboard\/photos\/\d+$/.test(await tab.$eval('.dash-saver-photo.is-shown', i => i.src)));
    ok('screensaver: with the time along the bottom', (await tab.textContent('#dash-saver-time')) === (await tab.textContent('#dash-time')));
    await tab.mouse.click(640, 400);
    ok('screensaver: a tap wakes it, and presses nothing underneath', await tab.$eval('#dash-saver', s => s.hidden)
      && !(await tab.$('dialog[open]')));
    const admin = await login(browser, { width: 1440, height: 900 });
    await admin.evaluate(async () => {
      const all = await Homebase.api.request('GET', '/api/collections');
      const screen = all.dashboards.find(d => d.name === 'hallway');
      const folder = all.folders.find(f => f.name === 'On the hallway');
      const photo = (await Homebase.api.request('GET', '/api/collections/' + folder.id)).photos[0];
      await Homebase.api.request('PUT', '/api/collections/background', { photo_id: photo.id, user_id: screen.id });
    });
    await admin.context().close();
    await tab.clock.runFor('01:01');   // the screen's next refresh
    await tab.waitForFunction(() => document.body.classList.contains('has-photo'));
    ok('screensaver: an admin can give the screen a background photo', await tab.evaluate(() =>
      getComputedStyle(document.body).backgroundImage.includes('/api/dashboard/background?id=')));
    ok('screensaver: no page errors', tab.errors.length === 0, tab.errors.join('; '));
    await ctx.close();
  },

  async collections(browser) {
    const page = await login(browser, { width: 1440, height: 900 });
    const photo = { name: 'IMG_1.jpg', mimeType: 'image/jpeg', buffer: Buffer.from(
      '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q==', 'base64') };
    await page.click('#tab-collections'); await page.waitForTimeout(300);
    await page.click('#collections-new'); await page.fill('#folder-name', 'Check folder');
    await page.click('.modal button[type=submit]');
    await page.waitForSelector('#col-actions');
    ok('collections: a new folder opens', (await hash(page)).startsWith('#collections/'));
    await page.setInputFiles('#col-actions input[type=file]', [photo]);
    await page.waitForSelector('.col-photo', { timeout: 10000 });
    ok('collections: an added photo shows in the grid', (await page.$$('.col-photo')).length === 1);
    await page.setInputFiles('#col-actions input[type=file]', [{ ...photo, name: 'IMG_2.jpg' }]);
    await page.waitForFunction(() => document.querySelectorAll('.col-photo').length === 2, null, { timeout: 10000 });
    await page.click('#col-actions .btn:has-text("Download all")'); await page.waitForSelector('.col-choices');
    ok('collections: Download all offers the phone and a zip of the folder', (await page.textContent('.col-choices')).includes('Save to phone')
      && /\/zip$/.test(await page.getAttribute('.col-choices a', 'href')));
    await page.keyboard.press('Escape');
    await page.click('#col-actions .btn:has-text("Select")');
    ok('collections: nothing selected, nothing to download', await page.$eval('#col-actions .btn:has-text("Download (0)")', b => b.disabled));
    await page.click('.col-photo >> nth=1'); await page.click('#col-actions .btn:has-text("Download (1)")'); await page.waitForSelector('.col-choices');
    ok('collections: a selected photo downloads on its own', /\/zip\?ids=\d+$/.test(await page.getAttribute('.col-choices a', 'href')));
    await page.keyboard.press('Escape');
    await page.click('#col-actions .btn:has-text("Done selecting")');
    await page.click('.col-photo'); await page.waitForSelector('.col-big');
    await page.waitForFunction(() => { const i = document.querySelector('.col-big'); return i && i.complete; });
    ok('collections: tapping a photo opens it', await page.$eval('.col-big', i => i.naturalWidth > 0));
    ok('collections: the photo fits inside the viewer', await page.$eval('.col-big', i => {
      const box = i.getBoundingClientRect(), stage = i.parentElement.getBoundingClientRect();
      return box.height <= stage.height + 1 && box.width <= stage.width + 1;
    }));
    const swipe = (from, to) => page.evaluate(([a, b]) => {
      const box = document.querySelector('.col-viewer');
      const touch = x => new Touch({ identifier: 1, target: box, clientX: x, clientY: 300 });
      box.dispatchEvent(new TouchEvent('touchstart', { touches: [touch(a)], changedTouches: [touch(a)], bubbles: true }));
      box.dispatchEvent(new TouchEvent('touchend', { touches: [], changedTouches: [touch(b)], bubbles: true }));
      return document.querySelector('.col-big').alt;
    }, [from, to]);
    ok('collections: swiping left shows the next photo', (await swipe(400, 200)) === 'IMG_2.jpg');
    ok('collections: swiping right goes back', (await swipe(200, 400)) === 'IMG_1.jpg');
    await page.click('.col-stage');
    ok('collections: tapping the photo hides the bars', await page.$eval('.col-viewer', v => v.classList.contains('is-bare')));
    await page.evaluate(() => {
      const box = document.querySelector('.col-viewer');
      const touch = y => new Touch({ identifier: 1, target: box, clientX: 200, clientY: y });
      box.dispatchEvent(new TouchEvent('touchstart', { touches: [touch(200)], changedTouches: [touch(200)], bubbles: true }));
      box.dispatchEvent(new TouchEvent('touchend', { touches: [], changedTouches: [touch(400)], bubbles: true }));
    });
    ok('collections: swiping down closes it', !(await page.$('.col-viewer')));
    await page.evaluate(() => {   // a phone's share sheet, standing in
      navigator.canShare = () => true;
      navigator.share = async data => { window.shared = data.files.map(f => f.name + ' ' + f.type); };
    });
    await page.click('.col-photo'); await page.waitForSelector('.col-bottom button.col-icon:not(.is-loading)');
    await page.click('.col-bottom button.col-icon');
    ok('collections: the share icon hands that one photo to the share sheet',
      JSON.stringify(await page.evaluate(() => window.shared)) === '["IMG_1.jpg image/jpeg"]', await page.evaluate(() => JSON.stringify(window.shared)));
    await page.keyboard.press('Escape');
    await page.click('.col-photo'); await page.waitForSelector('.col-big');
    await page.click('.col-bottom [aria-label="Use as background"]'); await page.waitForSelector('.col-bg-choices');
    await page.click('.col-bg-choices button:has-text("My Homebase")');
    await page.waitForSelector('.col-bg-choices button[aria-pressed="true"]');
    ok('collections: a photo becomes your background', await page.evaluate(() => document.body.classList.contains('has-photo')
      && getComputedStyle(document.body).backgroundImage.includes('/api/photos/')));
    await page.keyboard.press('Escape'); await page.keyboard.press('Escape');
    await page.waitForFunction(() => !document.querySelector('.col-viewer')); await page.waitForTimeout(300);
    await page.reload(); await page.waitForSelector('.col-photo');
    ok('collections: it stays after a reload', await page.evaluate(() => document.body.classList.contains('has-photo')));
    await page.click('#user-menu-button'); await page.click('#menu-themes');
    await page.click('#modal-root button:has-text("Remove the background photo")'); await page.waitForTimeout(300);
    ok('collections: Themes takes it off', await page.evaluate(() => !document.body.classList.contains('has-photo')));
    await page.keyboard.press('Escape');
    await page.click('.sys-back'); await page.waitForSelector('.col-folder');
    ok('collections: the folder lists with its photos', (await page.textContent('.col-folder')).includes('2 photos'));
    // Profile: a cropped photo for your avatar, and a wallpaper picked from Collections.
    await page.click('#user-menu-button'); await page.click('#menu-hall'); await page.click('#profile-edit');
    await page.setInputFiles('#modal-root input[type=file]', [photo]);
    await page.waitForSelector('.crop-stage img');
    await page.waitForFunction(() => !document.querySelector('.crop-dialog .btn-primary').disabled);
    await page.fill('.crop-zoom', '2');
    const stage = await page.locator('.crop-stage').boundingBox();
    await page.mouse.move(stage.x + 100, stage.y + 100); await page.mouse.down();
    await page.mouse.move(stage.x + 150, stage.y + 120); await page.mouse.up();
    await page.click('.crop-dialog button:has-text("Use photo")');
    await page.waitForFunction(() => document.getElementById('profile-avatar').classList.contains('has-photo'));
    ok('profile: the cropped photo becomes your avatar', await page.evaluate(() =>
      getComputedStyle(document.getElementById('user-avatar')).backgroundImage.includes('/api/avatars/')));
    await page.click('#modal-root button:has-text("Choose photo")');
    await page.click('.bg-pick-grid .col-photo');
    await page.waitForFunction(() => document.body.classList.contains('has-photo'));
    ok('profile: a wallpaper can be chosen there', await page.isVisible('#modal-root button:has-text("Remove")'));
    await page.click('#modal-root .wall-preview + button + button');
    await page.waitForFunction(() => !document.body.classList.contains('has-photo'));
    await page.click('#modal-root button:has-text("Remove photo")');
    await page.waitForFunction(() => !document.getElementById('user-avatar').classList.contains('has-photo'));
    ok('profile: both come off again', true);
    ok('collections: no page errors', page.errors.length === 0, page.errors.join('; '));
    await page.context().close();
  },
  // The AI's answers are made up here (test_assistant.py has the real server side).
  async assistant(browser) {
    const shots = process.env.SHOTS;
    for (const [where, viewport] of [['wide', { width: 1440, height: 900 }], ['tablet', { width: 900, height: 1000 }], ['phone', { width: 390, height: 844 }]]) {
      const page = await login(browser, viewport);
      const check = (what, cond, detail) => ok(`assistant (${where}): ${what}`, cond, detail);
      const sent = [];
      let fail = false;
      if (where === 'wide') {
        check('no button before an AI is set up', !(await visible(page, '#assistant-button')));
        check('no briefing either', !(await page.$('[data-widget="briefing"]')));
        await page.evaluate(() => { location.hash = 'settings'; });
        await page.click('#menu-ai');
        await page.fill('#ai-address', 'http://127.0.0.1:1/v1');
        await page.fill('#ai-model', 'test-model');
        await page.click('.modal button:has-text("Save")');
        await page.waitForSelector('.modal .category-item');
        check('an AI that is off is saved, and said to be off', /can’t be used yet/.test(await page.textContent('.modal')));
        if (shots) await page.screenshot({ path: shots + '/ai-settings.png' });
        await page.click('.modal button:has-text("Close")');
      }
      const card = (await page.evaluate(() => Homebase.state.cards.find(c => c.title === 'Replace server boot drives'))).id;
      let written = 0;
      await page.route('**/api/assistant/briefing', async route => {
        const real = await (await route.fetch({ method: 'GET' })).json();
        if (route.request().method() === 'POST') written += 1;
        await route.fulfill({ json: { ...real, note: written ? { text: 'Mostly quiet <b>today.', made_at: new Date().toISOString(),
          links: [{ kind: 'card', id: card, title: 'Replace server boot drives' }] } : null } });
      });
      await page.evaluate(() => { location.hash = 'home'; });
      await page.reload();
      await page.waitForSelector('.brief-text');
      check('the briefing comes first, as plain text', await page.$eval('.home-col', c => c.firstElementChild.dataset.widget === 'briefing')
        && (await page.textContent('.brief-text')).includes('<b>'));
      check('the AI is asked once', written === 1, String(written));
      if (shots) await page.screenshot({ path: `${shots}/briefing-${where}.png` });
      await page.click('.home-briefing .ask-link');
      await page.waitForSelector('.modal form');
      check('a peek opens the task', (await page.inputValue('#field-title')) === 'Replace server boot drives');
      await page.click('.modal button:has-text("Cancel")');
      await page.waitForSelector('.modal', { state: 'hidden' });
      await page.click('.home-briefing button:has-text("Ask again")');
      await page.waitForSelector('.brief-text');
      check('Ask again does', written === 2, String(written));
      await page.evaluate(() => Homebase.api.updatePreferences({ home_hidden: ['briefing'] }));
      await page.reload();
      await page.waitForSelector('[data-widget="myday"]');
      await page.waitForTimeout(500);
      check('removed from Home, it stays away and the AI isn’t asked', !(await page.$('[data-widget="briefing"]')) && written === 2);
      await page.evaluate(() => Homebase.api.updatePreferences({ home_hidden: null }));
      await page.reload();
      await page.waitForSelector('[data-widget="briefing"]');
      await page.route('**/api/assistant/ask', async route => {
        sent.push(route.request().postDataJSON());
        if (fail) { await route.fulfill({ status: 502, json: { error: 'The AI isn’t answering. Is it running?' } }); return; }
        await route.fulfill({ json: { answer: 'One task is due soon:\n- Replace server boot drives <b>',
          looked_up: [{ label: 'Your day', at: null }], links: [{ kind: 'card', id: card, title: 'Replace server boot drives' }] } });
      });
      await page.evaluate(() => { location.hash = 'home'; });
      await page.click('#assistant-button');
      await page.waitForTimeout(250);
      const box = await page.$eval('#assistant', e => { const r = e.getBoundingClientRect(); return { left: r.left, right: r.right, width: r.width }; });
      check('fits the screen', box.right <= viewport.width && (where !== 'phone' || box.width === viewport.width), JSON.stringify(box));
      const views = await page.$eval('.main-col', e => e.getBoundingClientRect().right);
      if (where === 'wide') check('the page moves over instead of hiding under it', views <= box.left + 1, views + ' > ' + box.left);
      await page.click('.ask-examples button >> nth=0');
      await page.waitForSelector('#assistant .ask-link');
      check('the answer is shown as plain text', (await page.textContent('.ask-assistant p')).includes('<b>') && !(await page.$('.ask-assistant b')));
      if (shots) await page.screenshot({ path: `${shots}/assistant-${where}.png` });
      await page.fill('.ask-input', 'And tomorrow?');
      await page.press('.ask-input', 'Enter');
      await page.waitForFunction(() => document.querySelectorAll('.ask-assistant').length === 2);
      check('a follow-up sends the conversation along', sent[1].history.length === 2, JSON.stringify(sent[1]));
      fail = true;
      await page.fill('.ask-input', 'Once more');
      await page.press('.ask-input', 'Enter');
      await page.waitForSelector('.ask-failed');
      check('a failed question can be tried again', (await page.inputValue('.ask-input')) === 'Once more');
      fail = false;
      await page.click('#assistant .ask-link >> nth=0');
      await page.waitForSelector('.modal form');
      check('a link opens the task', (await page.inputValue('#field-title')) === 'Replace server boot drives');
      await page.fill('#field-title', 'Edited');
      await page.click('.modal button:has-text("Ask AI")');
      check('Ask AI never drops unsaved edits', (await page.inputValue('#field-title')) === 'Edited');
      await page.fill('#field-title', 'Replace server boot drives');
      await page.click('.modal button:has-text("Ask AI")');
      await page.waitForTimeout(400);
      check('Ask AI on a task names it', (await visible(page, '.ask-chip')) && (await page.textContent('.ask-chip span')) === 'Replace server boot drives');
      if (shots) await page.screenshot({ path: `${shots}/assistant-${where}-task.png` });
      await page.fill('.ask-input', 'Sum this up');
      await page.press('.ask-input', 'Enter');
      await page.waitForFunction(() => document.querySelectorAll('.ask-about').length === 1);
      check('and sends it along', sent[3].about && sent[3].about.kind === 'card' && !sent[3].history.some(m => m.content === 'Once more'), JSON.stringify(sent[3]));
      await page.waitForFunction(() => !document.querySelector('.ask-waiting'));
      await page.click('.ask-head button:has-text("New chat")');
      check('New chat clears it', !(await page.$('.ask-message')) && !(await visible(page, '.ask-chip')));
      if (where === 'phone') {
        await page.goBack();
        await page.waitForTimeout(200);
        check('Back closes it and stays in the app', !(await visible(page, '#assistant')) && await visible(page, '.mobile-bar'));
      } else {
        await page.press('.ask-input', 'Escape');
        check('Escape closes it', !(await visible(page, '#assistant')));
      }
      check('no page errors', page.errors.length === 0, page.errors.join('; '));
      await page.context().close();
    }
  },

  // The forecast and the flag are made up here (test_outdoor.py has the real server side).
  async weather(browser) {
    for (const [where, viewport] of [['wide', { width: 1440, height: 900 }], ['phone', { width: 390, height: 844 }]]) {
      const page = await login(browser, viewport);
      const check = (what, cond, detail) => ok(`weather (${where}): ${what}`, cond, detail);
      const day = n => page.evaluate(n => Homebase.dates.addDays(Homebase.todayKey(), n), n);
      const days = [];
      for (let n = 0; n < 5; n += 1) days.push({ date: await day(n), code: n === 2 ? 61 : 1, high: 101, low: 88, rain: n === 2 ? 80 : 5 });
      await page.route('**/api/weather', route => route.fulfill({ json: { place: { name: 'Springfield', units: 'fahrenheit' },
        reading: { fetched_at: Date.now() / 1000, temperature: 95, code: 1, days } } }));
      await page.route('**/api/cards', async route => {
        if (route.request().method() !== 'GET') { await route.continue(); return; }
        const cards = await (await route.fetch()).json();
        const card = cards.find(c => c.title === 'Replace server boot drives');
        Object.assign(card, { due_date: days[2].date, rain: { chance: 80, code: 61 } });
        await route.fulfill({ json: cards });
      });
      await page.reload();
      await page.waitForSelector('.weather-day');
      const count = () => page.$$eval('.weather-day', d => d.length);
      check('three days by default', (await count()) === 3);
      await page.$eval('.weather-count', e => { e.dataset.same = '1'; e.addEventListener('focus', () => { e.dataset.focused = '1'; }); });
      for (const n of [1, 5]) {
        await page.selectOption('.weather-count', String(n));
        await page.waitForFunction(n => document.querySelectorAll('.weather-day').length === n, n);
      }
      // A phone opens the picker again when a script gives it the focus.
      check('picking leaves the picker alone', await page.$eval('.weather-count', e => e.dataset.same === '1' && !e.dataset.focused));
      await page.reload();
      await page.waitForSelector('.weather-day');
      check('five days stay after a reload', (await count()) === 5);
      check('and fit the tile', await page.$$eval('.weather-day', d => d.every(e => e.scrollWidth <= e.clientWidth)
        && d[4].getBoundingClientRect().right <= d[4].closest('.home-section').getBoundingClientRect().right));
      check('Home flags the task', await page.waitForSelector('#view-home .rain-flag', { timeout: 5000 }).then(() => true, () => false));
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/weather-${where}.png`, fullPage: true });
      for (const mode of ['tasks', 'kanban', 'table']) {
        await page.evaluate(mode => { location.hash = mode; }, mode);
        await page.waitForTimeout(300);
        const flags = await page.$$eval(`#view-${mode} .rain-flag`, f => f.map(e => e.textContent));
        check(`${mode}: only that task, in words`, flags.length === 1 && flags[0].endsWith('Rain 80%'), JSON.stringify(flags));
        if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/rain-${mode}-${where}.png` });
      }
      check('the page isn’t wider than the screen', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await page.evaluate(() => Homebase.api.updatePreferences({ weather_days: null }));
      check('no page errors', page.errors.length === 0, page.errors.join('; '));
      await page.context().close();
    }
  },

  async tour(browser) {
    const box = '.tour-box';
    const expect = {
      desktop: ['Home', 'Notes', 'Tasks', 'Collections', 'Calendar', 'Systems', 'Search', 'Filters', 'Categories',
        'Add something', 'Notifications', 'You', 'Your day'],
      phone: ['Home', 'Notes', 'Tasks', 'More', 'Add something', 'Notifications', 'You', 'Your day'],
    };
    for (const [where, viewport] of [['desktop', { width: 1440, height: 900 }], ['phone', { width: 390, height: 844 }]]) {
      const page = await login(browser, viewport, { tour: true });
      await page.evaluate(() => Homebase.api.updatePreferences({ tour_done: false, account_tour_done: false }));
      await page.reload(); await page.waitForSelector(box);
      const titles = [await page.textContent(box + ' h2')];
      ok(`tour (${where}): starts on first sign-in, at the Home tab`, titles[0] === 'Home' && await page.$eval('.tour-ring', e => !e.hidden));
      while (!(await page.isVisible(box + ' button:has-text("Done")'))) {
        await page.click(box + ' .btn-primary');
        titles.push(await page.textContent(box + ' h2'));
        if (titles.length > 30) break;
      }
      ok(`tour (${where}): left column, then the top row, only what's on screen`, titles.join('|') === expect[where].join('|'), titles.join('|'));
      await page.click(box + ' button:has-text("Done")');
      ok(`tour (${where}): Done closes it and remembers`, !(await page.$(box))
        && (await page.evaluate(() => Homebase.api.request('GET', '/api/preferences'))).tour_done === true);
      await page.reload(); await page.waitForSelector('#board .card', { state: 'attached' }); await page.waitForTimeout(300);
      ok(`tour (${where}): not shown again`, !(await page.$(box)));

      await page.click('#user-menu-button'); await page.waitForSelector(box);
      ok(`tour (${where}): an admin's first avatar click explains Settings`, (await page.textContent(box + ' h2')) === 'Settings'
        && await page.isVisible('#menu-settings'));
      await page.click(box + ' .btn-primary');
      ok(`tour (${where}): then User Mgmt, in Settings`, (await page.textContent(box + ' h2')) === 'User Mgmt' && await shown(page, 'settings'));
      await page.click(box + ' .btn-primary');
      await page.click(box + ' button:has-text("Done")');
      await page.click('#user-menu-button'); await page.waitForTimeout(300);
      ok(`tour (${where}): the avatar tour is shown once`, !(await page.$(box))
        && (await page.evaluate(() => Homebase.api.request('GET', '/api/preferences'))).account_tour_done === true);
      await page.keyboard.press('Escape');

      await page.evaluate(() => { location.hash = '#settings'; });
      await page.click('#menu-tour'); await page.waitForSelector(box);
      ok(`tour (${where}): Settings shows it again`, (await page.textContent(box + ' h2')) === 'Home');
      await page.click(box + ' button:has-text("Skip")');
      ok(`tour (${where}): Skip closes it`, !(await page.$(box)));
      ok(`tour (${where}): no page errors`, page.errors.length === 0, page.errors.join('; '));
      await page.context().close();
    }
  },
};

(async () => {
  // CHROMIUM: a Chromium to use; otherwise the one Playwright installed for this playwright-core.
  const browser = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {});
  // The first-run tour would cover what the other checks click: it's off unless a context asks ({ tour: true }).
  const newContext = browser.newContext.bind(browser);
  browser.newContext = async function (opts) {
    const { tour, ...rest } = opts || {};
    const ctx = await newContext(rest);
    if (!tour) await ctx.route('**/api/auth/me', async route => {
      const response = await route.fetch();
      const json = await response.json();
      if (json.preferences) json.preferences.tour_done = json.preferences.account_tour_done = true;
      await route.fulfill({ response, json });
    });
    return ctx;
  };
  const only = process.argv.slice(2);
  for (const [name, fn] of Object.entries(checks)) {
    if (only.length && !only.includes(name)) continue;
    try { await fn(browser); } catch (e) { ok(name + ': crashed', false, e.message.split('\n').slice(0, 3).join(' | ')); }
  }
  await browser.close();
  for (const r of results) console.log(r.join('  '));
  const failed = results.filter(r => r[0] === 'FAIL').length;
  console.log(`${results.length - failed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})();
