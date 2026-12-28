// 1.4.2 e2e browser (gxengine/browserbox.py): the Playwright browser server of one `e2e` run. The engine starts it in
// its browser boundary (render.render_browser_srt + render.BROWSER_RULES) with the Playwright of the engine home —
// never the repository's, which a role can change.
//
//   node browser_server.cjs <playwright-core folder> <a read-denied file> <a write-denied folder>
//
// First it tries its own boundary: the file must not be readable, the folder not writable, an address outside this
// machine not reachable — each refused by the sandbox (EPERM / EACCES), or no browser starts. Then one JSON line on
// stdout: {"ws", "pid"} or {"error"}. It ends when its stdin closes (the engine is done, or dead) and, with exit 4,
// when the browser ends by itself — 1.5.9 L2: also when its stdin closes after the browser process ended but before
// Playwright said 'close' (it does on that process's 'close', once every holder of its stdio ended — a helper process
// of the browser may keep it; its 'exit' sets exitCode before). The engine reads exit 4 as "the browser ended during
// the run" (browserbox.LOST_EXIT).
'use strict';
const fs = require('fs');
const net = require('net');
const path = require('path');

const [core, unreadable, unwritable] = process.argv.slice(2);
const REFUSED = new Set(['EPERM', 'EACCES']);
const OUTSIDE = { host: '192.0.2.1', port: 80 }; // TEST-NET-1 (RFC 5737): nobody's address
const PROBE_MS = 3000;

function say(obj, code) {
  process.stdout.write(JSON.stringify(obj) + '\n', () => { if (code !== undefined) process.exit(code); });
}

function refusedBySandbox(what, action) {
  try {
    action();
  } catch (e) {
    return REFUSED.has(e.code) ? null : `${what}: ${e.code || e.message} (expected the sandbox's refusal)`;
  }
  return `${what}: allowed`;
}

function noNetwork() {
  return new Promise((resolve) => {
    const s = net.connect(OUTSIDE);
    const end = (problem) => { s.destroy(); resolve(problem); };
    s.setTimeout(PROBE_MS, () => end('network outside this machine: not refused'));
    s.on('connect', () => end('network outside this machine: allowed'));
    s.on('error', (e) => end(REFUSED.has(e.code) ? null
      : `network outside this machine: ${e.code} (expected the sandbox's refusal)`));
  });
}

(async () => {
  const problem = refusedBySandbox('reading the engine records', () => fs.readFileSync(unreadable))
    || refusedBySandbox('writing outside the browser temp folder', () => fs.writeFileSync(path.join(unwritable, 'probe'), ''))
    || await noNetwork();
  if (problem) return say({ error: `the browser boundary is open — ${problem}` }, 3);
  const { chromium } = require(core);
  const server = await chromium.launchServer({ host: '127.0.0.1', port: 0 });
  let ending = false;
  server.on('close', () => { if (!ending) process.exit(4); });
  const browser = server.process();
  const end = async () => {
    if (ending) return;
    ending = true;
    // 1.5.9 L2: looked at again at the end. Ended → exit 4 at once: Playwright's close() would wait for that 'close'
    // (30 s), past the engine's grace, and a killed server says nothing; the engine ends Chromium's group and removes
    // its temp folder either way
    if (browser.exitCode !== null || browser.signalCode !== null) process.exit(4);
    await server.close().catch(() => {});
    process.exit(0);
  };
  process.stdin.on('end', end).on('error', end).resume();
  say({ ws: server.wsEndpoint(), pid: server.process().pid });
})().catch((e) => say({ error: String((e && e.message) || e).slice(0, 2000) }, 3));
