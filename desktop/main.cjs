const { app, BrowserWindow, dialog, session } = require('electron');
const { spawn } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');
const http = require('node:http');

let APP_URL = '';
let agent = null;
let windowRef = null;
let quitting = false;
let finalizingQuit = false;

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on('second-instance', () => {
    if (windowRef) { if (windowRef.isMinimized()) windowRef.restore(); windowRef.focus(); }
  });
  app.whenReady().then(startApp);
}

function launchAgent(port) {
  const childEnv = {...process.env, FAN_CONTROL_EMBEDDED: '1', FAN_CONTROL_PORT: String(port)};
  if (app.isPackaged) {
    const executable = path.join(process.resourcesPath, 'agent', process.platform === 'win32' ? 'FanControl-agent.exe' : 'FanControl-agent');
    if (!fs.existsSync(executable)) throw new Error('No se encontró el agente incluido en la descarga.');
    agent = spawn(executable, [], { stdio: 'ignore', windowsHide: true, env: childEnv });
  } else {
    const python = process.env.PYTHON || (process.platform === 'win32' ? 'py' : 'python3');
    const args = process.platform === 'win32' && python === 'py' ? ['-3', path.join(__dirname, '..', 'agent.py')] : [path.join(__dirname, '..', 'agent.py')];
    agent = spawn(python, args, { stdio: 'ignore', windowsHide: true, env: childEnv });
  }
  agent.on('error', error => showStartupError(`No se pudo iniciar el servicio local: ${error.message}`));
  agent.on('exit', (code) => {
    if (!quitting && code !== 0) showStartupError('El servicio de hardware se cerró inesperadamente.');
  });
}

function reserveLocalPort() {
  return new Promise((resolve, reject) => {
    const probe = http.createServer();
    probe.once('error', reject);
    probe.listen(0, '127.0.0.1', () => {
      const {port} = probe.address();
      probe.close(error => error ? reject(error) : resolve(port));
    });
  });
}

function waitForAgent(timeoutMs = 20000) {
  return new Promise((resolve, reject) => {
    const started = Date.now();
    const probe = () => {
      const request = http.get(`${APP_URL}/api/status`, response => {
        response.resume();
        if (response.statusCode === 200) resolve();
        else retry();
      });
      request.setTimeout(800, () => request.destroy());
      request.on('error', retry);
    };
    const retry = () => {
      if (Date.now() - started > timeoutMs) reject(new Error('El servicio local no respondió.'));
      else setTimeout(probe, 300);
    };
    probe();
  });
}

async function startApp() {
  try {
    const port = await reserveLocalPort();
    APP_URL = `http://127.0.0.1:${port}`;
    launchAgent(port);
    await waitForAgent();
    session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
      callback({responseHeaders: {
        ...details.responseHeaders,
        'Content-Security-Policy': ["default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self' data:; img-src 'self' data:; connect-src 'self'"]
      }});
    });
    windowRef = new BrowserWindow({
      width: 1280,
      height: 850,
      minWidth: 760,
      minHeight: 620,
      title: 'Fan Control',
      backgroundColor: '#101114',
      autoHideMenuBar: true,
      webPreferences: {contextIsolation: true, nodeIntegration: false, sandbox: true}
    });
    windowRef.webContents.setWindowOpenHandler(() => ({action: 'deny'}));
    windowRef.webContents.on('will-navigate', (event, url) => {
      try {
        if (new URL(url).origin !== APP_URL) event.preventDefault();
      } catch {
        event.preventDefault();
      }
    });
    windowRef.on('closed', () => { windowRef = null; });
    await windowRef.loadURL(APP_URL);
  } catch (error) {
    showStartupError(error.message);
  }
}

function showStartupError(message) {
  if (quitting) return;
  quitting = true;
  dialog.showErrorBox('Fan Control', `${message}\n\nCierra cualquier instancia anterior y vuelve a abrir Fan Control.`);
  if (agent && !agent.killed) agent.kill();
  app.quit();
}

app.on('before-quit', event => {
  if (finalizingQuit || !agent || agent.killed) return;
  event.preventDefault();
  quitting = true;
  const request = http.request(`${APP_URL}/api/release`, {
    method: 'POST',
    headers: {Origin: APP_URL, 'Content-Length': '2', 'Content-Type': 'application/json'}
  }, response => {
    response.resume();
    finishQuit();
  });
  request.on('error', finishQuit);
  request.setTimeout(1500, () => { request.destroy(); finishQuit(); });
  request.end('{}');
});

function finishQuit() {
  if (finalizingQuit) return;
  finalizingQuit = true;
  if (agent && !agent.killed) agent.kill();
  app.quit();
}

app.on('window-all-closed', () => app.quit());
