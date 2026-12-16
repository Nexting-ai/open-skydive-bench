'use strict';

const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {warmProbe} = require('./speech-stop.cjs');

// Protocol fixtures only. No speech recognition, remote calls or microphone.
function fixture(t, events) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'probe-test-'));
  const file = path.join(dir, 'mock');
  fs.writeFileSync(file, [
    '#!/bin/sh',
    'test "$1" = --voice-stop || exit 2',
    'echo \'{"event":"ready"}\'',
    'read -r line',
    'test "$line" = go || exit 3',
    ...events.map(([event, ms]) => "echo '" + JSON.stringify({event, ms}) + "'"),
    '',
  ].join('\n'), {mode:0o700});
  const probe = warmProbe(file);
  t.after(() => {
    probe.close();
    fs.rmSync(dir, {recursive:true, force:true});
  });
  return probe;
}

test('probe requires an absolute path', () => {
  assert.throws(() => warmProbe('mock'), /probe-path/);
});

test('one cancellation, then recognition and browser marker must finish', async t => {
  const probe = fixture(t, [['onset',0], ['brake',20], ['recognized',130]]);
  let calls = 0;
  await probe.ready;
  const result = await probe.go(async () => {
    await new Promise(resolve => setImmediate(resolve));
    calls++;
  });
  assert.equal(calls, 1);
  assert.equal(result.brake_ms, 20);
  assert.equal(result.recognized_ms, 130);
  assert.ok(result.go_to_abort_ms > 0);
});

test('missing confirmation fails even after immediate cancellation', async t => {
  const probe = fixture(t, [['onset',0], ['brake',30]]);
  await probe.ready;
  let calls = 0;
  await assert.rejects(probe.go(() => { calls++; }), /voice-probe/);
  assert.equal(calls, 1);
});

test('reject wrong event sequence and impossible timestamps', async t => {
  for (const events of [
    [['onset',0], ['recognized',13]],
    [['brake',2]],
    [['onset',0], ['brake',10], ['recognized',9]],
    [['onset',1], ['brake',20], ['recognized',35]],
    [['onset',0], ['brake',10], ['brake',20]],
  ]) {
    const probe = fixture(t, events);
    await probe.ready;
    await assert.rejects(probe.go(() => {}), /voice-probe/);
  }
});
