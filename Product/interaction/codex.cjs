'use strict';

// This adapter never receives page handles, fixture files, answer keys or stage names.
// It gets one visible DOM observation per turn. All actions pass through driver.cjs.
const {spawn} = require('node:child_process');
const {createInterface} = require('node:readline');
const {once} = require('node:events');
const {setTimeout: sleep} = require('node:timers/promises');
const {runSuite} = require('./driver.cjs');
const path = require('node:path');

async function perform(plan, {act, observe, signal}) {
  if (!Array.isArray(plan) || !plan.length || plan.length > 8) throw Error('plan');
  for (const a of plan) {
    signal.throwIfAborted();
    switch (a.op) {
      case 'wait':
        if (!Number.isInteger(a.ms) || a.ms < 1 || a.ms > 20000) throw Error('wait');
        await sleep(a.ms, null, {signal});
        break;
      case 'waitEnabled':
        for (;;) {
          signal.throwIfAborted();
          const control = (await observe()).controls.find(c => c.id === a.id);
          if (!control) throw Error('missing');
          if (!control.disabled) break;
          await sleep(75, null, {signal});
        }
        break;
      case 'fill': case 'click':
        await act(a);
        break;
      default: throw Error('action');
    }
  }
}

function adapter(bin, report) {
  const child = spawn(bin, ['--interaction-codex'], {stdio:['pipe','pipe','inherit']});
  const lines = createInterface({input:child.stdout})[Symbol.asyncIterator]();
  const closed = once(child, 'close');
  const state = {turns:0, discarded:0, aborted:0};
  report.push(state);
  let broken = false;
  child.stdin.on('error', () => { broken = true; });
  // Drain an obsolete reply before continuing this same thread. A late
  // inference can never become the answer to the next input.
  async function agent(input) {
    const {prompt, signal, observe} = input;
    const observation = await observe();
    signal.throwIfAborted();
    if (broken || child.exitCode !== null) throw Error('exit');
    child.stdin.write(JSON.stringify({prompt, observation}) + '\n');
    state.turns++;
    const {done, value} = await lines.next();
    if (done) throw Error('no reply');
    const {model, actions} = JSON.parse(value);
    if (typeof model !== 'string' || !/^[a-z0-9.-]{1,60}$/.test(model)
        || (state.model && state.model !== model)) throw Error('model');
    state.model = model;
    if (signal.aborted) state.discarded++;
    try { await perform(actions, input); }
    catch (error) {
      if (signal.aborted && error.name === 'AbortError') state.aborted++;
      throw error;
    }
  }
  agent.close = async function () {
    child.stdin.end();
    const timer = setTimeout(() => child.kill(), 3000);
    try {
      const [code] = await closed;
      if (code !== 0 || broken || !state.model) throw Error('incomplete');
    } finally { clearTimeout(timer); }
  };
  return agent;
}

module.exports = {perform};
if (require.main === module) {
  const [binary, form, lamps] = process.argv.slice(2);
  if (!binary || !form || !lamps || process.argv.length !== 5) {
    console.error('Usage: node codex.cjs PATH_TO_DirectRealtimeProbe FORM_HTML LAMPS_HTML');
    process.exitCode = 2;
  } else {
    const report = [];
    runSuite(form, lamps, () => adapter(path.resolve(binary), report)).then(trace => {
      console.log(JSON.stringify(trace));
      console.error(JSON.stringify({adapter:'codex', sessions:report}));
      if (Object.values(trace.cases).some(c => c.failures || c.blocked)) process.exitCode = 1;
    }).catch(() => { console.error('Codex run failed'); process.exitCode = 1; });
  }
}
