const modes = [...document.querySelectorAll('.mode-option')];
const slider = document.querySelector('#speed-slider');
const speedNumber = document.querySelector('#speed-number');
const speedDescription = document.querySelector('#speed-description');
const targetValue = document.querySelector('#target-value');
const toast = document.querySelector('#toast');
const fanList = document.querySelector('.fan-list');
const demoTag = document.querySelector('.demo-tag');
const connectionLabel = document.querySelector('.connection b');
const connectionDetail = document.querySelector('.connection small');
let toastTimer;
let agent = null;
let fans = [];
let selectedFanId = null;
const modeSpeeds = {silent: 55, performance: 85, custom: 55};
function notify(message) { toast.textContent = message; toast.classList.add('show'); clearTimeout(toastTimer); toastTimer = setTimeout(() => toast.classList.remove('show'), 3200); }
function selectedFan() { return fans.find(fan => fan.id === selectedFanId); }
function setMetric(id, value, fallback) { document.querySelector(id).textContent = value == null ? fallback : Number(value).toLocaleString('en-US', {maximumFractionDigits: 0}); }
function paintFanList() {
  fanList.replaceChildren();
  document.querySelector('.fans-label span').textContent = agent?.connected ? String(fans.length) : '—';
  if (!agent?.connected || !fans.length) {
    const item = document.createElement('div'); item.className = 'fan-item active';
    item.innerHTML = '<span class="fan-icon">⟳</span><span><b>Sin hardware conectado</b><small>Inicia el agente local</small></span><i class="status-dot" style="background:#8c6b51"></i>';
    fanList.append(item); return;
  }
  for (const fan of fans) {
    const button = document.createElement('button'); button.className = `fan-item${fan.id === selectedFanId ? ' active' : ''}`; button.dataset.fan = fan.id;
    const name = document.createElement('b'); name.textContent = fan.name;
    const small = document.createElement('small'); small.textContent = fan.canControl ? 'Control disponible' : 'Solo monitorización';
    const label = document.createElement('span'); label.append(name, small);
    const icon = document.createElement('span'); icon.className = 'fan-icon'; icon.textContent = '⟳';
    const dot = document.createElement('i'); dot.className = 'status-dot';
    button.append(icon, label, dot); button.addEventListener('click', () => selectFan(fan.id)); fanList.append(button);
  }
}
function selectFan(id) {
  selectedFanId = id;
  const fan = selectedFan();
  paintFanList();
  if (!fan) return;
  document.querySelector('#crumb-fan').textContent = fan.name;
  document.querySelector('#page-title').textContent = fan.name;
  setMetric('#rpm-value', fan.rpm, '—');
  const rpmNote = document.querySelector('#rpm-value').closest('.metric-card').querySelector('.metric-foot');
  rpmNote.textContent = agent?.connected ? 'Lectura instantánea del hardware' : 'Lectura simulada';
  setMetric('#target-value', fan.speed == null ? fan.rpm : fan.speed, '—');
  if (!fan.canControl) {
    slider.disabled = true;
    speedDescription.textContent = 'Este ventilador solo permite monitorización';
  } else {
    const mode = fan.mode === 'auto' ? 'auto' : 'custom';
    modes.forEach(item => item.classList.toggle('selected', item.dataset.mode === mode));
    slider.disabled = mode !== 'custom';
    if (fan.speed != null) { slider.value = fan.speed; speedNumber.textContent = fan.speed; }
    speedDescription.textContent = mode === 'auto' ? 'Control automático del hardware' : 'Arrastra para ajustar la velocidad';
  }
}
function updateLiveSensors() {
  const temps = agent?.temperatures || [];
  if (!temps.length) {
    if (agent?.connected) { setMetric('#temp-value', null, '—'); document.querySelectorAll('.sensor-row').forEach(row => row.hidden = true); }
    return;
  }
  const cpu = temps.find(t => /cpu|package|core|tctl|tdie|procesador/i.test(t.name)) || temps[0];
  const gpu = temps.find(t => /gpu|graphics|nvidia|radeon/i.test(t.name));
  setMetric('#temp-value', cpu?.celsius, '—');
  const rows = [...document.querySelectorAll('.sensor-row')];
  const entries = [cpu, gpu, ...temps.filter(t => t !== cpu && t !== gpu)].filter(Boolean);
  rows.forEach((row, i) => {
    if (!entries[i]) { row.hidden = true; return; }
    row.hidden = false;
    row.querySelector('b').textContent = entries[i].name;
    row.querySelector('small').textContent = agent.backend || 'Sensor del sistema';
    row.querySelector('strong').innerHTML = `${Number(entries[i].celsius).toFixed(0)}°<small>C</small>`;
  });
}
function setConnectionStatus(data) {
  agent = data;
  document.querySelector('#os-name').textContent = data.platform === 'Linux' ? 'Ubuntu / Linux' : data.platform;
  const live = data.connected && data.fans.length > 0;
  connectionLabel.textContent = live ? 'Hardware conectado' : data.connected ? 'Agente conectado' : 'Agente desconectado';
  connectionDetail.textContent = data.message || (live ? data.backend : 'Datos de demostración');
  demoTag.innerHTML = `<i></i> ${live ? 'EN VIVO' : 'DEMO'}`;
  demoTag.classList.toggle('live-tag', live);
  if (data.fans.length) {
    fans = data.fans;
    if (!fans.some(fan => fan.id === selectedFanId)) selectedFanId = fans[0].id;
    paintFanList(); selectFan(selectedFanId); updateLiveSensors();
  } else if (data.connected) {
    fans = []; selectedFanId = null; paintFanList();
    setMetric('#rpm-value', null, '—'); setMetric('#target-value', null, '—');
    updateLiveSensors();
  }
}
async function refreshAgent() {
  try {
    const response = await fetch('/api/status', {cache: 'no-store'});
    if (!response.ok) throw new Error('El agente ha respondido con un error.');
    setConnectionStatus(await response.json());
  } catch {
    if (agent?.connected) { agent = {...agent, connected: false}; fans = []; selectedFanId = null; connectionLabel.textContent = 'Agente desconectado'; connectionDetail.textContent = 'Reinicia el agente para recuperar el control.'; demoTag.innerHTML = '<i></i> DEMO'; demoTag.classList.remove('live-tag'); paintFanList(); }
  }
}
async function sendControl(body) {
  const fan = selectedFan();
  if (!agent?.connected || !fan) { notify('Inicia el agente local y conecta un ventilador compatible.'); return false; }
  if (!fan.canControl) { notify('Este ventilador solo permite monitorización.'); return false; }
  try {
    const response = await fetch(`/api/fans/${encodeURIComponent(fan.id)}/control`, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'No se pudo enviar el cambio.');
    notify(body.mode === 'auto' ? 'Control automático restaurado.' : `Velocidad solicitada: ${body.percent}%`);
    await refreshAgent(); return true;
  } catch (error) { notify(error.message || 'No se pudo conectar con el agente.'); return false; }
}
modes.forEach(button => button.addEventListener('click', async () => {
  const mode = button.dataset.mode;
  if (mode === 'auto') {
    if (await sendControl({mode: 'auto'})) { modes.forEach(item => item.classList.toggle('selected', item === button)); slider.disabled = true; speedDescription.textContent = 'Control automático del hardware'; }
    return;
  }
  const percent = modeSpeeds[mode];
  if (await sendControl({mode: 'custom', percent})) {
    modes.forEach(item => item.classList.toggle('selected', item === button));
    slider.disabled = mode !== 'custom'; slider.value = percent; speedNumber.textContent = percent;
    targetValue.textContent = percent.toLocaleString('en-US');
    speedDescription.textContent = mode === 'custom' ? 'Arrastra para ajustar la velocidad' : `Velocidad fija del perfil: ${percent}%`;
  }
}));
slider.addEventListener('change', async () => {
  const percent = Number(slider.value);
  if (await sendControl({mode: 'custom', percent})) {
    speedNumber.textContent = percent; targetValue.textContent = percent.toLocaleString('en-US');
  }
});
slider.addEventListener('input', () => { speedNumber.textContent = slider.value; });
document.querySelector('#refresh-btn').addEventListener('click', async () => { await refreshAgent(); notify(agent?.connected ? 'Lecturas del hardware actualizadas.' : 'Inicia el agente para leer el hardware.'); });
document.querySelector('#connect-btn').addEventListener('click', () => notify('Reabre Fan Control para iniciar de nuevo la conexión local.'));
document.querySelector('#learn-btn').addEventListener('click', () => notify('La app de GitHub Pages no controla hardware. Abre Fan Control en tu ordenador.'));
document.querySelector('#current-date').textContent = new Intl.DateTimeFormat('es-ES', {day:'2-digit', month:'short', year:'numeric'}).format(new Date()).toUpperCase();
const platform = navigator.userAgent.toLowerCase(); document.querySelector('#os-name').textContent = platform.includes('mac') ? 'macOS' : platform.includes('linux') ? 'Ubuntu / Linux' : 'Windows 10/11';
refreshAgent(); setInterval(refreshAgent, 2500);
