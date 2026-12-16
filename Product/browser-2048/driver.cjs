'use strict';

// Observe only the displayed score, painted canvas and browser keyboard events.
// No game source, storage, network responses or private application state.
const { createHash, randomUUID } = require('node:crypto');
const { performance } = require('node:perf_hooks');
const { createInterface } = require('node:readline');
const { setTimeout: sleep } = require('node:timers/promises');

const URL = 'https://play2048.co/';
const KEYS = new Map(Object.entries({
  left: 'ArrowLeft', right: 'ArrowRight', up: 'ArrowUp', down: 'ArrowDown',
}));

// Measured at the top-left interior of each tile. Reject unfamiliar palettes
// instead of treating unrecognized or animating tiles as empty squares.
const palette = [
  [0, 189, 172, 151], [2, 238, 228, 218], [4, 235, 216, 182],
  [8, 242, 177, 119], [16, 246, 147, 97], [32, 247, 126, 98], [64, 247, 99, 65],
];

function validPixels(rgb) {
  return Array.isArray(rgb) && rgb.length === 16 && rgb.every(color =>
    Array.isArray(color) && color.length === 3 &&
    color.every(c => Number.isInteger(c) && c >= 0 && c <= 255));
}

function boardFromPixels(rgb) {
  if (!validPixels(rgb)) return null;
  const board = [[], [], [], []];
  for (const [i, color] of rgb.entries()) {
    const match = palette.find(entry => color.every((v, k) => Math.abs(entry[k+1] - v) <= 4));
    if (!match) return null;
    board[Math.floor(i/4)].push(match[0]);
  }
  return board;
}

function fresh({board, score}) {
  const tiles = board.flat().filter(Boolean);
  return score === 0 && tiles.length === 2 && tiles.every(v => v === 2 || v === 4);
}

function changedBoard(before, after) {
  return before.flat().some((tile, i) => tile !== after[Math.floor(i/4)][i%4]);
}

function validate(command) {
  if (!command || typeof command !== 'object' || Array.isArray(command)) return false;
  const fields = {start:['fast'], frame:['visualOnly'], key:['key','jpeg'], close:[]};
  return typeof command.op === 'string' && Object.hasOwn(fields, command.op) &&
    Object.keys(command).every(k => k === 'op' || fields[command.op].includes(k)) &&
    (command.op !== 'key' || KEYS.has(command.key)) &&
    ['fast','jpeg','visualOnly'].every(k => !Object.hasOwn(command, k) || typeof command[k] === 'boolean');
}

// This runs on the page. The observer holds no references to game internals.
// The two scratch surfaces are never inserted in the document.
function meter(setObserver) {
  const surface = document.querySelector('canvas');
  const raw = new OffscreenCanvas(576, 576).getContext('2d', {willReadFrequently:true});
  const small = new OffscreenCanvas(96, 96).getContext('2d', {willReadFrequently:true});

  function check() {
    if (!surface.isConnected || surface.width !== 576 || surface.height !== 576 ||
        document.visibilityState !== 'visible' || location.href !== 'https://play2048.co/') {
      throw Error('unexpected board or page');
    }
    const bounds = surface.getBoundingClientRect();
    const target = document.elementFromPoint(bounds.x + bounds.width/2, bounds.y + bounds.height/2);
    if (target !== surface && !surface.contains(target)) throw Error('board obscured');
  }

  function score() {
    const value = document.body.innerText.match(/\bSCORE\s+([\d,]+)\b/);
    if (!value) throw Error('no visible score');
    return Number(value[1].replaceAll(',', ''));
  }

  let lastCrop;
  function snapshot(visualOnly) {
    check();
    // Do not accumulate translucent shadows from previous observations.
    raw.clearRect(0, 0, 576, 576);
    raw.drawImage(surface, 0, 0);
    const pixels = raw.getImageData(0, 0, 576, 576).data;
    const rgb = Array.from({length:16}, (_, i) => {
      const x = 70 + 120*(i%4);
      const y = 80 + 120*Math.floor(i/4);
      const offset = 4 * (y*576 + x);
      return Array.from(pixels.subarray(offset, offset+3));
    });
    const sample = {rgb, score:score()};
    if (visualOnly) {
      // Require the rendered digits and tile interiors to settle, not just
      // the nominal colors. Keep the full pixel comparison inside the page.
      const crop = new Uint32Array(raw.getImageData(40, 48, 480, 480).data.buffer);
      sample.samePixels = !!lastCrop;
      if (lastCrop) {
        for (let i = 0; i < crop.length; i++) {
          if (crop[i] !== lastCrop[i]) { sample.samePixels = false; break; }
        }
      }
      lastCrop = crop;
    } else {
      lastCrop = undefined;
    }
    return sample;
  }

  function pixels() {
    small.clearRect(0, 0, 96, 96);
    small.drawImage(surface, 40, 48, 480, 480, 0, 0, 96, 96);
    return small.getImageData(0, 0, 96, 96).data;
  }

  function differs(a, b) {
    let n = 0;
    for (let i = 0; i < a.length; i += 4) {
      if ((Math.abs(a[i]-b[i]) + Math.abs(a[i+1]-b[i+1]) +
           Math.abs(a[i+2]-b[i+2])) > 30 && ++n >= 10) return true;
    }
    return false;
  }

  let pending;
  function arm(wanted) {
    check();
    const start = performance.now();
    pending = new Promise(resolve => {
      let down, first, timer, raf, before;
      function finish() {
        clearTimeout(timer);
        cancelAnimationFrame(raf);
        setObserver(null);
        resolve({trusted:down != null, browser_key_ms:down ?? null, browser_effect_ms:first ?? null,
          dispatch_ms:down == null ? null : down-start,
          effect_ms:first == null ? null : first-start, changed:first != null});
      }
      function frame() {
        if (differs(before, pixels())) {
          first = performance.now();
          finish();
        } else {
          raf = requestAnimationFrame(frame);
        }
      }
      function onKey(event) {
        if (event.code !== wanted || event.repeat || !event.isTrusted || down != null) return;
        down = performance.now();
        before = pixels();
        clearTimeout(timer);
        timer = setTimeout(finish, 95);
        raf = requestAnimationFrame(frame);
      }
      setObserver(onKey);
      timer = setTimeout(finish, 250);
    });
  }
  return {snapshot, arm, score, pending:() => pending};
}

class Driver {
  async start(fast = false) {
    if (this.browser) throw Error('already started');
    const {chromium} = require('playwright-core');
    this.browser = await chromium.launch({
      headless:true, executablePath: process.env.OPEN_SKYDIVE_HEADLESS_SHELL || undefined,
      args:['--mute-audio', '--disable-notifications'],
    });
    this.fast = fast;
    this.page = await this.browser.newPage({
      viewport:{width:860, height:940}, deviceScaleFactor:1,
      locale:'en-US', colorScheme:'light', acceptDownloads:false,
    });
    const page = this.page;
    page.on('popup', popup => popup.close().catch(() => {}));
    // Install a passive listener first. The site consumes its keydown events
    // before late listeners can see them. Only the requested arrow is measured.
    const hook = randomUUID();
    await page.addInitScript(token => {
      if (window !== top || location.origin !== 'https://play2048.co') return;
      let observe;
      window.addEventListener('keydown', e => observe?.(e), {capture:true, passive:true});
      Object.defineProperty(window, token, {value:callback => { observe = callback; }, configurable:true});
    }, hook);
    const response = await page.goto(URL, {waitUntil:'commit', timeout:40000});
    if (response?.status() !== 200 || page.url() !== URL) throw Error('page unavailable');
    await page.waitForFunction(() => document.querySelector('canvas')?.width === 576 &&
      /\bSCORE\s+0\b/.test(document.body.innerText), null, {timeout:30000});
    const tutorial = page.getByRole('button', {name:'Play Tutorial', exact:true});
    if (await tutorial.isVisible()) {
      const close = tutorial.locator('..').getByRole('button', {name:'', exact:true});
      await close.click({timeout:3000});
    }
    await page.waitForTimeout(400);
    const listener = await page.evaluateHandle(token => {
      const attach = window[token];
      delete window[token];
      return attach;
    }, hook);
    this.probe = await page.evaluateHandle(meter, listener);
    await listener.dispose();
    const state = await this.settled();
    if (!fresh(state)) throw Error('expected two opening tiles and score zero');
    return {url:URL, browser:this.browser.version(), fast:this.fast, ...state};
  }

  async settled(visualOnly = false) {
    // Keep settled state checks outside the early feedback measurement.
    if (this.lastKey) await sleep(Math.max(0, 245 - (performance.now() - this.lastKey)));
    let previous;
    for (let i = 0; i < 10; i++) {
      const {rgb, score, samePixels} = await this.probe.evaluate((m, visual) => m.snapshot(visual), visualOnly);
      const board = boardFromPixels(rgb);
      if (visualOnly && validPixels(rgb) && Number.isSafeInteger(score) && score >= 0) {
        const boardHash = createHash('sha256').update(Buffer.from(rgb.flat())).digest('hex');
        if (samePixels && previous?.score === score && previous.boardHash === boardHash) {
          return {board, score, boardHash, boardRGB:rgb};
        }
        previous = {score, boardHash};
      } else {
        if (board && Number.isSafeInteger(score) && score >= 0 &&
            previous?.score === score && !changedBoard(previous.board, board)) {
          return {board, score};
        }
        previous = board ? {board, score} : null;
      }
      await sleep(32);
    }
    throw Error('unrecognized or unsettled board');
  }

  async jpeg() {
    // Same fixed viewport in every trial. Exclude unrelated page margins.
    const data = await this.page.screenshot({
      type:'jpeg', quality:80, clip:{x:330, y:0, width:530, height:700}, timeout:1500,
    });
    return data.toString('base64');
  }

  async key({key, jpeg}) {
    if (!KEYS.has(key)) throw Error('invalid key');
    const begin = performance.now();
    const previous = this.fast ? null : await this.settled();
    const arrow = KEYS.get(key);
    await this.probe.evaluate((m, k) => m.arm(k), arrow);
    await this.page.keyboard.press(arrow);
    this.lastKey = performance.now();
    const observation = await this.probe.evaluate(m => m.pending());
    if (!observation.trusted) throw Error('no trusted keydown');
    const result = {key, ...observation};
    if (this.fast) {
      result.score = await this.probe.evaluate(m => m.score());
    } else {
      const next = await this.settled();
      result.before = previous.board;
      result.after = next.board;
      result.score = next.score;
      result.changed = changedBoard(previous.board, next.board);
      if (!result.changed) result.effect_ms = null;
    }
    if (jpeg) result.jpeg = await this.jpeg();
    return {...result, elapsed_ms:performance.now()-begin};
  }

  async request(command) {
    if (!validate(command)) throw Error('invalid command');
    if (command.op === 'start') return this.start(command.fast);
    if (command.op === 'close') return {};
    if (!this.probe) throw Error('start required');
    if (command.op === 'key') return this.key(command);
    const state = await this.settled(command.visualOnly);
    return {...state, jpeg:await this.jpeg()};
  }

  async close() {
    await this.browser?.close();
  }
}

async function run() {
  const driver = new Driver();
  const lines = createInterface({input:process.stdin, crlfDelay:Infinity});
  try {
    for await (const line of lines) {
      try {
        const command = JSON.parse(line);
        const output = await driver.request(command);
        process.stdout.write(JSON.stringify({ok:true, ...output}) + '\n');
        if (command.op === 'close') break;
      } catch (error) {
        process.stderr.write(error.message.split('\n')[0]+'\n');
        process.stdout.write(JSON.stringify({ok:false, error:'driver failed; see local stderr'})+'\n');
        break; // Never replay a key whose outcome is uncertain.
      }
    }
  } finally {
    lines.close();
    await driver.close();
  }
}

module.exports = {Driver, boardFromPixels, changedBoard, fresh, validate};
if (require.main === module) run().catch(() => { process.exitCode = 1; });
