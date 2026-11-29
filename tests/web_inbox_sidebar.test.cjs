const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '../channel/web/static/js/core/menu.js'), 'utf8');

function drawSidebar(saved) {
    const nav = {};
    const context = {
        currentView: 'chat',
        VIEW_META: { chat: {} },
        SIDEBAR_GROUPS_KEY: 'groups',
        localStorage: { getItem: key => key === 'cow_menu_cache' ? JSON.stringify(saved) : null },
        document: {
            getElementById: id => id === 'sidebar-nav' ? nav : null,
            querySelector: () => null,
            querySelectorAll: () => [],
            documentElement: { classList: { remove() {} } },
        },
        syncSidebarTips() {},
        t: key => key,
        escapeHtml: value => value,
    };
    vm.runInNewContext(script, context);
    return { context, html: nav.innerHTML };
}

test('the rebuilt default sidebar contains the inbox next to chat', () => {
    assert.match(drawSidebar(null).html, /data-view="chat"[\s\S]*data-view="inbox"/);
});

test('an older saved layout gains the inbox without replacing its entries', () => {
    const saved = { groups: [
        { id: 'chat', title: 'My conversations', items: [{ id: 'chat', view: 'chat', type: 'builtin' }] },
        { id: 'manage', title: 'My tools', items: [{ id: 'tools', type: 'url', title: 'Tools' }] },
    ] };
    const { context, html } = drawSidebar(saved);
    assert.match(html, /My conversations[\s\S]*data-view="inbox"[\s\S]*My tools[\s\S]*data-menu-id="tools"/);
    assert.equal(context.menuMerge(saved).groups[0].items.filter(item => item.view === 'inbox').length, 1);
    assert.equal(saved.groups[0].items.length, 1);
});
