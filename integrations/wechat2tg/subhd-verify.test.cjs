const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

function page(accounts, authenticated = true) {
  const requests = [];
  const elements = {};
  const element = selector => elements[selector] ||= {
    value: "", disabled: true, hidden: true,
    addEventListener(name, callback) { this[name] = callback; }
  };
  vm.runInNewContext(fs.readFileSync(__dirname + "/subhd-verify.js", "utf8"), {
    URLSearchParams, location: {hash: "#sid=test123&code=999&username=gh_wrong"},
    document: {querySelector: element},
    sessionStorage: {getItem: () => authenticated ? "fixture" : null},
    localStorage: {getItem: () => null},
    fetch: async (url, init) => {
      requests.push([url, init]);
      return {ok: true, status: 200, json: async () => url.endsWith("/send")
        ? {sent: true, username: "gh_right"} : {accounts}};
    },
  });
  return {requests, elements, async enter(code) {
    elements["#code"].value = code;
    elements["#code"].input();
    await elements["#send"].click();
  }};
}
const match = {name: "火星研究社", username: "gh_right"};
test("only an explicit click sends the typed digits to the exact followed account", async () => {
  const x = page([match]);
  assert.equal(x.requests.length, 0);
  assert.equal(x.elements["#resource"].href, "https://subhd.me/a/test123");
  await x.enter("abc");
  assert.equal(x.requests.length, 0);
  await x.enter("001234");
  assert.deepEqual(JSON.parse(x.requests[1][1].body), {username: "gh_right", message: "001234"});
  await x.enter("001234");
  assert.equal(x.requests.length, 2);
});
test("no send with missing login or ambiguous recipient", async () => {
  for (const x of [page([], false), page([]), page([match, {...match, username: "gh_other"}])]) {
    await x.enter("1234");
    assert.ok(!x.requests.some(([url]) => url.endsWith("/send")));
  }
});
