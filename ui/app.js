'use strict';
const $ = id => document.getElementById(id);
let stopped = false;
let monitorSignature = '';
const gpuDetails = new Map();
let savingOverlay = false;
const overlayKeys = ['fps', 'frame', 'cpu', 'process', 'ram', 'cores', 'gpu', 'vram', 'clocks'];
let paletteSignature = '';
let hostThemeReady = Promise.resolve();
async function syncOverlayPalette() {
  // Canvas resolves host CSS colors (including modern color functions) to RGB.
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d', {willReadFrequently: true});
  if (!ctx) return;
  const palette = {};
  for (const [key, token, fallback] of [['surface', '--surface', 'Canvas'], ['text', '--ink', 'CanvasText'], ['muted', '--muted', 'CanvasText'], ['accent', '--accent', 'Highlight']]) {
    const probe = document.createElement('span');
    probe.style.color = `var(${token}, ${fallback})`;
    document.body.append(probe);
    const color = getComputedStyle(probe).color;
    probe.remove();
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = color;
    ctx.fillRect(0, 0, 1, 1);
    const rgb = ctx.getImageData(0, 0, 1, 1).data;
    palette[key] = rgb[0] | (rgb[1] << 8) | (rgb[2] << 16);
  }
  const root = document.documentElement;
  const style = getComputedStyle(root);
  const material = root.dataset.material || style.getPropertyValue('--material').trim();
  const glass = (material === 'glass' || root.dataset.fluent === 'true') && root.dataset.glass !== 'off';
  palette.glass = glass;
  const signature = JSON.stringify(palette);
  if (signature !== paletteSignature) {
    await astra.callBackend('style_overlay', {palette});
    paletteSignature = signature;
  }
}
function node(tag, text, className) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (className) n.className = className;
  return n;
}
function meter(label, value) {
  const row = node('div', undefined, 'metric');
  row.append(node('span', label), node('b', Number.isFinite(value) ? `${value.toFixed(1)}%` : '—'));
  const bar = node('progress');
  bar.max = 100;
  if (Number.isFinite(value)) bar.value = value;
  bar.setAttribute('aria-label', label);
  row.append(bar);
  return row;
}
function bytes(value) {
  return Number.isFinite(value) ? `${(value / 1073741824).toLocaleString('ru-RU', {maximumFractionDigits: 2})} ГиБ` : 'нет данных';
}
function memoryRow(label, used, total) {
  const row = node('div');
  row.append(node('p', `${label}: ${bytes(used)}${Number.isFinite(total) && total > 0 ? ` из ${bytes(total)}` : ''}`));
  if (Number.isFinite(total) && total > 0) row.append(meter('Занято памяти', Number.isFinite(used) ? used / total * 100 : null));
  return row;
}
function render(data) {
  const stale = !data.at || Date.now() / 1000 - data.at > 5;
  $('status').textContent = data.status || (stale ? 'Данные устарели' : '');
  const monitors = data.monitors || [];
  const signature = JSON.stringify(monitors);
  if (signature !== monitorSignature) {
    $('monitor').replaceChildren(...monitors.map(m => {
      const duplicate = m.duplicates?.length ? ` · дубль с ${m.duplicates.join(', ')}` : '';
      const option = node('option', `Монитор ${m.number ?? '?'} · ${m.name || 'Дисплей'} · ${m.width}×${m.height}${m.hz ? ` · ${m.hz} Гц` : ''}${m.primary && !m.clone ? ' · основной' : ''}${duplicate}`);
      option.value = m.id;
      return option;
    }));
    monitorSignature = signature;
  }
  $('monitor').disabled = !monitors.length;
  $('monitor').value = data.selected || '';
  const active = data.active;
  const selectedMonitor = monitors.find(m => m.id === data.selected);
  const tracking = active && active.monitor === (selectedMonitor?.sourceId || data.selected);
  $('active').textContent = active ? `${active.title || 'Окно без заголовка'} · PID ${active.pid}` : 'Нет активного окна';
  const fps = data.fps || {};
  $('fps-permission-warning').hidden = !fps.permissionDenied;
  const ms = value => Number.isFinite(value) ? `${value.toFixed(2)} мс` : 'нет данных';
  $('frame-metrics').textContent = `Время кадра: ${ms(fps.frameMs)} · GPU Busy: ${ms(fps.gpuBusyMs)} · CPU процесса: ${Number.isFinite(data.process?.cpu) ? `${data.process.cpu.toFixed(1)}%` : 'нет данных'}`;
  const recording = data.recording || {};
  $('recording-toggle').checked = !!recording.enabled;
  $('recording-status').textContent = `${recording.enabled ? 'Запись включена' : 'Запись выключена'} · строк: ${recording.rows || 0} · ${recording.path || recording.folder || ''}${recording.error ? ` · Ошибка: ${recording.error}` : ''}`;
  const overlay = data.overlay || {};
  $('overlay-toggle').checked = !!overlay.enabled;
  $('overlay-status').textContent = overlay.error || (overlay.enabled ? 'Виджет включён · обновление 5 раз в секунду' : 'Виджет скрыт');
  if (!savingOverlay && overlay.options) {
    for (const key of overlayKeys) $(`overlay-${key}`).checked = !!overlay.options[key];
    $('overlay-opacity').value = String(overlay.options.opacity);
    $('overlay-locked').checked = !!overlay.options.locked;
  }
  $('fps').textContent = tracking && !stale && Number.isFinite(fps.value) ? fps.value.toFixed(1) : '—';
  $('fps-status').textContent = tracking ? (fps.status || 'Ожидание') : 'Активное окно не на выбранном мониторе';
  $('fps-diagnostic').textContent = `Состояние: ${fps.phase || 'ожидание'}. Процесс окна: ${active?.pid || '—'}. Процесс сбора: ${fps.capturePid || '—'}. Прочитано кадров: ${fps.frames || 0}. Формат данных получен: ${fps.headerSeen ? 'да' : 'нет'}.`;
  $('fps-diagnostic').textContent += ` Версия сборщика: ${fps.build || 'старая'}. Строк получено: ${fps.linesRead || 0}. Источник: ${fps.source || 'неизвестен'}. Первые строки: ${JSON.stringify(fps.outputPreview || [])}`;
  $('fps-diagnostic').textContent += ` Предыдущий сеанс: ${JSON.stringify(fps.previousCapture || null)}`;
  $('cpu-status').textContent = data.cpuStatus || '';
  const cpu = data.cpu || {};
  $('cpu-summary').replaceChildren(meter('Общая загрузка процессора', stale ? null : cpu.usage), meter('Самый загруженный логический поток', stale ? null : cpu.peak));
  const sensors = data.sensors || {};
  $('cpu-temperature').textContent = (sensors.cpu || []).length ? `Температуры CPU: ${sensors.cpu.map(s => `${s.name}: ${s.value.toFixed(0)} °C`).join(' · ')}` : (sensors.cpuStatus || 'Ожидание датчиков CPU…');
  $('cpu-topology').textContent = cpu.heterogeneous ? 'Windows сообщает разные классы ядер. Больший номер класса означает более производительный класс; это не всегда буквальное обозначение P/E.' : 'Один класс ядер: разделение на P/E не обнаружено. Пары потоков сгруппированы по физическим ядрам.';
  const cores = new Map();
  for (const thread of data.threads || []) {
    if (!cores.has(thread.core)) {
      const card = node('article');
      card.append(node('h3', `Ядро ${thread.core + 1}${cpu.heterogeneous ? ` · класс ${thread.efficiencyClass}` : ''}`));
      cores.set(thread.core, card);
    }
    cores.get(thread.core).append(meter(`Поток ${thread.thread + 1} · CPU ${thread.group}:${thread.logical}`, stale ? null : thread.usage));
  }
  $('cpu').replaceChildren(...cores.values());
  if (!cores.size) $('cpu').append(node('p', 'Ожидание первого интервала CPU…'));
  $('ram-status').textContent = data.ramStatus || '';
  $('ram').replaceChildren();
  if (data.ram && !stale) {
    $('ram').append(memoryRow('Используется', data.ram.used, data.ram.total), node('p', `Доступно: ${bytes(data.ram.available)}`));
  } else $('ram').append(node('p', 'Нет свежих данных о памяти'));
  $('gpu-status').textContent = [data.gpuStatus, data.memoryStatus].filter(Boolean).join(' · ');
  $('gpu').replaceChildren(...(data.cards || []).filter(card => !card.memory?.software).map(card => {
    const item = node('article');
    item.append(node('h3', card.name), meter('Нагрузка видеокарты', stale ? null : card.usage));
    item.append(node('p', `Температура GPU: ${!stale && Number.isFinite(card.temperature) ? `${card.temperature} °C` : 'датчик недоступен'}`));
    const telemetry = card.telemetry || {};
    const measure = (value, unit) => Number.isFinite(value) && !stale ? `${value.toFixed(0)} ${unit}` : 'нет данных';
    item.append(node('p', `Частота GPU: ${measure(telemetry.graphicsMHz, 'МГц')} · память: ${measure(telemetry.memoryMHz, 'МГц')} · потребление: ${measure(telemetry.powerWatts, 'Вт')}`));
    const memory = card.memory || {};
    item.append(memoryRow('Видеопамять на карте', stale ? null : memory.dedicatedUsed, memory.dedicatedTotal));
    item.append(memoryRow('Оперативная память для видеокарты', stale ? null : memory.sharedUsed, null));
    item.append(node('p', 'Видеопамять хранит текстуры и данные графики. Общая память — часть обычной оперативной памяти, используемая видеокартой.', 'muted'));
    // Preserve the actual disclosure element across samples, including open state.
    let details = gpuDetails.get(card.id);
    if (!details) {
      details = node('details');
      details.append(node('summary', 'Подробнее: чем занята видеокарта'));
      gpuDetails.set(card.id, details);
    }
    details.replaceChildren(details.firstElementChild);
    for (const engine of card.engines) {
      const row = meter(engine.name, stale ? null : engine.usage);
      row.title = engine.description || '';
      details.append(row, node('p', engine.description || '', 'muted'));
    }
    item.append(details);
    return item;
  }));
  for (const id of gpuDetails.keys()) {
    if (!(data.cards || []).some(card => card.id === id)) gpuDetails.delete(id);
  }
}
async function saveOverlayOptions() {
  if (savingOverlay) return;
  const options = Object.fromEntries(overlayKeys.map(key => [key, $(`overlay-${key}`).checked]));
  options.opacity = Number($('overlay-opacity').value);
  options.locked = $('overlay-locked').checked;
  savingOverlay = true;
  const controls = [...$('overlay-options').querySelectorAll('input, select'), $('overlay-locked')];
  controls.forEach(control => { control.disabled = true; });
  try {
    await astra.callBackend('configure_overlay', {options});
    $('overlay-settings-status').textContent = 'Настройки сохранены';
  } catch (error) { $('overlay-settings-status').textContent = String(error); }
  finally {
    savingOverlay = false;
    controls.forEach(control => { control.disabled = false; });
  }
}
$('overlay-options').addEventListener('change', saveOverlayOptions);
$('overlay-locked').addEventListener('change', saveOverlayOptions);
$('monitor').addEventListener('change', async () => {
  try { await astra.callBackend('select_monitor', {monitor: $('monitor').value}); }
  catch (error) { $('status').textContent = String(error); }
});
$('overlay-toggle').addEventListener('change', async () => {
  try {
    const state = await astra.callBackend('set_overlay', {enabled: $('overlay-toggle').checked});
    $('overlay-toggle').checked = !!state.enabled;
    $('overlay-status').textContent = state.error || '';
  } catch (error) { $('overlay-status').textContent = String(error); }
});
$('recording-toggle').addEventListener('change', async () => {
  try {
    const result = await astra.callBackend('set_recording', {enabled: $('recording-toggle').checked});
    $('recording-toggle').checked = !!result.enabled;
    $('recording-status').textContent = result.error || result.path || result.folder;
  } catch (error) { $('recording-status').textContent = String(error); }
});
$('fps-restart').addEventListener('click', async () => {
  const button = $('fps-restart');
  if (button.disabled || $('fps-permission-warning').hidden) return;
  const status = $('fps-restart-status');
  button.disabled = true;
  status.textContent = 'Подтвердите запрос Windows…';
  try {
    const result = await astra.callBackend('restart_as_admin', {});
    status.textContent = result.accepted ? 'Запрос принят. Ожидаем перезапуск Astra…' : 'Перезапуск отменён. Astra продолжает работать.';
  } catch (error) {
    status.textContent = `Не удалось запросить перезапуск: ${error}`;
  } finally {
    button.disabled = false;
  }
});
async function poll() {
  if (stopped) return;
  try {
    render(await astra.callBackend('snapshot', {}));
    await syncOverlayPalette();
  }
  catch (error) {
    $('status').textContent = `Нет связи: ${error}`;
    $('fps').textContent = '—';
    document.querySelectorAll('progress').forEach(bar => bar.removeAttribute('value'));
  }
  if (!stopped) setTimeout(poll, 1000);
}
window.addEventListener('pagehide', () => { stopped = true; });
// Initialize the full appearance environment before the first palette sample.
hostThemeReady = window.astra?.loadUi?.({apiVersion: 1}).catch(error => {
  console.warn('Не удалось загрузить оформление Astra:', error);
}) || Promise.resolve();
hostThemeReady.finally(poll);