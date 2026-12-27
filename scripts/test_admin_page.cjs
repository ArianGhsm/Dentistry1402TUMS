'use strict';
// The owner page must not save appearance settings it never read, and must not show owner tools to others.
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const root = path.join(__dirname, '../public_html');
const html = fs.readFileSync(path.join(root, 'admin/index.html'), 'utf8');
const source = fs.readFileSync(path.join(root, 'assets/site/scripts/admin.js'), 'utf8');

function makeNode(id, hidden, disabled) {
    return {
        id, hidden, disabled, checked: false, textContent: '', href: '', dataset: {}, children: [], handlers: {},
        get firstChild() { return this.children[0]; },
        appendChild(child) { this.children.push(child); return child; },
        removeChild(child) { this.children.splice(this.children.indexOf(child), 1); },
        addEventListener(type, fn) { this.handlers[type] = fn; }
    };
}

async function openPage(respond) {
    const nodes = {};
    for (const [tag, id] of html.matchAll(/<[a-z][^>]*\bid="([^"]+)"[^>]*>/g)) {
        nodes[id] = makeNode(id, /\shidden(\s|>)/.test(tag), /\sdisabled(\s|>)/.test(tag));
    }
    const sent = [];
    const page = {
        console, Promise, Date, Intl,
        FormData: class { constructor() { this.map = {}; } set(key, value) { this.map[key] = value; } },
        location: { hash: '' },
        document: {
            readyState: 'complete',
            getElementById: (id) => nodes[id] || null,
            createElement: () => makeNode('', false, false),
            addEventListener() {}
        },
        fetch(url, options) {
            sent.push({ url, body: options.body && options.body.map });
            return respond(url);
        }
    };
    page.window = page;
    vm.runInNewContext(source, page);
    const settle = () => new Promise((resolve) => setTimeout(resolve, 20));
    await settle();
    return {
        nodes, sent, settle,
        async submit() { nodes['admin-appearance-form'].handlers.submit({ preventDefault() {} }); await settle(); }
    };
}

const json = (status, body) => Promise.resolve({ status, json: () => Promise.resolve(body) });
const site = { bottomNavSwipeEnabled: true, bottomNavLabelsEnabled: false, bottomNavGlassEnabled: true, visualEffectsLiteEnabled: true };

(async () => {
    for (const id of source.matchAll(/(?:\$|show|renderRows)\("(admin-[a-z-]+|appearance)"/g)) {
        assert(html.includes(`id="${id[1]}"`), `page has no #${id[1]}`);
    }

    const failed = await openPage(() => Promise.reject(new Error('offline')));
    assert.strictEqual(failed.nodes['admin-content'].hidden, true);
    assert.strictEqual(failed.nodes['admin-feedback'].hidden, false);
    await failed.submit();
    assert.strictEqual(failed.sent.length, 1, 'nothing is saved before the settings were read');

    const other = await openPage(() => json(403, { success: false, error: 'x' }));
    assert.strictEqual(other.nodes['admin-content'].hidden, true);
    assert.strictEqual(other.nodes['admin-gate'].hidden, false);
    assert.strictEqual(other.nodes['admin-feedback'].hidden, true);

    const owner = await openPage((url) => url.includes('saveAppearance')
        ? json(200, { success: true, appearance: { site } })
        : json(200, { success: true, dashboard: { appearance: { site }, links: [{ label: 'x', href: '/x/' }] } }));
    assert.strictEqual(owner.nodes['admin-content'].hidden, false);
    assert.strictEqual(owner.nodes['admin-bottom-nav-swipe'].checked, true);
    assert.strictEqual(owner.nodes['admin-bottom-nav-labels'].checked, false);
    await owner.submit();
    assert.deepStrictEqual({ ...owner.sent[1].body }, {
        bottomNavSwipeEnabled: '1', bottomNavLabelsEnabled: '0', bottomNavGlassEnabled: '1', visualEffectsLiteEnabled: '1'
    });
    console.log('OK: owner page');
})().catch((error) => { console.error(error); process.exit(1); });
