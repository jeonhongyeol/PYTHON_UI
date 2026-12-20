// Run with node tests/google_dialog.cjs. No browser, model or network required.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(require.resolve("../web/app.js"), "utf8");
const provider = {value: "google"};
const calls = [];
let dialog;
const context = {
  googlePrevious: null,
  $: id => {
    assert.equal(id, "chatProvider");
    return provider;
  },
  document: {body: {append(d) { dialog = d; }}, createTextNode: text => text},
  node(tag, textContent) {
    return {
      tag, textContent, style: {}, setAttribute() {},
      append(...children) { this.children = children; },
      addEventListener(event, fn) { this[event + "Handler"] = fn; },
      showModal() { this.open = true; },
      close() { this.open = false; this.closeHandler(); },
      remove() {},
    };
  },
  async api(action) {
    calls.push(action);
    if (action === "google-preview") return {query: "masked", session: "1"};
    throw Error("스크립트 안내");
  },
};
vm.runInNewContext(source.slice(source.indexOf("async function askGoogle("),
  source.indexOf("function checkedMerge(")), context);

async function test() {
  const done = context.askGoogle({question: "질문"});
  await new Promise(resolve => setImmediate(resolve));
  const [accept, local] = dialog.children[4].children;
  assert.equal(accept.disabled, false);
  assert.equal(local.hidden, true);
  await Promise.all([accept.onclick(), accept.onclick()]);
  assert.match(dialog.children[5].textContent, /스크립트/);
  assert.equal(local.hidden, false);
  assert.equal(provider.value, "google");
  local.onclick();
  assert.equal(await done, null);
  assert.equal(provider.value, "local");
  assert.deepEqual(calls, ["google-preview", "google-answer"]);
}
test().catch(error => { console.error(error); process.exitCode = 1; });
