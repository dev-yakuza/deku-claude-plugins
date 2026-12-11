// 1.4.2 e2e browser (gxengine/browserbox.py): print the command srt makes of `true` under a settings file — the
// seatbelt profile the engine then appends its two fixed lines to (render.browser_profile). srt's own public API
// (SandboxManager.initialize + wrapWithSandbox), from the srt install the engine runs. Runs outside the sandbox and
// starts nothing: the command is only printed. usage: node srt_profile.mjs <srt dist/index.js> <settings.json>
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const [index, settings] = process.argv.slice(2);
const { SandboxManager, SandboxRuntimeConfigSchema } = await import(pathToFileURL(index).href);
await SandboxManager.initialize(SandboxRuntimeConfigSchema.parse(JSON.parse(readFileSync(settings, 'utf8'))));
const wrapped = await SandboxManager.wrapWithSandbox('true');
await new Promise((resolve) => process.stdout.write(wrapped, resolve));
await SandboxManager.reset();
process.exit(0);
