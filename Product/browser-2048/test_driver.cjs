'use strict';

const assert = require('node:assert/strict');
const test = require('node:test');
const {boardFromPixels, fresh, changedBoard, validate} = require('./driver.cjs');

test('key command may dispatch one arrow only', () => {
  for (const key of ['up','down','left','right']) {
    assert.equal(validate({op:'key', key, jpeg:true}), true);
  }
  for (const key of ['Enter','Escape','ArrowUp','Control+P','right\n', ['left'], null]) {
    assert.equal(validate({op:'key', key}), false);
  }
  for (const cmd of [{op:'key', key:'up', count:2}, {op:'start', headless:false},
                     {op:'start', url:'https://example.com/'}, {op:'start',fast:'true'},
                     {op:'frame',selector:'input'}, {}, {op:'toString'}, null]) {
    assert.equal(validate(cmd), false);
  }
  assert.equal(validate({op:'start',fast:true}), true);
  assert.equal(validate({op:'frame'}), true);
});

test('reject unidentified, incomplete and corrupt samples', () => {
  const base = Array(16).fill([189,172,151]);
  for (const bad of [null, [], false, [189,172,NaN], [0,0,0], [250,180,99]]) {
    assert.equal(boardFromPixels([bad, ...base.slice(1)]), null);
  }
  assert.equal(boardFromPixels(base.slice(1)), null);
  assert.equal(boardFromPixels(base.concat([[0,0,0]])), null);
});

test('only a fresh two-tile board passes initial validation', () => {
  const pixels = Array(16).fill([189,172,151]);
  const empty = boardFromPixels(pixels);
  assert.equal(fresh({board:empty,score:0}), false);
  pixels[5] = [238,228,218];
  pixels[15] = [235,216,182];
  const first = boardFromPixels(pixels);
  assert.equal(changedBoard(first, empty), true);
  assert.equal(first[1][1], 2);
  assert.equal(first[3][3], 4);
  assert.equal(fresh({board:first,score:0}), true);
  assert.equal(fresh({board:first,score:4}), false);
  pixels[5] = [240,229,220];
  assert.equal(changedBoard(first, boardFromPixels(pixels)), false);
  pixels[5] = [242,177,119];
  assert.equal(fresh({board:boardFromPixels(pixels),score:0}), false);
});

test('live isolated browser receives trusted keys and returns a settled board',
     {skip:process.env.RUN_2048_BROWSER_SMOKE !== '1', timeout:95000}, () => {
  const {spawnSync} = require('node:child_process');
  const steps = [
    {op:'start', fast:true}, {op:'frame'},
    {op:'key', key:'left', jpeg:true}, {op:'key', key:'down', jpeg:true},
    {op:'key', key:'right', jpeg:true}, {op:'frame'}, {op:'close'},
  ];
  const call = spawnSync(process.execPath, [require.resolve('./driver.cjs')], {
    timeout:90000, encoding:'utf8', input:steps.map(c => JSON.stringify(c)).join('\n')+'\n',
  });
  assert.equal(call.status, 0, call.stderr);
  const rows = call.stdout.trim().split('\n').map(line => JSON.parse(line));
  assert.ok(rows.every(row => row.ok), call.stderr);
  assert.equal(rows.length, steps.length);
  assert.equal(rows[0].url, 'https://play2048.co/');
  assert.ok(fresh(rows[0]));
  assert.deepEqual(rows[0].board, rows[1].board);
  for (const row of rows.slice(1,6)) {
    assert.equal(Buffer.from(row.jpeg, 'base64').readUInt16BE(0), 0xffd8);
  }
  let previous = 0;
  for (const [i, row] of rows.slice(2,5).entries()) {
    assert.equal(row.key, steps[i+2].key);
    assert.equal(row.trusted, true);
    assert.ok(row.browser_key_ms > previous);
    assert.ok(row.dispatch_ms >= 0);
    if (row.changed) {
      assert.ok(row.browser_effect_ms >= row.browser_key_ms);
      assert.ok(row.effect_ms >= row.dispatch_ms);
    } else {
      assert.equal(row.browser_effect_ms, null);
      assert.equal(row.effect_ms, null);
    }
    previous = row.browser_key_ms;
  }
  assert.ok(changedBoard(rows[0].board, rows[5].board));
  assert.ok(Number.isSafeInteger(rows[5].score) && rows[5].score >= 0);
});
