const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

function loadApp(mobile = false) {
  let onBreakpointChange;
  const elements = new Map();
  function element() {
    return {
      children: [], text: '',
      set innerHTML(value) { this.text = value; this.children = []; },
      get innerHTML() { return this.text; },
      appendChild(child) { this.children.push(child); },
      setAttribute() {}, addEventListener() {},
    };
  }
  const context = vm.createContext({
    document: {
      getElementById(id) {
        if (!elements.has(id)) elements.set(id, element());
        return elements.get(id);
      },
      createElement: element,
      querySelectorAll: () => [],
      querySelector: () => element(),
    },
    window: { matchMedia: () => ({ matches: mobile, addEventListener(event, callback) { onBreakpointChange = callback; } }) },
    ResizeObserver: class { observe() {} },
    Intl,
  });
  const html = fs.readFileSync(path.join(__dirname, '../index.html'), 'utf8');
  vm.runInContext([...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].find(match => match[1].includes('const sessions ='))[1], context);
  function render(year, month, day, view = 'day', type = 'all') {
    vm.runInContext(`selectedDate = new Date(${year}, ${month - 1}, ${day});
      view = '${view}'; locationFilter = 'beacon'; typeFilter = '${type}'; render();`, context);
    const flatten = element => element.innerHTML + element.children.map(flatten).join('');
    return flatten(elements.get('schedule'));
  }
  return { context, render, elements, resize: mobile => onBreakpointChange({ matches: mobile }) };
}

test('Thursday women’s class starts December 3 in day and week views', () => {
  const app = loadApp();
  assert.doesNotMatch(app.render(2026, 11, 26), /Women’s Only/);
  assert.match(app.render(2026, 12, 3), /5:15 PM–6:15 PM.*Women’s Only · All Levels/);
  assert.match(app.render(2026, 12, 10), /Women’s Only · All Levels/);
  assert.equal((app.render(2026, 11, 23, 'week').match(/Women’s Only/g) || []).length, 1);
  assert.equal((app.render(2026, 11, 30, 'week').match(/Women’s Only/g) || []).length, 2);
});

test('Beacon additions and women’s classification render correctly', () => {
  const app = loadApp();
  assert.match(app.render(2026, 11, 30, 'day', 'gi'), /7:30 PM–8:30 PM.*All Levels · Gi/);
  assert.match(app.render(2026, 12, 2, 'day', 'open'), /7:30 PM–8:30 PM.*BJJ Open Mat/);
  assert.match(app.render(2026, 12, 5, 'day', 'other'), /8:15 AM–9:15 AM.*Women’s Only · All Levels/);
  assert.doesNotMatch(app.render(2026, 12, 5, 'day', 'open'), /Women’s Only|Q&A/);
  assert.doesNotMatch(app.render(2026, 12, 3, 'day', 'gi'), /Women’s Only/);
});

test('existing rotation anchor and unchanged location counts are preserved', () => {
  const { context } = loadApp();
  assert.equal(vm.runInContext("classType('rot-sat', rotationKey(new Date(2026,8,12)))", context), 'gi');
  assert.equal(vm.runInContext("classType('rot-mon', rotationKey(new Date(2026,8,14)))", context), 'gi');
  assert.equal(vm.runInContext("sessions.filter(s=>s.loc==='fishkill').length", context), 3);
  assert.equal(vm.runInContext("sessions.filter(s=>s.loc==='snake').length", context), 12);
});

test('mobile starts in one-day view and resizing updates the view', () => {
  const mobile = loadApp(true);
  assert.equal(mobile.elements.get('schedule').children.length, 1);
  assert.equal(mobile.elements.get('schedule').className, 'grid day-view');
  const desktop = loadApp();
  assert.equal(desktop.elements.get('schedule').children.length, 7);
  desktop.resize(true);
  assert.equal(desktop.elements.get('schedule').children.length, 1);
  assert.equal(desktop.elements.get('schedule').className, 'grid day-view');
  desktop.resize(false);
  assert.equal(desktop.elements.get('schedule').children.length, 7);
});
