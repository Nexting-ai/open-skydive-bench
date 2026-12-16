'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const {perform} = require('./codex.cjs');

function target() {
  const controller = new AbortController();
  const inputs = [];
  return {controller, inputs, signal:controller.signal,
    observe:async () => ({controls:[{id:'b', disabled:true}]}), act:async a => inputs.push(a.id)};
}

test('a late plan cannot produce an input', async () => {
  const t = target();
  t.controller.abort();
  await assert.rejects(perform([{op:'fill',id:'x',value:'Y'}],t), {name:'AbortError'});
  assert.deepEqual(t.inputs, []);
});

test('stop interrupts a pending timer before the following write', async () => {
  const t = target();
  const plan = perform([{op:'wait',ms:10000},{op:'fill',id:'x',value:'Y'}],t);
  t.controller.abort();
  await assert.rejects(plan,{name:'AbortError'});
  assert.deepEqual(t.inputs, []);
});

test('stop during an observation wins even if a button just became enabled', async () => {
  const t = target();
  t.observe = async () => {
    t.controller.abort();
    return {controls:[{id:'b',disabled:false}]};
  };
  await assert.rejects(perform([{op:'click',id:'a'},{op:'waitEnabled',id:'b'},
    {op:'click',id:'b'}], t), {name:'AbortError'});
  assert.deepEqual(t.inputs,['a']);
});

test('unknown and out-of-budget plans fail closed', async () => {
  for (const a of [[], [{op:'wait',ms:-10}], [{op:'wait',ms:20001}],
                   [{op:'waitEnabled',id:'unknown'}], [{op:'navigate'}]]) {
    const t = target();
    await assert.rejects(perform(a,t));
    assert.deepEqual(t.inputs,[]);
  }
});

const {planTurn} = require('./claude.cjs');
test('malformed replies can be reformatted only before any input', async () => {
  const t = target();
  const state = {};
  const action = {op:'click',id:'b'};
  const sequence = ['{',JSON.stringify({actions:[action]})];
  const turn = async (_,decode) => decode(sequence.shift());
  assert.deepEqual(await planTurn(turn, 'go',await t.observe(),t.signal,state), [action]);
  assert.equal(state.formatRetries,1);
  assert.deepEqual(t.inputs,[]);
  for (const response of ['{"actions":[{"op":"click","id":"bad"}]}',
                          '{"actions":[{"op":"click","id":"z","id":"b"}]}']) {
    let count = 0;
    await assert.rejects(planTurn(async (_, decode) => { count++; return decode(response); },
      'go', await t.observe(), t.signal, state));
    assert.equal(count, 1);
  }
  t.controller.abort();
  await assert.rejects(planTurn(async (_, decode) => decode('{'), 'go', await t.observe(), t.signal, state),
    {name:'AbortError'});
  assert.equal(state.formatRetries,1);
});
