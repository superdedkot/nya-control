'use strict';
const $ = id => document.getElementById(id);
const sample = {
  fresh: true, fps: 60, groups: {
    cpu: ['CPU 28% · пик потока 55% · 52 °C'], gpu: ['Видеокарта: 45% · 60 °C'],
    ram: ['RAM 8,0 ГиБ / 16,0 ГиБ'], frame: ['Кадр 16,7 мс · GPU Busy 8,0 мс'],
    process: ['CPU процесса 12%'], vram: ['Видеокарта · VRAM 4,0 ГиБ / 8,0 ГиБ'],
    clocks: ['Видеокарта · GPU 1800 МГц · память 7000 МГц · 95 Вт'], cores: ['Ядро 1: T1 31% / T2 22%'],
  },
};
let context;
let timer;
let pending = false;
let disposed = false;
let unsubscribe;
const defaults = {fps: true, frame: false, cpu: true, process: false, ram: true,
  cores: false, gpu: true, vram: false, clocks: false};
let latest = {};
let message = '';
let displayedRows = '';

function render() {
  const config = context?.config || {};
  const preview = context?.preview;
  const data = preview ? sample : latest;
  const enabled = key => {
    if (config.layout === 'custom') return typeof config[key] === 'boolean' ? config[key] : defaults[key];
    return config.layout === 'all' || context?.viewId === 'details' ||
      (context?.formatId === 'list' ? defaults[key] : key === 'fps');
  };
  const keys = Object.keys(defaults).filter(enabled);
  const rows = keys.filter(key => key !== 'fps').flatMap(key => data.groups?.[key] || []);
  const signature = JSON.stringify(rows);
  if (signature !== displayedRows) {
    $('metrics').replaceChildren(...rows.map(text => {
      const row = document.createElement('li');
      row.textContent = text;
      return row;
    }));
    displayedRows = signature;
  }
  $('metrics').hidden = !rows.length;
  $('fps-row').hidden = !enabled('fps');
  $('fps').textContent = Number.isFinite(data.fps) ? data.fps.toFixed(1) : '—';
  const status = !keys.length ? 'Выберите показатели в настройках виджета' : preview ? '' :
    message || (enabled('fps') && data.permissionDenied ? 'Нет доступа к FPS' : data.fresh ? '' : 'Нет свежих данных');
  if ($('status').textContent !== status) $('status').textContent = status;
}
const active = () => !disposed && context?.active && !context.preview;
async function poll() {
  if (!active() || pending) return;
  pending = true;
  try {
    const data = await astra.callBackend('widget_snapshot', {});
    if (active()) { latest = data; message = ''; render(); }
  } catch {
    if (active()) { latest = {}; message = 'Нет связи с Nya Control'; render(); }
  } finally {
    pending = false;
    if (active()) timer = setTimeout(poll, 1000);
  }
}
function update(next) {
  const wasActive = active();
  context = next;
  $('details').hidden = !active() || !!next.viewId;
  if (!active()) clearTimeout(timer);
  if (!wasActive && active()) { latest = {}; message = 'Ожидание данных…'; void poll(); }
  render();
}
$('details').addEventListener('click', async () => {
  if (!active() || $('details').disabled) return;
  $('details').disabled = true;
  try { await astra.widget.openSurface('details'); }
  catch { if (active()) $('status').textContent = 'Не удалось открыть подробности'; }
  finally { $('details').disabled = false; }
});
window.addEventListener('pagehide', () => {
  disposed = true;
  clearTimeout(timer);
  unsubscribe?.();
}, {once: true});
async function start() {
  await astra.loadUi({apiVersion: 1});
  const initial = await astra.widget.getContext();
  if (disposed) return;
  unsubscribe = astra.widget.onContextChange(update);
  update(initial);
}
start().catch(() => { if (!disposed) { message = 'Виджет Astra недоступен'; render(); } });