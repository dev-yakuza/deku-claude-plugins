#!/usr/bin/env node
// A fake script2video CLI for Studio's tests (m1-plan §4.3, D-M1-8). No dependencies, no servers, no models.
// machine.json points at tests/py/drivers/fake_s2v_cli (this file is its packages/cli/dist/main.js).
//
// It keeps s2v's contract as Studio reads it: stdout is JSON only, every line for people (`→ …`, `busy (…)`,
// `ok:` / `CHECK FAILED:`, lint diagnostics) goes to stderr; an unknown flag or output exits 2 with no JSON; every
// JSON answer carries one key Studio does not know (`fake_unknown`). The scenario comes from the file named by
// STUDIO_TEST_FAKE_S2V_SCENARIO (JSON, see SCENARIO below); each call is appended to `calls.log` beside it.
// What inspect hashes for each kind of edit follows fake_inspect_table.json (written by hand in M1b; M1j makes it
// from real s2v, m1-plan §12.3).
'use strict';
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const FAKE_ROOT = path.resolve(__dirname, '..', '..', '..');
const TABLE = JSON.parse(fs.readFileSync(path.join(FAKE_ROOT, 'fake_inspect_table.json'), 'utf8'));
const SCENARIO_FILE = process.env.STUDIO_TEST_FAKE_S2V_SCENARIO || '';
const SCENARIO = (() => {
  if (!SCENARIO_FILE) return {};
  try {
    return JSON.parse(fs.readFileSync(SCENARIO_FILE, 'utf8'));
  } catch {
    return {};
  }
})();
const UNKNOWN = { fake_unknown: { note: 'a key Studio must ignore' } };

// ---------- small helpers ----------
function canon(v) {
  if (Array.isArray(v)) return v.map(canon);
  if (v && typeof v === 'object') {
    const o = {};
    for (const k of Object.keys(v).sort()) o[k] = canon(v[k]);
    return o;
  }
  return v;
}
const sha256 = (data) => crypto.createHash('sha256').update(data).digest('hex');
const hashOf = (v) => sha256(JSON.stringify(canon(v)));
const out = (v) => process.stdout.write(`${JSON.stringify({ ...v, ...UNKNOWN }, null, 2)}\n`);
const err = (m) => process.stderr.write(`${m}\n`);
const fileSha = (p) => {
  try {
    return fs.statSync(p).isFile() ? sha256(fs.readFileSync(p)) : null;
  } catch {
    return null;
  }
};

function logCall(argv) {
  if (!SCENARIO_FILE) return;
  const log = SCENARIO.log || path.join(path.dirname(SCENARIO_FILE), 'calls.log');
  fs.appendFileSync(
    log,
    `${JSON.stringify({
      argv,
      heavy_token: !!process.env.S2V_HEAVY_LOCK_TOKEN,
      no_open: process.env.S2V_NO_OPEN ?? null,
      no_sandbox: process.env.S2V_CAPTURE_NO_SANDBOX ?? null,
      cwd: process.cwd(),
      // 0.2.10: what lock.py leaves of node's own environment for the child
      node_env: { NODE_OPTIONS: process.env.NODE_OPTIONS ?? null, NODE_PATH: process.env.NODE_PATH ?? null },
    })}\n`,
  );
}

class UsageError extends Error {}

// ---------- flags (each command takes only its own, as s2v does) ----------
const FLAGS = {
  lint: {},
  check: {},
  doctor: {},
  sentences: { json: 'bool' },
  inspect: { json: 'bool', 'hash-version': 'value' },
  tts: { retry: 'multi', 'no-asr': 'bool', recheck: 'bool' },
  snapshot: { output: 'value', 'frozen-audio': 'bool', frames: 'bool', 'out-dir': 'value', draft: 'bool', fps: 'value' },
  render: {
    output: 'value',
    'frozen-audio': 'bool',
    'out-dir': 'value',
    watermark: 'value',
    draft: 'bool',
    fps: 'value',
    'no-cache': 'bool',
    workers: 'value',
  },
  'services status': { json: 'bool' },
  // s2v 0.18 args.ts FLAGS['clip …']
  'clip setup': { 'accept-ltx-license': 'bool', 'max-memory-gb': 'value' },
  'clip build': {
    'dry-run': 'bool',
    json: 'bool',
    takes: 'value',
    only: 'value',
    'max-memory-gb': 'value',
    'no-open': 'bool',
    'no-commands': 'bool',
  },
  'clip review': { 'no-open': 'bool', 'no-commands': 'bool' },
  'clip pick': { key: 'value' },
  'clip unpick': { key: 'value' },
  'clip redo': { key: 'value', cancel: 'bool' },
  'clip status': { json: 'bool' },
  // s2v args.ts FLAGS.capture
  capture: {
    out: 'value',
    text: 'value',
    'assets-dir': 'value',
    width: 'value',
    height: 'value',
    selector: 'value',
    'allow-host': 'multi',
    timeout: 'value',
  },
};

function parseFlags(key, args) {
  const spec = FLAGS[key];
  const values = {};
  const positionals = [];
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a.startsWith('--')) {
      const [name, inline] = a.slice(2).split(/=(.*)/s);
      const kind = spec[name];
      if (!kind) throw new UsageError(`s2v ${key}: unknown flag --${name}`);
      if (kind === 'bool') {
        if (inline !== undefined) throw new UsageError(`--${name} takes no value`);
        values[name] = true;
      } else {
        const v = inline !== undefined ? inline : args[++i];
        if (v === undefined) throw new UsageError(`--${name} needs a value`);
        if (kind === 'multi') (values[name] = values[name] || []).push(v);
        else values[name] = v;
      }
    } else positionals.push(a);
  }
  return { values, positionals };
}

// ---------- the script ----------
// the leaf directives that are visuals (s2v parse.ts VISUAL_LEAF); ::shot · ::enter · ::exit are stage directions,
// any other leaf (::bullets, ::pause …) is an error: it needs a container
const VISUAL_LEAF = ['title', 'image', 'video', 'thumbnail'];
const STAGE_DIRECTIONS = ['shot', 'enter', 'exit'];

function splitInline(text) {
  // "{ voice: "qwen:Sohee", style: "a, b" }" -> {voice, style}
  const t = text.trim().replace(/^\{/, '').replace(/\}$/, '');
  const o = {};
  let depth = 0;
  let quote = null;
  let cur = '';
  const parts = [];
  for (const ch of t) {
    if (quote) {
      cur += ch;
      if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'") quote = ch;
    if (ch === '{' || ch === '[') depth++;
    if (ch === '}' || ch === ']') depth--;
    if (ch === ',' && depth === 0) {
      parts.push(cur);
      cur = '';
    } else cur += ch;
  }
  if (cur.trim()) parts.push(cur);
  for (const p of parts) {
    const m = /^\s*([\w-]+)\s*:\s*(.*)$/s.exec(p);
    if (m) o[m[1]] = scalar(m[2]);
  }
  return o;
}

function scalar(v) {
  const t = v.trim();
  if (/^".*"$/s.test(t) || /^'.*'$/s.test(t)) return t.slice(1, -1);
  if (/^-?\d+(\.\d+)?$/.test(t)) return Number(t);
  if (t === 'true' || t === 'false') return t === 'true';
  if (t.startsWith('{')) return splitInline(t);
  if (/^\[.*\]$/s.test(t))
    return t
      .slice(1, -1)
      .split(',')
      .map((x) => x.trim())
      .filter((x) => x)
      .map(scalar);
  return t;
}

function parseScript(file) {
  const text = fs.readFileSync(file, 'utf8');
  const lines = text.split(/\r?\n/);
  const fm = {};
  const fmLine = {};
  let i = 0;
  if (lines[0] === '---') {
    let key = null;
    for (i = 1; i < lines.length && lines[i] !== '---'; i++) {
      const line = lines[i];
      const top = /^([A-Za-z_][\w-]*):\s*(.*)$/.exec(line);
      if (top) {
        key = top[1];
        fmLine[key] = i + 1;
        fm[key] = top[2].trim() ? scalar(top[2]) : {};
        continue;
      }
      const child = /^\s+([^\s:][^:]*?):\s*(.*)$/.exec(line);
      if (key && child && typeof fm[key] === 'object') fm[key][child[1].trim()] = scalar(child[2]);
    }
    i++;
  }
  const scenes = [];
  let scene = null;
  const ensure = () => {
    if (!scene) {
      scene = { id: `scene-${scenes.length + 1}`, title: '', line: i + 1, blocks: [] };
      scenes.push(scene);
    }
  };
  const casts = Object.keys(typeof fm.cast === 'object' ? fm.cast : {});
  let para = null;
  const images = [];
  const gens = []; // ::video{gen=…} blocks (s2v 0.18 core clip.ts genVideos: clip id <scene>.<n>, n counts gen videos)
  const flush = () => {
    if (para) {
      scene.blocks.push(para);
      para = null;
    }
  };
  for (; i < lines.length; i++) {
    const line = lines[i];
    const h = headingOf(line);
    if (h) {
      flush();
      scene = { id: h[2] || `scene-${scenes.length + 1}`, title: h[1].trim(), line: i + 1, blocks: [] };
      scenes.push(scene);
      continue;
    }
    // a container: 0-3 spaces, 3 or more colons; it closes at a line of at least as many colons (remark-directive)
    const open = /^ {0,3}(?::{3,})(\w+)(\{.*\})?\s*$/.exec(line);
    const colons = open ? /:+/.exec(line)[0].length : 0;
    if (open) {
      flush();
      ensure();
      const body = [];
      const start = i + 1;
      const closes = (l) => {
        const c = /^ {0,3}(:{3,})\s*$/.exec(l);
        return !!c && c[1].length >= colons;
      };
      for (i++; i < lines.length && !closes(lines[i]); i++) body.push(lines[i]);
      // s2v parse.ts: the markdown images of :::split (the picture side) and :::gallery are the block's images
      if (open[1] === 'split' || open[1] === 'gallery')
        body.forEach((b, k) => {
          for (const m of b.matchAll(/!\[[^\]]*\]\(([^)\s]+)/g)) images.push({ src: m[1], line: start + k, kind: 'image' });
        });
      scene.blocks.push({ kind: 'screen', type: open[1], text: body.join('\n').trim(), body, attrs: open[2] || '', line: start });
      continue;
    }
    // a top-level HTML comment (real s2v parse.ts drops it); a one-line comment still ends the paragraph above it
    // (CommonMark HTML block type 2 interrupts a paragraph), so the next text is another block
    if (/^ {0,3}<!--.*-->\s*$/.test(line)) {
      flush();
      continue;
    }
    // a comment over several lines is dropped whole (a `# ` inside it is no heading)
    if (/^ {0,3}<!--/.test(line)) {
      flush();
      for (i++; i < lines.length && !lines[i].includes('-->'); i++);
      continue;
    }
    // an underlined level-1 heading (setext) starts a scene with the paragraph above as its title (real s2v)
    if (/^ {0,3}=+\s*$/.test(line) && para) {
      const title = para.text.trim();
      para = null;
      scene = { id: `scene-${scenes.length + 1}`, title, line: i, blocks: [] };
      scenes.push(scene);
      continue;
    }
    // a leaf directive with its label, if any: ::title[공항 단어] is a visual, not narration (s2v parse.ts)
    const leaf = /^::(\w+)(\[[^\]]*\])?(\{.*\})?\s*$/.exec(line);
    if (leaf) {
      flush();
      ensure();
      if (STAGE_DIRECTIONS.includes(leaf[1])) {
        scene.blocks.push({ kind: 'stage', type: leaf[1], line: i + 1 }); // not a visual (s2v parse.ts)
        continue;
      }
      if (!VISUAL_LEAF.includes(leaf[1])) {
        scene.blocks.push({ kind: 'leaf-error', type: leaf[1], line: i + 1 }); // s2v drops it with an error
        continue;
      }
      // a directive attribute, quoted or not (remark): ::image{src="a.png"} · ::image{src=assets/a.png}
      const m = /(?:^\{|\s)src=(?:"([^"]+)"|'([^']+)'|([^\s}"']+))/.exec(leaf[3] || '');
      const src = m && [null, m[1] || m[2] || m[3]];
      // s2v's file kinds (inspect.ts): a video block, the thumbnail, else a picture
      const kind = leaf[1] === 'video' ? 'video' : leaf[1] === 'thumbnail' ? 'thumbnail' : 'image';
      if (src) images.push({ src: src[1], line: i + 1, kind });
      const label = leaf[2] ? leaf[2].slice(1, -1).trim() : '';
      const gattrs = leaf[1] === 'video' ? attrsOf(leaf[3] || '') : {};
      if (gattrs.gen !== undefined) {
        const gen = { sceneId: scene.id, clipId: `${scene.id}.${gens.filter((g) => g.sceneId === scene.id).length + 1}`,
          line: i + 1, attrs: gattrs };
        gens.push(gen);
        scene.blocks.push({ kind: 'leaf', type: 'video', label, attrs: leaf[3] || '', line: i + 1, gen });
        continue;
      }
      scene.blocks.push({ kind: 'leaf', type: leaf[1], label, attrs: leaf[3] || '', line: i + 1 });
      continue;
    }
    if (!line.trim()) {
      flush();
      continue;
    }
    if (/^\s*!\[[^\]]*\]\([^)]*\)\s*$/.test(line)) {
      // real s2v shows no markdown image on its own line: it is an error (use ::image{src=…}) — M1j §12.3
      flush();
      ensure();
      scene.blocks.push({ kind: 'image-line', line: i + 1 });
      continue;
    }
    for (const m of line.matchAll(/!\[[^\]]*\]\(([^)\s]+)/g)) images.push({ src: m[1], line: i + 1 });
    ensure();
    const sp = /^([a-z][\w-]*)(\{[^}]*\})?:\s+(.*)$/.exec(line);
    if (sp) {
      flush();
      para = { kind: 'paragraph', cast: sp[1], text: sp[3], line: i + 1, recorded: false };
    } else if (para) para.text += ` ${line.trim()}`;
    else para = { kind: 'paragraph', cast: casts[0] || 'narrator', text: line.trim(), line: i + 1, recorded: false };
    if (/:audio\{[^}]*src=/.test(line)) para.recorded = true;
  }
  flush();
  return { file, text, fm, fmLine, scenes, images, casts, gens };
}

// a directive's attributes, quoted or not, read left to right: {gen="a b" seconds=3 from=assets/a.png}
function attrsOf(text) {
  const o = {};
  const t = String(text).trim().replace(/^\{/, '').replace(/\}$/, '');
  const re = /\s*([\w-]+)=(?:"([^"]*)"|'([^']*)'|([^\s"']+))/y;
  let m;
  while ((m = re.exec(t))) o[m[1]] = m[2] !== undefined ? m[2] : m[3] !== undefined ? m[3] : m[4];
  return o;
}

// inline HTML tags and emphasis marks are not text (remark: their text is)
const unmark = (t) =>
  t
    .replace(/<\/?[A-Za-z][^<>]*>/g, '')
    .replace(/(\*\*|__)(?=\S)(.+?)(?<=\S)\1/g, '$2')
    .replace(/\*(?=\S)(.+?)(?<=\S)\*/g, '$1');

// an ATX level-1 heading as real s2v reads it: 0-3 spaces, `#` then a space or tab; CommonMark's closing #s are
// dropped first (only at the line's end), then `{#id}`; backslash escapes and inline marks are text
function headingOf(line) {
  const m = /^ {0,3}#(?:[ \t]+(.*))?$/.exec(line);
  if (!m) return null;
  let t = (m[1] || '').replace(/[ \t]+#+[ \t]*$/, '').replace(/^#+[ \t]*$/, '').trim();
  const id = /\s*\{#([\w-]+)\}\s*$/.exec(t);
  if (id) t = t.slice(0, id.index);
  t = unmark(t.replace(/\\([!-/:-@[-`{-~])/g, '$1')).trim();
  return [line, t, id ? id[1] : undefined];
}

const plain = (t) =>
  unmark(t)
    .replace(/:\w+\{[^}]*\}/g, '')
    .replace(/\s+/g, ' ')
    .trim();

// markdown inline marks dropped (real s2v's text() of a piece of screen text)
const inline = (t) =>
  t
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/(\*\*|__|\*|_|`)/g, '')
    .trim();

const attrOf = (attrs, name) => {
  const m = new RegExp(`(?:^\\{|\\s)${name}=(?:"([^"]*)"|'([^']*)'|([^\\s}"']+))`).exec(attrs || '');
  return m ? m[1] ?? m[2] ?? m[3] : undefined;
};

// the markdown blocks of a card body as real s2v lists them: {kind: p | h | li, text}
function mdBlocks(lines) {
  const out = [];
  let para = null;
  const end = () => {
    if (para) out.push({ kind: 'p', text: para.join('\n') });
    para = null;
  };
  for (const raw of lines) {
    const l = raw.trim();
    if (!l) {
      end();
      continue;
    }
    if (/^!\[[^\]]*\]\([^)]*\)$/.test(l)) {
      end();
      continue;
    }
    const h = /^#{1,6}\s+(.*)$/.exec(l);
    const li = /^(?:[-*+]|\d{1,9}[.)])\s+(.*)$/.exec(l);
    if (h || li) {
      end();
      out.push({ kind: h ? 'h' : 'li', text: inline((h || li)[1]) });
      continue;
    }
    (para = para || []).push(inline(l));
  }
  end();
  return out;
}

// one entry per piece of a text card, as real inspect's visualScreenText: [{attr, text}]
function cardText(b) {
  const lines = b.body || [];
  const rows = () =>
    lines
      .filter((l) => /^\s*\|/.test(l) && !/^\s*\|?\s*:?-{2,}/.test(l))
      .map((l) =>
        l
          .trim()
          .replace(/^\|/, '')
          .replace(/\|$/, '')
          .split('|')
          .map((c) => inline(c)),
      );
  const out = [];
  const push = (attr, text) => out.push({ attr, text });
  switch (b.type) {
    case 'quote': {
      const items = [];
      let cur = [];
      for (const l of lines) {
        if (l.trim()) cur.push(l.trim());
        else if (cur.length) items.push(cur.join('\n')), (cur = []);
      }
      if (cur.length) items.push(cur.join('\n'));
      items.forEach((t) => push('text', t));
      const by = attrOf(b.attrs, 'by');
      if (by) push('by', by);
      break;
    }
    case 'table':
    case 'chart':
      rows().forEach((r) => r.forEach((c) => push('cell', c)));
      if (b.type === 'chart' && attrOf(b.attrs, 'unit')) push('unit', attrOf(b.attrs, 'unit'));
      break;
    case 'bullets':
      for (const l of lines) {
        const m = /^\s*[-*+]\s*(.*)$/.exec(l);
        if (m && inline(m[1])) push('item', inline(m[1])); // an empty item is no item (real s2v)
      }
      break;
    case 'compare':
      for (const l of lines) {
        const t = /^\s*#{1,6}\s+(.*)$/.exec(l);
        const it = /^\s*[-*+]\s+(.*)$/.exec(l);
        if (t) push('title', inline(t[1]));
        else if (it) push('item', inline(it[1]));
      }
      break;
    case 'gallery':
    case 'split':
    case 'markdown':
      mdBlocks(lines).forEach((x) => push(x.kind, x.text));
      for (const l of lines)
        for (const m of l.matchAll(/!\[([^\]]+)\]\([^)]*\)/g)) if (b.type !== 'markdown') push('caption', m[1]);
      break;
    default:
      if (b.text) push('body', b.text);
  }
  return out;
}

function sentencesOf(script) {
  const out = [];
  for (const s of script.scenes)
    s.blocks.forEach((b, bi) => {
      if (b.kind !== 'paragraph') return;
      plain(b.text)
        .split(/(?<=[.!?。？！])\s+/)
        .filter((x) => x)
        .forEach((t, si) => out.push({ id: `${s.id}:${bi}:${si}`, cast: b.cast, text: t, recorded: b.recorded, line: b.line }));
    });
  return out;
}

const castSpec = (script, c) => (script.fm.cast && typeof script.fm.cast === 'object' ? script.fm.cast[c] : null) || {};

function applyPronounce(script, text) {
  let t = text;
  const p = script.fm.pronounce && typeof script.fm.pronounce === 'object' ? script.fm.pronounce : {};
  for (const k of Object.keys(p).sort((a, b) => b.length - a.length)) t = t.split(k).join(String(p[k]));
  return t;
}

function lockKey(script, s) {
  const c = castSpec(script, s.cast);
  return hashOf({
    voice: c.voice || null,
    style: c.style || null,
    lang: script.fm.lang,
    text: applyPronounce(script, s.text),
    pacing: script.fm.pacing || null,
  }).slice(0, 16);
}

const lockDirOf = (script) => path.join(path.dirname(script.file), 'audio', String(script.fm.lang));
function readManifest(script) {
  try {
    return JSON.parse(fs.readFileSync(path.join(lockDirOf(script), 'manifest.json'), 'utf8'));
  } catch {
    return { version: 1, entries: {} };
  }
}

function lockOf(script, s, manifest) {
  const e = manifest.entries[lockKey(script, s)];
  if (!e) return null;
  const wav = path.join(lockDirOf(script), e.src);
  return fs.existsSync(wav) ? { e, wav } : null;
}

// ---------- lint ----------
function outputsOf(script) {
  return typeof script.fm.outputs === 'object' && script.fm.outputs ? script.fm.outputs : {};
}

// The scenes of one output: its `scenes: [id, …]` when it lists them (s2v stage.ts selectScenes). The fake does not
// model a paragraph's `:only`, so every paragraph of a listed scene counts.
function outputScenes(script, name) {
  const o = outputsOf(script)[name];
  const wanted = o && typeof o === 'object' && Array.isArray(o.scenes) ? o.scenes : null;
  return script.scenes.filter((s) => !wanted || wanted.includes(s.id));
}

function estimate(script, manifest) {
  const cps = Number(SCENARIO.chars_per_sec || 7);
  let total = 0;
  for (const s of sentencesOf(script)) {
    const l = lockOf(script, s, manifest);
    total += l ? Number(l.e.duration) : plain(s.text).length / cps;
  }
  return total;
}

const fmt = (sec) => {
  const s = Math.round(sec);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};

// the frontmatter keys real s2v knows (core/schema.ts frontmatterSchema); another key is an error — M1j §12.3
const KNOWN_KEYS = ['title', 'lang', 'cast', 'outputs', 'pronounce', 'pacing', 'seed', 'targetDuration', 'subtitleStyle',
  'bgm', 'theme', 'logo', 'sfx', 'transition', 'translationOf', 'allowDrift', 'acting'];

// ---------- no-visual (s2v core lint-visual.ts) ----------

// Whether every cast member who speaks has character art: the presenter is then the picture of every scene. Real s2v
// also counts the members who only react (:react{…}); the fake ignores :react and takes the paragraph casts only.
function characterMode(script, scenes) {
  const cast = [...new Set(scenes.flatMap((s) => s.blocks.filter((b) => b.kind === 'paragraph').map((b) => b.cast)))];
  return cast.length > 0 && cast.every((k) => !!castSpec(script, k).character);
}

// The scene's first visual other than ::thumbnail decides: none, or a ::title without a label, is the bare background.
function sceneHasVisual(scene, character) {
  if (character) return true;
  const first = scene.blocks.find((b) => (b.kind === 'leaf' || b.kind === 'screen') && b.type !== 'thumbnail');
  return !!first && !(first.kind === 'leaf' && first.type === 'title' && !first.label);
}

// Per output (its scenes, with its own character mode), each scene with narration that shows only the background.
function lintVisuals(script) {
  const d = [];
  for (const name of Object.keys(outputsOf(script))) {
    const scenes = outputScenes(script, name);
    const character = characterMode(script, scenes);
    for (const s of scenes) {
      if (!s.blocks.some((b) => b.kind === 'paragraph') || sceneHasVisual(s, character)) continue;
      d.push({
        severity: 'warning',
        code: 'no-visual',
        message: `output "${name}" scene ${s.id}: no visual — the frame shows only the background; add ::title[…], a text card (:::bullets/:::quote/…) or an image`,
        line: s.line,
      });
    }
  }
  return d;
}

function diagnostics(script) {
  const d = [];
  const dir = path.dirname(script.file);
  for (const k of Object.keys(script.fm))
    if (!KNOWN_KEYS.includes(k))
      d.push({ severity: 'error', code: 'frontmatter', message: `frontmatter key "${k}" is not part of the script format` });
  for (const s of script.scenes)
    for (const b of s.blocks)
      if (b.kind === 'image-line')
        d.push({ severity: 'error', code: 'image-line', message: 'an image on its own line is not shown; use ::image{src=…}', line: b.line });
      else if (b.kind === 'leaf-error')
        d.push({ severity: 'error', code: 'container-required', message: `"${b.type}" needs a container (:::${b.type} ... :::)`, line: b.line });
  if (!script.fm.lang) d.push({ severity: 'error', code: 'lang', message: 'frontmatter has no lang' });
  if (Object.keys(outputsOf(script)).length === 0)
    d.push({ severity: 'error', code: 'outputs', message: 'frontmatter has no outputs' });
  for (const im of script.images)
    if (!fs.existsSync(path.resolve(dir, im.src)))
      d.push({ severity: 'error', code: 'asset-missing', message: `${im.src} does not exist`, line: im.line });
  for (const s of script.scenes)
    for (const b of s.blocks)
      if (b.kind === 'paragraph' && script.casts.length > 0 && !script.casts.includes(b.cast))
        d.push({ severity: 'error', code: 'cast', message: `unknown cast "${b.cast}"`, line: b.line });
  const secs = estimate(script, readManifest(script));
  for (const [name, o] of Object.entries(outputsOf(script))) {
    const max = typeof o === 'object' ? o.maxDuration : undefined;
    if (typeof max === 'number' && secs > max)
      d.push({ severity: 'warning', code: 'max-duration', message: `"${name}" is ${fmt(secs)} (estimated), over its maxDuration ${fmt(max)}` });
  }
  const target = script.fm.targetDuration;
  if (typeof target === 'number' && Object.keys(outputsOf(script)).length > 0) {
    const diff = (secs - target) / target;
    if (Math.abs(diff) > 0.15)
      d.push({
        severity: 'warning',
        code: 'target-duration',
        message: `"${Object.keys(outputsOf(script))[0]}" is ${fmt(secs)} (estimated), ${diff > 0 ? '+' : ''}${Math.round(diff * 100)}% from targetDuration ${fmt(target)} (tolerance ±15%)`,
      });
  }
  d.push(...lintVisuals(script));
  d.push(...clipDiagnostics(script));
  for (const x of (SCENARIO.lint && SCENARIO.lint.errors) || []) d.push({ severity: 'error', ...x });
  for (const x of (SCENARIO.lint && SCENARIO.lint.warnings) || []) d.push({ severity: 'warning', ...x });
  for (const x of (SCENARIO.lint && SCENARIO.lint.infos) || []) d.push({ severity: 'info', ...x });
  return d;
}

function load(file, keepGoing) {
  if (!fs.existsSync(file) || !fs.statSync(file).isFile()) {
    err(`${file}: no such file`);
    process.exit(1);
  }
  const script = parseScript(file);
  const d = diagnostics(script);
  for (const x of d) err(`${file}${x.line ? `:${x.line}` : ''} ${x.severity} [${x.code}] ${x.message}`);
  if (!keepGoing && d.some((x) => x.severity === 'error')) process.exit(1);
  return { script, diags: d };
}

// ---------- version ----------
function versionInfo() {
  const base = { version: '0.18.0', code: 'fakec0de0001', commit: 'f'.repeat(40), dirty: false, stale_build: false, stale_packages: [] };
  const v = { ...base, ...(SCENARIO.version || {}) };
  if (!('id' in (SCENARIO.version || {}))) v.id = `${v.version}+${v.code}`;
  return v;
}

// ---------- inspect ----------
function inspect(script, shownPath) {
  const dir = path.dirname(script.file);
  const files = new Map();
  const ref = (p, kind) => {
    const abs = path.resolve(dir, p);
    const rel = path.relative(dir, abs).split(path.sep).join('/');
    const sha = fileSha(abs);
    const f = files.get(rel);
    if (f) {
      if (!f.kind.split(',').includes(kind)) f.kind = [...f.kind.split(','), kind].sort().join(',');
    } else files.set(rel, { path: rel, sha256: sha, kind });
    return sha ? `${rel}@${sha}` : `missing:${rel}`;
  };
  const groups = { content: [], voice: [], presentation: [] };
  const put = (kinds, value) => {
    for (const k of kinds) if (groups[k]) groups[k].push(value);
  };
  const fmTable = TABLE.frontmatter;
  for (const [k, v] of Object.entries(script.fm)) {
    const kinds = fmTable[k];
    if (!kinds) continue; // a key the table does not know: no hash (s2v reports unknown keys in lint)
    let value = v;
    if (k === 'outputs' && typeof v === 'object') {
      value = {};
      for (const [n, o] of Object.entries(v)) {
        const copy = typeof o === 'object' ? { ...o } : o;
        for (const ig of TABLE.output_attrs_ignored) if (copy && typeof copy === 'object') delete copy[ig];
        value[n] = copy;
      }
    }
    // real s2v takes `logo: path` as { src: path } too (core/schema.ts logoOf)
    if (k === 'logo' && typeof v === 'string' && v) value = { src: ref(v, 'logo') };
    if (k === 'logo' && typeof v === 'object' && v.src) value = { ...v, src: ref(v.src, 'logo') };
    if (k === 'subtitleStyle' && typeof v === 'object' && v.font) value = { ...v, font: ref(v.font, 'font') };
    if (k === 'bgm' && typeof v === 'object' && v.src) value = { ...v, src: ref(v.src, 'bgm') };
    put(kinds, { [k]: value });
  }
  // screen_text as real inspect lists it (inspect.ts contentOf): the frontmatter title, the speaking casts' names,
  // then per scene its title (`heading`), one `paragraph` entry per narration sentence and one entry per piece of
  // a visual — {scene, block, directive, attr, text}
  const screen = [];
  if (script.fm.title !== undefined && script.fm.title !== '')
    screen.push({ scene: '', directive: 'frontmatter', attr: 'title', text: String(script.fm.title) });
  const speaking = new Set(sentencesOf(script).map((x) => x.cast));
  for (const c of Object.keys(typeof script.fm.cast === 'object' ? script.fm.cast : {}).filter((k) => speaking.has(k)))
    screen.push({ scene: '', directive: 'speaker', attr: c, text: String(castSpec(script, c).name || c) });
  const credit = typeof script.fm.bgm === 'object' ? script.fm.bgm.credit : undefined;
  if (credit) screen.push({ scene: '', directive: 'description', attr: 'bgm.credit', text: String(credit) });
  for (const s of script.scenes) {
    put(TABLE.body.scene_title, { scene: s.id, title: s.title });
    if (s.title) screen.push({ scene: s.id, directive: 'heading', attr: 'title', text: s.title });
    s.blocks.forEach((b, bi) => {
      if (b.kind === 'paragraph') {
        put(TABLE.body.paragraph, { scene: s.id, block: bi, cast: b.cast, text: b.text });
        plain(b.text)
          .split(/(?<=[.!?。？！])\s+/)
          .filter((x) => x)
          .forEach((t) => screen.push({ scene: s.id, block: bi, directive: 'paragraph', attr: b.cast, text: t }));
      }
      if (b.kind === 'screen') {
        put(TABLE.body.screen, { scene: s.id, block: bi, type: b.type, text: b.text });
        for (const x of cardText(b)) screen.push({ scene: s.id, block: bi, directive: b.type, attr: x.attr, text: x.text });
      }
      if (b.kind === 'leaf') {
        // a visual block is content (s2v inspect.ts): adding one changes content and presentation, its label content
        put(TABLE.body.visual_block, { scene: s.id, block: bi, visual: b.type });
        if (b.label) {
          put(TABLE.body.visual_label, { scene: s.id, block: bi, label: b.label });
          // the label is on-screen text, as real inspect lists it (directive · attr)
          screen.push({ scene: s.id, block: bi, directive: b.type, attr: 'label', text: b.label });
        }
      }
    });
  }
  for (const im of script.images) put(TABLE.body.image, { image: ref(im.src, im.kind || 'image') });
  const reasons = {};
  const sents = sentencesOf(script);
  const used = [...new Set(sents.map((s) => s.cast))].sort();
  const voiceValue = used.map((c) => ({ cast: c, voice: castSpec(script, c).voice || null, style: castSpec(script, c).style || null }));
  let voice = hashOf({ casts: voiceValue, rest: groups.voice });
  if (used.some((c) => !castSpec(script, c).voice)) {
    voice = null;
    reasons.voice = [`cast without a voice: ${used.filter((c) => !castSpec(script, c).voice).join(', ')}`];
  }
  let audio = null;
  const manifest = readManifest(script);
  const missing = [];
  const pairs = [];
  for (const s of sents) {
    if (s.recorded) continue;
    const l = lockOf(script, s, manifest);
    if (!l) missing.push(s.id);
    else pairs.push([lockKey(script, s), sha256(fs.readFileSync(l.wav)), l.e.duration]);
  }
  if (missing.length) reasons.audio = [`${missing.length} sentence(s) not synthesized: ${missing.slice(0, 5).join(', ')}`];
  else if (voice !== null) audio = hashOf(pairs.sort());
  if (voice === null) reasons.audio = reasons.voice;
  const presentation = {};
  const outputs = [];
  for (const [name, o] of Object.entries(outputsOf(script))) {
    const attrs = typeof o === 'object' ? o : {};
    const gone = [...files.values()].filter((f) => f.sha256 === null).map((f) => f.path);
    const own = typeof o === 'object' ? { ...o } : o; // the output's own attributes, not the whole outputs map
    for (const ig of TABLE.output_attrs_ignored) if (own && typeof own === 'object') delete own[ig];
    const clipsShown = clipPresentation(script, name, ref); // only scripts with generated videos change
    const pres = { output: name, attrs: own, groups: groups.presentation };
    if (clipsShown.length) pres.clips = clipsShown;
    const goneNow = [...files.values()].filter((f) => f.sha256 === null).map((f) => f.path);
    presentation[name] = goneNow.length ? null : hashOf(pres);
    if (goneNow.length && !gone.length) reasons[`presentation.${name}`] = [`missing file(s): ${goneNow.join(', ')}`];
    if (gone.length) reasons[`presentation.${name}`] = [`missing file(s): ${gone.join(', ')}`];
    outputs.push({
      name,
      aspect: attrs.aspect || '16:9',
      layout: attrs.layout || 'presenter', // s2v's default layout (core/schema.ts)
      thumbnail: (attrs.aspect || '16:9') === '16:9',
      chapters: script.scenes.length > 1,
      scenes: outputScenes(script, name).map((s) => s.id),
      framing: {},
    });
  }
  const engine = {
    tts: 'fake-tts-1',
    templates: 'fake-templates-1',
    defaults_voice: 'fake-defaults-voice-1',
    composer: 'fake-composer-1',
    renderer: 'fake-renderer-1',
    ffmpeg: 'fake-ffmpeg-1',
    defaults_presentation: 'fake-defaults-presentation-1',
    ...(SCENARIO.engine || {}),
  };
  const v = versionInfo();
  return {
    s2v_version: v.id,
    stale_build: v.stale_build,
    hash_version: 1,
    script: shownPath,
    lang: script.fm.lang,
    hashes: {
      content: hashOf(groups.content),
      voice,
      audio,
      presentation_by_output: presentation,
      engine: Object.fromEntries(Object.entries(engine).map(([k, x]) => [k, hashOf({ v: x })])),
    },
    reasons,
    engine,
    outputs,
    scenes: script.scenes.map((s) => ({ id: s.id, title: s.title })),
    screen_text: screen,
    voices: used.map((c) => ({ cast: c, voice: castSpec(script, c).voice || null, engine: 'qwen', lang: script.fm.lang })),
    characters: [],
    faces: [],
    clips: clipEntries(script),
    files: [...files.values()].sort((a, b) => (a.path < b.path ? -1 : 1)),
  };
}

// ---------- sentences ----------
function report(script) {
  const manifest = readManifest(script);
  return sentencesOf(script).map((s) => {
    const key = s.recorded ? null : lockKey(script, s);
    const l = s.recorded ? null : lockOf(script, s, manifest);
    return {
      ...UNKNOWN,
      id: s.id,
      cast: s.cast,
      text: s.text,
      recorded: s.recorded,
      lockKey: key,
      pickKey: key ? `${key}:pick` : null,
      acting: null,
      pick: null,
      lock: l
        ? {
            attempt: l.e.attempt,
            wavSha256: sha256(fs.readFileSync(l.wav)),
            asr: l.e.asr,
            cer: l.e.asr ? l.e.cer : null,
            heard: l.e.asr ? l.e.heard : '',
            checks: l.e.checks || [],
          }
        : null,
      error: null,
    };
  });
}

// ---------- tts ----------
function wavBytes(seed, seconds) {
  const rate = 8000;
  const n = Math.max(8, Math.round(rate * Math.min(seconds, 0.05)));
  const data = Buffer.alloc(n * 2);
  const h = crypto.createHash('sha256').update(seed).digest();
  for (let i = 0; i < n; i++) data.writeInt16LE(h[i % h.length] * 8 - 1024, i * 2);
  const head = Buffer.alloc(44);
  head.write('RIFF', 0);
  head.writeUInt32LE(36 + data.length, 4);
  head.write('WAVE', 8);
  head.write('fmt ', 12);
  head.writeUInt32LE(16, 16);
  head.writeUInt16LE(1, 20);
  head.writeUInt16LE(1, 22);
  head.writeUInt32LE(rate, 24);
  head.writeUInt32LE(rate * 2, 28);
  head.writeUInt16LE(2, 32);
  head.writeUInt16LE(16, 34);
  head.write('data', 36);
  head.writeUInt32LE(data.length, 40);
  return Buffer.concat([head, data]);
}

function repoRootOf(dir) {
  let d = dir;
  for (;;) {
    if (fs.existsSync(path.join(d, '.git'))) return d;
    const up = path.dirname(d);
    if (up === d) return dir;
    d = up;
  }
}

function baseVoices(script) {
  // the outermost existing voices/ between the script and the repository root (else <root>/voices, as s2v does)
  const dir = path.dirname(script.file);
  const root = repoRootOf(dir);
  let found = null;
  let d = dir;
  for (;;) {
    const v = path.join(d, 'voices');
    if (fs.existsSync(v) && fs.statSync(v).isDirectory()) found = v;
    if (d === root) break;
    const up = path.dirname(d);
    if (up === d) break;
    d = up;
  }
  const where = found || path.join(root, 'voices');
  for (const c of [...new Set(sentencesOf(script).map((s) => s.cast))]) {
    const voice = String(castSpec(script, c).voice || '');
    if (!voice.startsWith('qwen:')) continue;
    const name = voice.slice('qwen:'.length);
    const base = path.join(where, '_qwen', name, `${script.fm.lang}-${hashOf({ voice, lang: script.fm.lang }).slice(0, 8)}`);
    if (fs.existsSync(`${base}.json`)) continue;
    fs.mkdirSync(path.dirname(base), { recursive: true });
    fs.writeFileSync(`${base}.wav`, wavBytes(`${voice}:${script.fm.lang}`, 0.05));
    fs.writeFileSync(`${base}.json`, `${JSON.stringify({ voice, lang: script.fm.lang, sentences: 4, seeds: 5 }, null, 2)}\n`);
  }
}

function retried(id, specs) {
  return (specs || []).some((r) => id === r || id.startsWith(`${r}:`));
}

function tts(script, values) {
  const t = SCENARIO.tts || {};
  err(`tts: ${sentencesOf(script).length} sentence(s) to check`);
  if (t.busy) {
    err('tts: loading the plan');
    err(`busy (${t.busy}): the machine lock is held by another s2v (pid 4242, tts)`);
    err('  see: s2v services status');
    process.exit(73);
  }
  baseVoices(script);
  const dir = lockDirOf(script);
  fs.mkdirSync(dir, { recursive: true });
  const manifest = readManifest(script);
  let synthesized = 0;
  let reused = 0;
  const cps = Number(SCENARIO.chars_per_sec || 7);
  const per = SCENARIO.sentences || {};
  let n = 0;
  for (const s of sentencesOf(script)) {
    if (s.recorded) continue;
    const key = lockKey(script, s);
    const have = lockOf(script, s, manifest);
    if (have && !retried(s.id, values.retry)) {
      reused++;
      continue;
    }
    if (t.signal && n >= (t.signal_after || 0)) {
      fs.writeFileSync(path.join(dir, 'manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`);
      err(`tts: stopped by signal ${t.signal}`);
      process.exit(128 + Number(t.signal));
    }
    const conf = per[s.id] || {};
    const tried = (have ? have.e.tried || have.e.attempt : 0) + 1;
    if (have && conf.keep) {
      // s2v made another take but kept the old one (it was not better): only `tried` grows
      manifest.entries[key] = { ...have.e, tried };
      synthesized++;
      n++;
      continue;
    }
    const attempt = have ? have.e.attempt + 1 : 1;
    const pick = (arr, dflt) => (Array.isArray(arr) ? arr[Math.min(attempt - 1, arr.length - 1)] : dflt);
    const asr = values['no-asr'] ? false : pick(conf.asr, true);
    const src = `${key}.${attempt}.wav`;
    const duration = Math.round((plain(s.text).length / cps) * 1000) / 1000;
    fs.writeFileSync(path.join(dir, src), wavBytes(`${key}:${attempt}`, duration));
    manifest.entries[key] = {
      src,
      attempt,
      duration,
      words: [],
      asr,
      cer: asr ? pick(conf.cer, 0) : null,
      heard: asr ? pick(conf.heard, s.text) : '',
      checks: pick(conf.checks, []),
      tried,
    };
    synthesized++;
    n++;
  }
  const tmp = path.join(dir, `manifest.json.tmp.${process.pid}`);
  fs.writeFileSync(tmp, `${JSON.stringify(manifest, null, 2)}\n`);
  fs.renameSync(tmp, path.join(dir, 'manifest.json'));
  err(`synthesized ${synthesized}, reused ${reused} in 0.0s → ${path.join(dir, 'manifest.json')}`);
}

// ---------- snapshot / render ----------
function outputOf(script, name) {
  const outs = outputsOf(script);
  const n = name || Object.keys(outs)[0];
  if (!n || !(n in outs)) throw new UsageError(`unknown output "${name}" (the script has: ${Object.keys(outs).join(', ')})`);
  const o = typeof outs[n] === 'object' ? outs[n] : {};
  return { name: n, aspect: o.aspect || '16:9' };
}

function frozenProblem(script) {
  const manifest = readManifest(script);
  const missing = sentencesOf(script).filter((s) => !s.recorded && !lockOf(script, s, manifest));
  return missing.length ? `--frozen-audio: ${missing.length} sentence(s) are not in the audio lock (run tts first)` : null;
}

const outDirOf = (script, flag) => (flag !== undefined ? path.resolve(flag) : path.join(FAKE_ROOT, 'out', path.basename(path.dirname(script.file))));

function snapshot(script, values) {
  if (values['out-dir'] === undefined) throw new UsageError('the fake s2v writes only with --out-dir (never into its own folder)');
  const o = outputOf(script, values.output);
  const outDir = outDirOf(script, values['out-dir']);
  const lang = script.fm.lang;
  const sheet = path.join(outDir, `${o.name}.${lang}.snapshot.png`);
  const frames = path.join(outDir, `${o.name}.${lang}.frames`);
  fs.rmSync(sheet, { force: true });
  fs.rmSync(frames, { recursive: true, force: true });
  if (!values['frozen-audio']) {
    err('fake s2v: a snapshot without --frozen-audio would synthesize (not faked)');
    process.exit(1);
  }
  const fp = frozenProblem(script);
  if (fp) {
    err(fp);
    process.exit(1);
  }
  fs.mkdirSync(outDir, { recursive: true });
  if (values.frames) {
    const tmp = path.join(outDir, `${o.name}.${lang}.frames.tmp`);
    fs.rmSync(tmp, { recursive: true, force: true });
    fs.mkdirSync(tmp, { recursive: true });
    if (SCENARIO.snapshot && SCENARIO.snapshot.interrupt) {
      fs.writeFileSync(path.join(tmp, '000-partial.png'), Buffer.from('partial'));
      err('snapshot: stopped by signal 2');
      process.exit(130);
    }
    let start = 0;
    const scenes = script.scenes.map((s, k) => {
      const file = `${String(k).padStart(3, '0')}-${s.id}-20.png`;
      fs.writeFileSync(path.join(tmp, file), pngBytes(`${script.text}:${o.name}:${s.id}`));
      const r = { id: s.id, title: s.title, startFrame: start, frames: [{ file, frame: 20, seconds: Math.round(((start + 20) / 30) * 1000) / 1000, reasons: ['scene start'] }] };
      start += 90;
      return r;
    });
    const index = {
      output: o.name,
      lang,
      draft: false,
      fps: 30,
      s2v_version: versionInfo().id,
      script_sha256: sha256(fs.readFileSync(script.file)),
      scale: 1,
      scenes,
      ...UNKNOWN,
    };
    fs.writeFileSync(path.join(tmp, 'index.json'), `${JSON.stringify(index, null, 2)}\n`);
    fs.renameSync(tmp, frames);
  }
  fs.writeFileSync(sheet, pngBytes(`${script.text}:${o.name}:sheet`));
  err(`→ ${sheet}`);
}

function pngBytes(seed) {
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.from(sha256(seed))]);
}

function render(script, values) {
  if (values['out-dir'] === undefined) throw new UsageError('the fake s2v writes only with --out-dir (never into its own folder)');
  if (values.watermark !== undefined && values.watermark !== 'proxy')
    throw new UsageError(`--watermark takes only proxy, not "${values.watermark}"`);
  const o = outputOf(script, values.output);
  const proxy = values.watermark === 'proxy';
  const r = SCENARIO.render || {};
  if (!values['frozen-audio']) {
    err('fake s2v: a render without --frozen-audio would synthesize (not faked)');
    process.exit(1);
  }
  const fp = frozenProblem(script);
  if (fp) {
    err(fp);
    process.exit(1);
  }
  const lang = script.fm.lang;
  const outDir = outDirOf(script, values['out-dir']);
  fs.mkdirSync(outDir, { recursive: true });
  const base = path.join(outDir, `${o.name}.${lang}${proxy ? '.proxy' : ''}`);
  err(`tts: synthesized 0, reused ${sentencesOf(script).length}`);
  const manifest = readManifest(script);
  const seed = `${sha256(fs.readFileSync(script.file))}:${o.name}:${proxy}:${hashOf(manifest)}`;
  const tmp = `${base}.tmp.${process.pid}.mp4`;
  fs.writeFileSync(tmp, Buffer.concat([Buffer.from('FAKEMP4'), Buffer.from(sha256(seed))]));
  if (r.tmp_leftover) fs.copyFileSync(tmp, `${base}.tmp.1.mp4`);
  fs.renameSync(tmp, `${base}.mp4`);
  const frames = Math.max(1, script.scenes.length) * 90;
  if (r.check_failed) err(`CHECK FAILED: ${frames - 3}/${frames} frames, video ${(frames / 30).toFixed(3)}s, audio ${(frames / 30 + 0.2).toFixed(3)}s`);
  else if (!r.no_ok_line) err(`ok: ${frames}/${frames} frames, video ${(frames / 30).toFixed(3)}s, audio ${(frames / 30).toFixed(3)}s`);
  err(`→ ${base}.mp4 (0.1s)`);
  for (const [ext, body] of [
    ['srt', `1\n00:00:00,000 --> 00:00:01,000\n${script.fm.title || ''}\n`],
    ['vtt', 'WEBVTT\n'],
    ['description.md', `${script.fm.title || ''}\n`],
  ]) {
    fs.writeFileSync(`${base}.${ext}`, body);
    err(`→ ${base}.${ext}`);
  }
  const chapters = `${base}.chapters.txt`;
  if (o.aspect === '16:9' && script.scenes.length > 1) {
    fs.writeFileSync(chapters, script.scenes.map((s, k) => `${fmt(k * 3)} ${s.title}`).join('\n') + '\n');
    err(`→ ${chapters}`);
  } else fs.rmSync(chapters, { force: true }); // not last run's (S2)
  const thumb = `${base}.thumbnail.png`;
  if (o.aspect === '16:9') {
    fs.writeFileSync(thumb, pngBytes(`${seed}:thumb`));
    err(`→ ${thumb}`);
  } else fs.rmSync(thumb, { force: true });
  if (r.check_failed) process.exit(1);
  if (r.exit_after_write) process.exit(Number(r.exit_after_write));
}

// ---------- capture (no network, no browser) ----------
// SCENARIO.capture = { "<url>": result | [result per attempt], "*": the default }; a result is
// { url (the final address), status, title, lang, idle, text: [{kind, text, ruby}], images: [{src, kind, alt, inCapture,
// bytes (the file's text; or hex: the bytes in hex; written to --assets-dir as <sha>.<ext>), ext}], opaque, notShown,
// blocked: [{url, reason}],
// websockets, contentHash (null allowed; absent: computed), exit, signal, stderr, png_hex (the picture's bytes in hex) }.
// Unknown result keys are ignored. A 67-byte PNG (1×1, grey) is the picture unless png_hex is given.
const TINY_PNG = Buffer.from(
  '89504e470d0a1a0a0000000d4948445200000001000000010800000000' + '3a7e9b550000000a4944415478da6368000000820081da45083b0000000049454e44ae426082',
  'hex',
);
const IP_HOST = /^(\d{1,3}(\.\d{1,3}){3}|\[.*\])$/;

function writeAtomicFile(file, data) {
  const tmp = `${file}.tmp.${process.pid}`;
  fs.writeFileSync(tmp, data);
  fs.renameSync(tmp, file);
}

function captureAttempt(url) {
  const all = SCENARIO.capture || {};
  let r = url in all ? all[url] : all['*'];
  if (Array.isArray(r)) {
    let n = 0;
    try {
      const log = SCENARIO.log || path.join(path.dirname(SCENARIO_FILE), 'calls.log');
      for (const line of fs.readFileSync(log, 'utf8').split('\n'))
        if (line && JSON.parse(line).argv[0] === 'capture' && JSON.parse(line).argv[1] === url) n++;
    } catch {
      n = 1;
    }
    r = r[Math.min(n, r.length) - 1];
  }
  return r || {};
}

function capture(positionals, values) {
  const input = positionals[0];
  if (!input || positionals.length !== 1) throw new UsageError('s2v capture: which URL?');
  let url;
  try {
    url = new URL(input);
  } catch {
    throw new UsageError(`not a URL: ${input}`);
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') throw new UsageError(`capture takes http or https URLs, not ${url.protocol}`);
  if (url.username || url.password) throw new UsageError('the URL may not carry a user or password');
  if (IP_HOST.test(url.hostname)) throw new UsageError(`the URL must name a host, not an IP address (${url.hostname})`);
  if (!values.out) throw new UsageError('s2v capture: --out <png> is required');
  for (const f of ['width', 'height', 'timeout'])
    if (values[f] !== undefined && !/^\d+$/.test(values[f])) throw new UsageError(`--${f} must be a whole number`);
  if (values.selector === '') throw new UsageError('--selector is empty');
  const r = captureAttempt(input);
  const out = path.resolve(values.out);
  const text = values.text === undefined ? undefined : path.resolve(values.text);
  for (const f of [out, text]) if (f) fs.rmSync(f, { force: true });
  if (r.signal) process.kill(process.pid, r.signal);
  const images = [];
  for (const im of r.images || []) {
    const bytes = im.hex !== undefined ? Buffer.from(String(im.hex), 'hex') : im.bytes === undefined ? null : Buffer.from(String(im.bytes));
    const sha = bytes ? sha256(bytes) : null;
    if (bytes && values['assets-dir']) {
      fs.mkdirSync(values['assets-dir'], { recursive: true });
      fs.writeFileSync(path.join(values['assets-dir'], `${sha}.${im.ext || 'png'}`), bytes);
    }
    images.push({ src: im.src || '', kind: im.kind || 'img', bbox: im.bbox || [0, 0, 10, 10], alt: im.alt || '', inCapture: im.inCapture !== false, sha256: sha });
  }
  const json = {
    url: r.url || url.href,
    status: r.status === undefined ? 200 : r.status,
    title: r.title || '',
    lang: r.lang || '',
    idle: r.idle !== false,
    text: (r.text || [{ kind: 'paragraph', text: `fake page ${url.href}`, ruby: [] }]).map((t) => ({ kind: t.kind || 'paragraph', text: t.text || '', ruby: t.ruby || [] })),
    images,
    opaque: r.opaque || [],
    notShown: r.notShown || [],
    blocked: r.blocked || [],
    websockets: r.websockets || [],
    contentHash: null,
  };
  json.contentHash = 'contentHash' in r ? r.contentHash : hashOf({ title: json.title, lang: json.lang, text: json.text, images: images.map((i) => i.sha256) });
  if (text) {
    fs.mkdirSync(path.dirname(text), { recursive: true });
    writeAtomicFile(text, `${JSON.stringify(json, null, 2)}\n`);
  }
  if (r.stderr) err(r.stderr);
  const code = r.exit === undefined ? 0 : Number(r.exit);
  if (code !== 0) process.exit(code);
  fs.mkdirSync(path.dirname(out), { recursive: true });
  writeAtomicFile(out, r.png_hex !== undefined ? Buffer.from(String(r.png_hex), 'hex') : TINY_PNG);
}

// ---------- AI video clips (s2v 0.18: inspect `clips`, clip build/review/pick/unpick/redo/status) ----------
// The pick key here is sha256-based (real s2v uses FNV-1a+fmix64, core clip.ts pickKey): only its inputs matter — the
// normalized prompt, the from= file's sha256 with bg (I2V) or `t2v`, seconds, aspect and seed. Candidates are
// `clips/.work/<key>-r<round>-<n>.mp4` with a record `<…>.json` ({ok, error, exit}); the picked clip is
// `clips/<key>.mp4`; clips.json keeps keys it does not know (0.18). SCENARIO.clip = { build: { exit, fail:
// {"<key8>": {"<n>": {exit, error}}}, stop_after }, status: {…overrides of clip status --json} }.
const CLIP_TAKES = 2;
const normPrompt = (p) => String(p || '').replace(/\s+/g, ' ').trim();
const promptSha = (p) => sha256(normPrompt(p));
const clipsDirOf = (script) => path.join(path.dirname(script.file), 'clips');
const workDirOf = (script) => path.join(clipsDirOf(script), '.work');
const candPath = (script, key, round, n) => path.join(workDirOf(script), `${key}-r${round}-${n}`);
const PICK_RE = /^r(\d{1,4})-([1-4])$/;

function clipSpec(g) {
  const a = g.attrs;
  const prompt = normPrompt(a.gen);
  return {
    prompt,
    from: a.from,
    fallback: a.fallback,
    bg: (a.bg || '#ffffff').toLowerCase(),
    seconds: a.seconds === undefined ? 5 : Number(a.seconds),
    aspect: a.aspect || '16:9',
    seed: a.seed === undefined ? parseInt(sha256(prompt).slice(0, 7), 16) : Number(a.seed),
    takes: a.takes === undefined ? CLIP_TAKES : Number(a.takes),
  };
}

function clipRefs(script) {
  const dir = path.dirname(script.file);
  return (script.gens || []).map((g) => {
    const spec = clipSpec(g);
    const fromSha = spec.from !== undefined ? fileSha(path.resolve(dir, spec.from)) : undefined;
    const key =
      spec.from !== undefined && !fromSha
        ? null
        : sha256(JSON.stringify([spec.prompt, fromSha ? `i2v:${fromSha}:${spec.bg}` : 't2v', spec.seconds, spec.aspect,
          spec.seed])).slice(0, 16);
    return { ...g, spec, key, fromSha: fromSha || null, fallback: spec.fallback !== undefined ? spec.fallback : spec.from };
  });
}

function readClipsFile(script) {
  try {
    const d = JSON.parse(fs.readFileSync(path.join(clipsDirOf(script), 'clips.json'), 'utf8'));
    return d && typeof d === 'object' && d.clips && typeof d.clips === 'object' ? d : { version: 1, clips: {} };
  } catch {
    return { version: 1, clips: {} };
  }
}

function writeClipsFile(script, data) {
  fs.mkdirSync(clipsDirOf(script), { recursive: true });
  writeAtomicFile(path.join(clipsDirOf(script), 'clips.json'), `${JSON.stringify(data, null, 2)}\n`);
}

const pickRound = (pick) => Number(PICK_RE.exec(pick)[1]);
const roundDone = (e) => !!e && ((e.pick && pickRound(e.pick) === e.round) || e.closed === e.round);
const roundClosed = (e) => !!e && e.closed === e.round && !(e.pick && pickRound(e.pick) === e.round);
const candidatesOf = (script, key, round) =>
  [1, 2, 3, 4].filter((n) => fs.existsSync(`${candPath(script, key, round, n)}.mp4`));
const recordOf = (script, key, round, n) => {
  try {
    return JSON.parse(fs.readFileSync(`${candPath(script, key, round, n)}.json`, 'utf8'));
  } catch {
    return null;
  }
};

function shownBy(script, sceneId) {
  return Object.keys(outputsOf(script)).filter((o) => outputScenes(script, o).some((s) => s.id === sceneId));
}

// one entry per generated video, as real inspect lists them (cli inspect.ts inspectClips)
function clipEntries(script) {
  const refs = clipRefs(script);
  if (!refs.length) return [];
  const clips = readClipsFile(script);
  return refs.map((r) => {
    const e = r.key ? clips.clips[r.key] : undefined;
    const round = r.key ? (e && Number.isInteger(e.round) ? e.round : 0) : null;
    const closed = roundClosed(e);
    const listed = (rd) =>
      candidatesOf(script, r.key, rd).map((n) => ({ name: `r${rd}-${n}`, sha256: fileSha(`${candPath(script, r.key, rd, n)}.mp4`) }));
    const candidates = r.key && !closed ? listed(round) : [];
    const failed = [];
    if (r.key && !closed)
      for (let n = 1; n <= 4; n++) {
        if (candidates.some((c) => c.name === `r${round}-${n}`)) continue;
        const rec = recordOf(script, r.key, round, n);
        if (rec && !rec.ok)
          failed.push({ name: `r${round}-${n}`, error: typeof rec.error === 'string' ? rec.error : null,
            exit: Number.isInteger(rec.exit) ? rec.exit : null });
      }
    const pickedSha = r.key && e && e.pick ? fileSha(path.join(clipsDirOf(script), `${r.key}.mp4`)) : null;
    const missing = !!(r.key && e && e.pick && !pickedSha);
    return {
      clip_id: r.clipId,
      scene: r.sceneId,
      line: r.line,
      outputs: shownBy(script, r.sceneId),
      key: r.key,
      prompt: r.spec.prompt,
      prompt_sha256: promptSha(r.spec.prompt),
      from: r.spec.from === undefined ? null : r.spec.from,
      from_sha256: r.fromSha,
      fallback: r.fallback === undefined ? null : r.fallback,
      seconds: r.spec.seconds,
      aspect: r.spec.aspect,
      seed: r.spec.seed,
      takes: r.spec.takes,
      state: pickedSha ? 'picked' : r.fallback ? 'fallback' : 'none',
      clip_sha256: pickedSha,
      round,
      pick: (e && e.pick) || null,
      closed: closed ? e.round : null,
      candidates,
      failed,
      closed_candidates: r.key && closed ? listed(round) : [],
      file_missing: missing,
    };
  });
}

// clip-… and video-… diagnostics (cli lint-clips.ts), for the scenes an output shows
function clipDiagnostics(script) {
  const d = [];
  const refs = clipRefs(script);
  if (!refs.length) return d;
  const dir = path.dirname(script.file);
  const clips = readClipsFile(script);
  const entries = clipEntries(script);
  const shared = new Set();
  refs.forEach((r, i) => {
    for (const [attr, file] of [['from', r.spec.from], ['fallback', r.spec.fallback]])
      if (file !== undefined && !fs.existsSync(path.resolve(dir, file)))
        d.push({ severity: 'error', code: 'asset-missing', message: `video ${attr}= not found: ${file}`, line: r.line });
    if (!shownBy(script, r.sceneId).length || r.key === null) return;
    const x = entries[i];
    const e = clips.clips[r.key];
    const shows = x.state === 'fallback' ? `a render shows ${r.fallback} instead` : 'a render shows only the background; set fallback=';
    if (e && e.pick && !x.clip_sha256)
      d.push({ severity: 'warning', code: 'clip-file-missing', message: `${r.clipId}: clips/${r.key}.mp4 is gone (pick ${e.pick}): showing the fallback; pick again`, line: r.line });
    else if (x.state !== 'picked') {
      d.push(x.closed !== null
        ? { severity: 'warning', code: 'clip-missing', message: `${r.clipId}: round ${x.round} was closed without a pick (s2v clip redo for new candidates): ${shows}`, line: r.line }
        : x.candidates.length
          ? { severity: 'warning', code: 'clip-unpicked', message: `${r.clipId}: ${x.candidates.length} candidate(s), none picked (s2v clip review): ${shows}`, line: r.line }
          : { severity: 'warning', code: 'clip-missing', message: `${r.clipId}: no clip yet (s2v clip build): ${shows}`, line: r.line });
      for (const [k, o] of Object.entries(clips.clips))
        if (k !== r.key && o && o.pick && o.picked_from && o.picked_from.clipId === r.clipId && o.picked_from.promptSha === promptSha(r.spec.prompt)) {
          d.push({ severity: 'warning', code: 'clip-stale', message: `${r.clipId}: a clip was picked with earlier inputs; s2v clip build / pick again`, line: r.line });
          break;
        }
    }
    const sharing = refs.filter((o) => o.key === r.key);
    if (sharing.length > 1 && !shared.has(r.key)) {
      shared.add(r.key);
      d.push({ severity: 'info', code: 'clip-shared', message: `${sharing.map((o) => o.clipId).join(', ')} are the same clip (same prompt, input and seed): set seed= on one for another`, line: r.line });
    }
  });
  // show= and zoom= cues after a generated video in its scene are not drawn
  for (const s of script.scenes) {
    let gen = null;
    for (const b of s.blocks) {
      if (b.kind === 'leaf' || b.kind === 'screen') {
        gen = b.gen || null;
        continue;
      }
      if (gen && b.kind === 'paragraph' && /:cue\[[^\]]*\]\{[^}]*\b(show|zoom)=/.test(b.text))
        d.push({ severity: 'info', code: 'video-cue-ignored', message: `${gen.clipId}: show= and zoom= cues after a video are not drawn (sfx= still sounds)`, line: b.line });
    }
  }
  return d;
}

// the presentation value of an output's generated videos (core inspect.ts: clip picked:<sha> | fallback:<image> | none)
function clipPresentation(script, name, ref) {
  const out = [];
  clipEntries(script).forEach((x) => {
    if (!x.outputs.includes(name)) return;
    out.push({ clip: x.clip_id, state: x.state === 'picked' ? `picked:${x.clip_sha256}` : x.state === 'fallback' ? `fallback:${ref(x.fallback, 'image')}` : 'none' });
  });
  return out;
}

const clipMinutes = (seconds) => 0.7 + (5.3 * seconds) / 5;

function clipPlan(script, only) {
  const clips = readClipsFile(script);
  const refs = clipRefs(script).filter((r) => shownBy(script, r.sceneId).length);
  const byKey = new Map();
  const noKey = [];
  for (const r of refs) {
    if (r.key === null) noKey.push(r);
    else byKey.set(r.key, [...(byKey.get(r.key) || []), r]);
  }
  if (only) {
    const chosen = new Map();
    for (const item of only) {
      const found = [...byKey.keys()].filter((k) => k === item || (item.length === 8 && k.startsWith(item)));
      if (found.length !== 1) {
        err(`--only ${item}: no clip of this script has that key (shown by an output, its from= file there); the script may have changed: see s2v inspect --json`);
        process.exit(2);
      }
      if (chosen.has(found[0])) {
        err(`--only ${item}: given twice`);
        process.exit(2);
      }
      chosen.set(found[0], byKey.get(found[0]));
    }
    byKey.clear();
    for (const [k, v] of chosen) byKey.set(k, v);
    noKey.length = 0;
  }
  const jobs = [];
  const picked = [];
  const closed = [];
  for (const [key, rs] of byKey) {
    const e = clips.clips[key];
    const round = e && Number.isInteger(e.round) ? e.round : 0;
    if (roundDone(e)) {
      (roundClosed(e) ? closed : picked).push(key);
      continue;
    }
    const want = Math.max(...rs.map((r) => r.spec.takes));
    const have = candidatesOf(script, key, round);
    for (let n = 1; n <= want; n++)
      if (!have.includes(n))
        jobs.push({ key, clipIds: rs.map((r) => r.clipId), round, n, seed: rs[0].spec.seed + round * 4 + n - 1, seconds: rs[0].spec.seconds });
  }
  return { jobs, picked, closed, noKey, minutes: jobs.reduce((m, j) => m + clipMinutes(j.seconds), 0) };
}

function parseOnly(v) {
  if (v === undefined) return undefined;
  const items = String(v).split(',');
  if (!items.every((k) => /^[0-9a-f]{8}([0-9a-f]{8})?$/.test(k))) throw new UsageError('--only takes keys (16 or 8 hex) separated by commas');
  return items;
}

function writeReview(script, commands) {
  fs.mkdirSync(workDirOf(script), { recursive: true });
  const page = path.join(workDirOf(script), `review.${path.basename(script.file)}.html`);
  const rows = clipEntries(script).flatMap((x) =>
    x.candidates.map((c) => `<li data-key="${x.key}">${x.clip_id} ${c.name}${commands ? ` <pre class="cmd" data-cmd="s2v clip pick ${script.file} ${x.clip_id} ${c.name} --key ${x.key.slice(0, 8)}"></pre>` : ''}</li>`));
  fs.writeFileSync(page, `<!doctype html><ul>${rows.join('')}</ul>${commands ? '<p>copy the command</p>' : ''}\n`);
  err(`review: ${page}`);
  return page;
}

function clipBuild(script, values) {
  const only = parseOnly(values.only);
  if (values.json && !values['dry-run']) throw new UsageError('s2v clip build: --json needs --dry-run');
  const plan = clipPlan(script, only);
  if (values['dry-run']) {
    const j = {
      frozen: {},
      candidates: plan.jobs,
      picked: plan.picked,
      closed: plan.closed,
      missingFrom: plan.noKey.map((r) => ({ clipId: r.clipId, from: r.spec.from })),
      minutes: Math.ceil(plan.minutes),
      lowRam: false,
      unused: { files: 0, bytes: 0 },
    };
    if (values.json) out(j);
    else err(plan.jobs.length ? `${plan.jobs.length} candidate(s), about ${Math.ceil(plan.minutes)}m` : 'nothing to make');
    return;
  }
  const b = (SCENARIO.clip && SCENARIO.clip.build) || {};
  if (b.exit === 73) {
    err('busy (lock): the machine lock is held by another s2v (pid 4242, tts)');
    process.exit(73);
  }
  if (b.exit === 76) {
    err('disk space low: 9 GB; finished candidates are kept');
    process.exit(76);
  }
  if (b.exit === 1) {
    err('the clip model is not set up: run s2v clip setup --accept-ltx-license');
    process.exit(1);
  }
  fs.mkdirSync(workDirOf(script), { recursive: true });
  let made = 0;
  for (const j of plan.jobs) {
    if (b.stop_after !== undefined && made >= b.stop_after) {
      err('interrupted; finished candidates are kept');
      process.exit(130);
    }
    const f = ((b.fail || {})[j.key.slice(0, 8)] || {})[String(j.n)];
    const base = candPath(script, j.key, j.round, j.n);
    // s2v clip-commands.ts writeCandidate: the lock's model and runner revisions (scenario clip.no_model: none)
    const lk = readVideogenLock();
    const revs = SCENARIO.clip && SCENARIO.clip.no_model ? {} : { model: lk ? lk.model.revision : null, runner: lk ? lk.runner.revision : null };
    if (f) fs.writeFileSync(`${base}.json`, JSON.stringify({ ok: false, error: f.error || 'failed', exit: f.exit === undefined ? 1 : f.exit, ...revs }));
    else {
      fs.writeFileSync(`${base}.mp4`, Buffer.concat([Buffer.from('FAKEMP4'), Buffer.from(sha256(`${j.key}:${j.round}:${j.n}:${j.seed}`))]));
      fs.writeFileSync(`${base}.json`, JSON.stringify({ ok: true, seed: j.seed, ...revs }));
    }
    made++;
  }
  err(`made ${made} candidate(s)`);
  writeReview(script, !values['no-commands']);
}

function refOf(script, clipId, keyArg) {
  const r = clipRefs(script).find((x) => x.clipId === clipId);
  if (!r || r.key === null) {
    err(`${clipId}: no generated video with that id (or its from= file is missing)`);
    process.exit(1);
  }
  if (!keyArg || !r.key.startsWith(keyArg) || keyArg.length < 8) {
    err(`${clipId}: --key ${keyArg} is not this clip's key (${r.key.slice(0, 8)}): the script changed — see s2v inspect --json`);
    process.exit(1);
  }
  return r;
}

function clipPick(script, clipId, name, keyArg) {
  const r = refOf(script, clipId, keyArg);
  if (!PICK_RE.test(name)) throw new UsageError(`${name} is not rN-n`);
  const src = `${candPath(script, r.key, pickRound(name), Number(PICK_RE.exec(name)[2]))}.mp4`;
  if (!fs.existsSync(src)) {
    err(`${clipId}: no candidate ${name}`);
    process.exit(1);
  }
  const data = readClipsFile(script);
  const e = data.clips[r.key] || { round: 0, pick: null };
  const dest = path.join(clipsDirOf(script), `${r.key}.mp4`);
  if (fileSha(dest) !== fileSha(src)) {
    if (fs.existsSync(dest)) {
      fs.mkdirSync(path.join(workDirOf(script), 'replaced'), { recursive: true });
      fs.renameSync(dest, path.join(workDirOf(script), 'replaced', `${r.key}-${Date.now()}.mp4`));
    }
    fs.copyFileSync(src, dest);
  }
  let rec = null;
  try {
    rec = JSON.parse(fs.readFileSync(`${src.slice(0, -4)}.json`, 'utf8'));
  } catch {
    rec = null;
  }
  // s2v clip-commands.ts: the candidate record's model and runner move into picked_from
  const revs = rec && rec.model !== undefined ? { model: rec.model, runner: rec.runner } : {};
  data.clips[r.key] = { ...e, round: Number.isInteger(e.round) ? e.round : 0, pick: name, picked_from: { clipId, promptSha: promptSha(r.spec.prompt), ...revs } };
  writeClipsFile(script, data);
  err(`${clipId}: picked ${name}`);
}

function clipUnpick(script, clipId, keyArg) {
  const r = refOf(script, clipId, keyArg);
  const data = readClipsFile(script);
  const e = data.clips[r.key];
  if (!e || !e.pick) {
    err(`${clipId}: nothing is picked; nothing to do`);
    return;
  }
  const dest = path.join(clipsDirOf(script), `${r.key}.mp4`);
  if (fs.existsSync(dest)) {
    fs.mkdirSync(path.join(workDirOf(script), 'replaced'), { recursive: true });
    fs.renameSync(dest, path.join(workDirOf(script), 'replaced', `${r.key}-${Date.now()}.mp4`));
  }
  const { picked_from: _p, ...rest } = e;
  data.clips[r.key] = { ...rest, pick: null };
  writeClipsFile(script, data);
  err(`${clipId}: unpicked ${e.pick}`);
}

function clipRedo(script, clipId, keyArg, cancel) {
  const r = refOf(script, clipId, keyArg);
  const data = readClipsFile(script);
  const e = data.clips[r.key] || { round: 0, pick: null };
  const round = Number.isInteger(e.round) ? e.round : 0;
  if (cancel) {
    if (roundDone({ ...e, round })) {
      err(`${clipId}: round ${round} is over; nothing to do`);
      return;
    }
    data.clips[r.key] = { ...e, round, closed: round };
    writeClipsFile(script, data);
    err(`${clipId}: round ${round} closed`);
    return;
  }
  const { closed: _c, ...rest } = e;
  data.clips[r.key] = { ...rest, round: round + 1, pick: e.pick || null };
  writeClipsFile(script, data);
  err(`${clipId}: round ${round + 1}`);
}

// s2v clip-status.ts lockOf: the fake root's videogen.lock.json in clip status's shape (null when a field is missing)
function readVideogenLock() {
  try {
    const l = JSON.parse(fs.readFileSync(path.join(FAKE_ROOT, 'videogen.lock.json'), 'utf8'));
    const m = l?.model;
    const str = (v) => typeof v === 'string' && v !== '';
    if (!m || !str(m.name) || !str(m.repo) || !str(m.revision) || !str(m.license) || !str(m.license_url) ||
        !m.files || typeof m.files !== 'object' || !str(l.runner?.revision))
      return null;
    return l;
  } catch {
    return null;
  }
}

function videogenLock() {
  const l = readVideogenLock();
  if (!l) return null;
  const license = l.model.files.LICENSE?.sha256;
  return {
    present: true,
    model: l.model.repo,
    model_revision: l.model.revision,
    license: l.model.license,
    license_url: l.model.license_url,
    license_sha256: typeof license === 'string' ? license : null,
    runner_revision: l.runner.revision,
  };
}

function clipStatus() {
  const sv = SCENARIO.services || {};
  const busy = (v) => (v ? { reason: v } : null);
  const lock = videogenLock();
  const base = {
    ready: lock !== null,
    platform_ok: true,
    ram_gb: 64,
    ram_ok: true,
    lock,
    model_set_up: lock !== null,
    busy: { tts: busy(sv.busy_tts), gen: busy(sv.busy_gen || sv.busy_tts) },
  };
  return { ...base, ...((SCENARIO.clip && SCENARIO.clip.status) || {}) };
}

function clip(rest) {
  // s2v 0.17 has no clip command (scenario version 0.17.x)
  if (/^0\.(\d|1[0-7])\./.test(versionInfo().version)) throw new UsageError('unknown command: clip');
  const [sub, ...args] = rest;
  const key = `clip ${sub}`;
  if (!(key in FLAGS)) throw new UsageError('s2v clip setup|build|review|pick|unpick|redo|status');
  const { values, positionals } = parseFlags(key, args);
  if (sub === 'status') {
    if (positionals.length) throw new UsageError('s2v clip status [--json]');
    const st = clipStatus();
    if (values.json) out(st);
    else process.stdout.write(`ready: ${st.ready ? 'yes' : 'no'}\n`);
    return;
  }
  if (sub === 'setup') {
    if (!values['accept-ltx-license']) {
      err('s2v clip setup needs --accept-ltx-license (the download is the license acceptance)');
      process.exit(2);
    }
    err('fake s2v: nothing to set up');
    return;
  }
  const want = { build: 1, review: 1, pick: 3, unpick: 2, redo: 2 }[sub];
  if (positionals.length !== want) throw new UsageError(`s2v clip ${sub}: wrong arguments`);
  const { script } = load(path.resolve(positionals[0]), true);
  if (sub === 'build') return clipBuild(script, values);
  if (sub === 'review') return writeReview(script, !values['no-commands']);
  if (values.key === undefined) throw new UsageError(`s2v clip ${sub} needs --key`);
  if (sub === 'pick') return clipPick(script, positionals[1], positionals[2], values.key);
  if (sub === 'unpick') return clipUnpick(script, positionals[1], values.key);
  return clipRedo(script, positionals[1], values.key, !!values.cancel);
}

// ---------- main ----------
function main() {
  const argv = process.argv.slice(2);
  logCall(argv);
  const [command, ...rest] = argv;
  if (command === '--version') {
    if (rest.some((a) => a !== '--json')) throw new UsageError('s2v --version: takes only --json');
    const v = versionInfo();
    if (rest.includes('--json')) out(v);
    else process.stdout.write(`s2v ${v.id}\n`);
    return;
  }
  if (command === 'services') {
    if (rest[0] !== 'status') throw new UsageError('s2v services status [--json]');
    const { values } = parseFlags('services status', rest.slice(1));
    const sv = SCENARIO.services || {};
    const stateDir = sv.state_dir || process.env.S2V_STATE_DIR || path.join(process.env.HOME || '', '.s2v');
    const busy = sv.busy_tts ? { reason: sv.busy_tts } : null;
    const gen = sv.busy_gen ? { reason: sv.busy_gen } : busy;
    const status = { version: 1, state_dir: stateDir, busy: { tts: busy, gen }, lock: null, breaking: false, resident: null, servers: [], orphans: 0, cleaned: [], warnings: [] };
    if (values.json) out(status);
    else process.stdout.write(`machine lock: ${busy ? 'busy' : 'free'}\n`);
    return;
  }
  if (command === 'doctor') {
    parseFlags('doctor', rest);
    const fail = SCENARIO.doctor && SCENARIO.doctor.fail;
    process.stdout.write(`ok    node\n${fail ? 'FAIL' : 'ok  '}  fake tools\n${fail ? '\n1 required check(s) failed\n' : '\nready\n'}`);
    if (fail) process.exit(1);
    return;
  }
  if (command === 'clip') return clip(rest);
  if (!(command in FLAGS)) throw new UsageError(`unknown command: ${command ?? '(none)'}`);
  const { values, positionals } = parseFlags(command, rest);
  if (command === 'capture') return capture(positionals, values);
  const file = positionals[0];
  if (!file || positionals.length !== 1) throw new UsageError(`s2v ${command} <script.md>`);
  const abs = path.resolve(file);
  switch (command) {
    case 'lint': {
      load(abs);
      err(`${file}: ok`);
      break;
    }
    case 'check': {
      const { script } = load(abs);
      if (SCENARIO.check && SCENARIO.check.overflow) {
        err(`${abs}:${script.scenes[0] ? script.scenes[0].line : 1} error [subtitle-overflow] a subtitle does not fit its box`);
        process.exit(1);
      }
      err(`${file}: ${sentencesOf(script).length} subtitles fit (text)`);
      break;
    }
    case 'inspect': {
      if (!values.json) throw new UsageError('s2v inspect <script.md> --json');
      if (values['hash-version'] !== undefined && values['hash-version'] !== '1') {
        err(`--hash-version ${values['hash-version']}: supported: 1`);
        process.exit(2);
      }
      if (!fs.existsSync(abs)) {
        err(`${file}: no such file`);
        process.exit(2);
      }
      const script = parseScript(abs);
      // a missing file is no error here: its hash is null with the reason (s2v inspect's null reasons)
      const errors = diagnostics(script).filter((d) => d.severity === 'error' && d.code !== 'asset-missing');
      if (errors.length) {
        for (const e of errors) err(`${abs}${e.line ? `:${e.line}` : ''} error ${e.message}`);
        process.exit(1);
      }
      out(inspect(script, file));
      break;
    }
    case 'sentences': {
      const { script, diags } = load(abs, values.json);
      if (values.json) {
        process.stdout.write(`${JSON.stringify(report(script), null, 2)}\n`);
        if (diags.some((d) => d.severity === 'error')) process.exitCode = 1;
      } else for (const s of sentencesOf(script)) process.stdout.write(`${s.id}\t${s.cast}\t${s.text}\n`);
      break;
    }
    case 'tts': {
      const { script } = load(abs);
      tts(script, values);
      break;
    }
    case 'snapshot': {
      const { script } = load(abs);
      snapshot(script, values);
      break;
    }
    case 'render': {
      const { script } = load(abs);
      render(script, values);
      break;
    }
    default:
      throw new UsageError(`unknown command: ${command}`);
  }
}

try {
  main();
} catch (e) {
  if (e instanceof UsageError) {
    err(`usage: ${e.message}`);
    process.exit(2);
  }
  err(`error: ${e && e.stack ? e.stack : e}`);
  process.exit(1);
}
