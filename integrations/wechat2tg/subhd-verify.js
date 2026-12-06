"use strict";

// Run on the authenticated wechat2tg origin. The fragment contains only the
// subtitle ID. Only a deliberate click can send the user-entered numeric text.
const sid = new URLSearchParams(location.hash.slice(1)).get("sid");
if (/^[A-Za-z0-9]{1,40}$/.test(sid || "")) {
  document.querySelector("#resource").href = "https://subhd.me/a/" + sid;
}
const recipient = "火星研究社";
const input = document.querySelector("#code");
const send = document.querySelector("#send");
const statusLine = document.querySelector("#status");
const attempted = new Set();
let busy = false;
function update() {
  send.disabled = busy || !/^[0-9]{1,12}$/.test(input.value) || attempted.has(input.value);
}
input.addEventListener("input", update);
send.addEventListener("click", async () => {
  if (send.disabled) return;
  const code = input.value;
  const key = sessionStorage.getItem("webui-access-token") || localStorage.getItem("webui-access-token");
  if (!key) {
    document.querySelector("#login").hidden = false;
    statusLine.textContent = "请先登录，再发送。";
    return;
  }
  busy = true;
  input.disabled = true;
  update();
  const headers = { "X-API-Key": key };
  try {
    const search = await fetch("/api/open/official/accounts?q=" + encodeURIComponent(recipient) + "&limit=20",
      { headers, cache: "no-store", redirect: "error" });
    if (search.status === 401) {
      document.querySelector("#login").hidden = false;
      throw new Error("登录已失效，请重新登录。");
    }
    if (!search.ok) throw new Error("无法查询公众号，请检查微信连接。");
    const { accounts } = await search.json();
    const matches = accounts.filter(a => (a.name === recipient || a.nickname === recipient)
      && /^gh_[A-Za-z0-9]+$/.test(a.username));
    if (matches.length !== 1) throw new Error("请先在微信中确认已关注 SubHD 页面指定的「火星研究社」。");
    attempted.add(code);
    statusLine.textContent = "正在发送…";
    const response = await fetch("/api/open/official/send", { method: "POST", redirect: "error",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ username: matches[0].username, message: code }) });
    const result = await response.json();
    if (!response.ok || result.sent !== true || result.username !== matches[0].username)
      throw new Error("未能确认发送结果。请先查看公众号会话，再决定是否重试。");
    input.value = "";
    statusLine.textContent = "微信已发送。请回到原 SubHD 下载页查看是否解锁。";
  } catch (error) {
    statusLine.textContent = error instanceof TypeError
      ? "连接中断。请先查看公众号会话确认发送结果。" : error.message;
  } finally {
    busy = false;
    input.disabled = false;
    update();
  }
});
