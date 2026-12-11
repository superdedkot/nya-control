'use strict';
// Exercise disclosure reconciliation without installing a browser or DOM library.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

class Element {
  constructor(tag = 'div') {
    this.tagName = tag;
    this.children = [];
    this.style = {};
    this.open = false;
    this.textContent = '';
  }
  append(...children) {
    for (const child of children) {
      if (child.parent) child.parent.children = child.parent.children.filter(item => item !== child);
      child.parent = this;
      this.children.push(child);
    }
  }
  replaceChildren(...children) {
    for (const child of this.children) child.parent = null;
    this.children = [];
    this.append(...children);
  }
  get firstElementChild() { return this.children[0]; }
  setAttribute() {}
  addEventListener(name, handler) { this[name] = handler; }
}

const elements = new Map();
const document = {
  createElement: tag => new Element(tag),
  getElementById: id => {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  },
};
const context = vm.createContext({document, window: {addEventListener() {}}, console});
const source = fs.readFileSync(path.join(__dirname, '../ui/app.js'), 'utf8');
// Avoid starting the asynchronous host poll; call render with controlled samples.
vm.runInContext(source.replace(/\nhostThemeReady\.finally\(poll\);\s*$/, '\n'), context);
context.sample = {
  at: Date.now() / 1000,
  cards: [
    {id: 'adapter-A', name: 'Same model', engines: []},
    {id: 'adapter-B', name: 'Same model', engines: []},
  ],
};
vm.runInContext('render(sample)', context);
assert.equal(elements.get('status').textContent, '');
context.sample.status = 'Ошибка сборщика';
vm.runInContext('render(sample)', context);
assert.equal(elements.get('status').textContent, context.sample.status);
delete context.sample.status;
const first = elements.get('gpu').children[0].children.at(-1);
const second = elements.get('gpu').children[1].children.at(-1);
first.open = true;
vm.runInContext('render(sample)', context);
assert.equal(elements.get('gpu').children[0].children.at(-1), first);
assert.equal(first.open, true);
assert.equal(second.open, false);
first.open = false;
second.open = true;
context.sample.cards.reverse();
vm.runInContext('render(sample)', context);
assert.equal(elements.get('gpu').children[0].children.at(-1), second);
assert.equal(second.open, true);
assert.equal(first.open, false);
context.sample.cards = [];
vm.runInContext('render(sample)', context);
assert.equal(vm.runInContext('gpuDetails.size', context), 0);
context.sample.fps = {permissionDenied: true};
vm.runInContext('render(sample)', context);
assert.equal(elements.get('fps-permission-warning').hidden, false);
context.sample.fps.permissionDenied = false;
vm.runInContext('render(sample)', context);
assert.equal(elements.get('fps-permission-warning').hidden, true);
console.log('GPU disclosure: open/close state, adapter identity, reorder and removal passed.');

async function testRestart() {
  const button = elements.get('fps-restart');
  let calls = 0;
  let complete;
  context.astra = { callBackend(method) {
    assert.equal(method, 'restart_as_admin');
    calls++;
    return new Promise(resolve => { complete = resolve; });
  } };
  await button.click();
  assert.equal(calls, 0);
  context.sample.fps.permissionDenied = true;
  vm.runInContext('render(sample)', context);
  const pending = button.click();
  assert.equal(button.disabled, true);
  await button.click();
  assert.equal(calls, 1);
  complete({accepted: false});
  await pending;
  assert.equal(button.disabled, false);
  assert.match(elements.get('fps-restart-status').textContent, /отменён/);
  console.log('FPS restart: click guard, duplicate suppression and UAC cancellation passed.');
}
async function testWidget() {
  const elements = new Map();
  const getElementById = id => {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  };
  const preview = {preview: true, active: false, formatId: 'compact', viewId: ''};
  const active = {preview: false, active: true, formatId: 'list', viewId: ''};
  const timers = new Map();
  const events = {};
  let nextTimer = 0;
  let update;
  let subscribed = false;
  let calls = 0;
  let opened;
  const sandbox = {
    document: {getElementById, createElement: tag => new Element(tag)},
    window: {addEventListener: (name, handler) => { events[name] = handler; }},
    setTimeout: callback => { timers.set(++nextTimer, callback); return nextTimer; },
    clearTimeout: id => timers.delete(id),
    astra: {
      async loadUi() {},
      async callBackend(method) {
        assert.equal(method, 'widget_snapshot');
        calls++;
        return {fresh: true, fps: 42, groups: {cpu: ['CPU 35%'], cores: ['Ядро 1: T1 30%'], vram: ['GPU · VRAM 4 ГиБ']}};
      },
      widget: {
        async getContext() { return preview; },
        onContextChange(handler) {
          update = handler;
          subscribed = true;
          return () => { subscribed = false; };
        },
        async openSurface(id) { opened = id; },
      },
    },
  };
  await vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../ui/widget.js'), 'utf8'), sandbox);
  assert.equal(calls, 0);
  assert.equal(getElementById('fps').textContent, '60.0');
  assert.equal(getElementById('details').hidden, true);
  update(active);
  await new Promise(setImmediate);
  assert.equal(calls, 1);
  assert.equal(getElementById('fps').textContent, '42.0');
  const rows = () => getElementById('metrics').children.map(row => row.textContent);
  assert.deepEqual(rows(), ['CPU 35%']);
  assert.equal(getElementById('metrics').hidden, false);
  update({...active, formatId: 'compact', config: {layout: 'all'}});
  assert.deepEqual(rows(), ['CPU 35%', 'Ядро 1: T1 30%', 'GPU · VRAM 4 ГиБ']);
  update({...active, formatId: 'compact', config: {layout: 'custom', fps: false, cpu: false, cores: true}});
  assert.deepEqual(rows(), ['Ядро 1: T1 30%']);
  assert.equal(getElementById('fps-row').hidden, true);
  update(active);
  assert.deepEqual(rows(), ['CPU 35%']);
  assert.equal(getElementById('fps-row').hidden, false);
  assert.equal(calls, 1);
  await getElementById('details').click();
  assert.equal(opened, 'details');
  assert.equal(timers.size, 1);
  update(preview);
  assert.equal(timers.size, 0);
  update(active);
  await new Promise(setImmediate);
  assert.equal(calls, 2);
  events.pagehide();
  assert.equal(timers.size, 0);
  assert.equal(subscribed, false);
  console.log('Desktop widget: preview, polling, details and teardown passed.');
}

Promise.all([testRestart(), testWidget()]).catch(error => { console.error(error); process.exitCode = 1; });