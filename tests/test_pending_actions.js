// Exercise action UI behavior without browser dependencies.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('web/app.js', 'utf8');
const fragment = source.slice(source.indexOf('let pendingActionBusy'), source.indexOf('async function consumeSSE'));
class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.handlers = {}; }
  appendChild(child) { child.parent = this; this.children.push(child); }
  setAttribute() {}
  remove() { if(this.parent) this.parent.children = this.parent.children.filter(c => c !== this); }
  addEventListener(name, callback) { this.handlers[name] = callback; }
  querySelectorAll(tag) { return this.children.flatMap(c => [...(c.tag === tag ? [c] : []), ...c.querySelectorAll(tag)]); }
}
async function main() {
  const messages = new Element('main'), sent = [];
  const action = {kind:'registration', ref:'abc123', detail:'preview', summary:'saved preview', confirm:'confirm abc123', cancel:'cancel request abc123'};
  let active = [action], release;
  const ctx = {document:{createElement:t=>new Element(t), getElementById:id=>messages.children.find(c=>c.id===id)},
    state:{currentChat:'one', streaming:false}, els:{messages}, LANG:'ar',
    api:async()=>({actions:active}), toast:()=>{}, selectOffice:()=>{}, addUserMsg:()=>({}),
    streamChat:async payload=>{sent.push(payload); await new Promise(resolve=>release=resolve);}};
  vm.createContext(ctx); vm.runInContext(fragment, ctx);
  await ctx.refreshPendingActions();
  assert.equal(messages.querySelectorAll('p')[0].textContent, 'saved preview');
  const [confirm] = messages.querySelectorAll('button');
  const first = confirm.handlers.click();
  await new Promise(resolve => setImmediate(resolve));
  await confirm.handlers.click();
  assert.equal(sent.length, 1, 'Repeated click must not submit twice');
  release(); await first; await ctx.refreshPendingActions();
  active = [];
  await messages.querySelectorAll('button')[0].handlers.click();
  assert.equal(sent.length, 1, 'Expired action must not be submitted');
  active = [action]; await ctx.refreshPendingActions();
  const stale = messages.querySelectorAll('button')[0];
  ctx.state.currentChat = 'two'; await stale.handlers.click();
  assert.equal(sent.length, 1, 'Old chat action must not be submitted');
  ctx.state.currentChat = 'one'; await ctx.refreshPendingActions();
  const cancel = messages.querySelectorAll('button')[1].handlers.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(sent[1].message, action.cancel);
  release(); await cancel;
  console.log('Pending-action UI checks passed');
}
main().catch(error=>{console.error(error); process.exitCode=1;});
