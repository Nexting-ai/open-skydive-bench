'use strict';

const {spawn} = require('node:child_process');
const {isAbsolute} = require('node:path');
const {createInterface} = require('node:readline');

// The probe reports audio-clock offsets. The host measures independently
// from the go signal to dispatch of cancellation, without waiting for model I/O.
function warmProbe(binary) {
  if (!isAbsolute(binary)) throw Error('probe-path');
  const child = spawn(binary, ['--voice-stop'], {stdio:['pipe','pipe','ignore']});
  const reader = createInterface({input:child.stdout});
  let phase = 'ready', timer, started, brake, marked;
  let accept, reject, done, fail;
  const ready = new Promise((ok, no) => { accept = ok; reject = no; });
  const result = new Promise((ok, no) => { done = ok; fail = no; });
  result.catch(() => {}); // The probe can exit between ready and go.
  const voice = {};
  function invalid() {
    clearTimeout(timer);
    if (phase === 'closed') return;
    phase = 'closed';
    const error = Error('voice-probe');
    reject(error);
    fail(error);
    if (child.exitCode === null && !child.killed) child.kill('SIGKILL');
  }
  function arm(ms) {
    clearTimeout(timer);
    timer = setTimeout(invalid, ms);
  }
  arm(30000);
  for (const stream of [child, child.stdin, reader]) stream.on('error', invalid);
  reader.on('line', line => {
    try {
      const row = JSON.parse(line);
      if (row.event !== phase) return invalid();
      if (phase === 'ready') {
        phase = 'waiting';
        clearTimeout(timer);
        accept();
        return;
      }
      if (!Number.isFinite(row.ms) || row.ms < 0) return invalid();
      if (phase === 'onset' && row.ms === 0) {
        phase = 'brake';
      } else if (phase === 'brake') {
        phase = 'recognized';
        voice.brake_ms = row.ms;
        voice.go_to_abort_ms = performance.now() - started;
        marked = Promise.resolve(brake());
        marked.catch(invalid);
      } else if (phase === 'recognized' && row.ms >= voice.brake_ms) {
        voice.recognized_ms = row.ms;
        phase = 'exit';
      } else invalid();
    } catch { invalid(); }
  });
  child.on('close', code => {
    if (code !== 0 || phase !== 'exit') return invalid();
    clearTimeout(timer);
    phase = 'closed';
    marked.then(() => done(voice), fail);
  });
  return {
    ready,
    go(onBrake) {
      if (phase !== 'waiting') throw Error('probe-not-ready');
      brake = onBrake;
      phase = 'onset';
      arm(15000);
      started = performance.now();
      child.stdin.end('go\n');
      return result;
    },
    close:invalid,
  };
}

module.exports = {warmProbe};
