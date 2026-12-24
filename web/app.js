"use strict";
const $ = (id) => document.getElementById(id);
const paths = {
  link: "M10 13a5 5 0 0 0 7 0l4-4a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-4 4a5 5 0 0 0 7 7l2-2",
  menu: "M4 6h16M4 12h16M4 18h16",
  close: "M6 6l12 12M6 18 18 6",
  right: "m9 6 6 6-6 6",
  down: "m6 9 6 6 6-6",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM15 15l6 6",
  folder: "M2 7V5a1 1 0 0 1 1-1h6l3 3h9a1 1 0 0 1 1 1v11H2ZM2 10h20",
  chart: "M3 3v17h18M7 15l4-5 4 2 6-8",
  pulse: "M2 12h5l3-8 4 16 3-8h5",
  scope: "M21 12a9 9 0 1 1-9-9M16 12a4 4 0 1 1-4-4M12 12l9-9M17 3v4h4",
  pc: "M3 4h18v13H3ZM12 17v4M8 21h8",
  panel: "M3 4h18v16H3ZM9 4v16",
  send: "M12 20V4m-7 7 7-7 7 7",
  stop: "M5 5h14v14H5Z",
  chat: "M3 5q0-2 2-2h14q2 0 2 2v11q0 2-2 2H9l-6 4Z",
  book: "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5Q17 3 12 6v14",
  edit: "m4 16 12-12 4 4-12 12-5 1zM13 7l4 4",
  shield: "M12 2 3 6v5q0 7 9 11 9-4 9-11V6ZM8 12l3 3 5-6",
  refresh: "M20 10a8 8 0 1 0-1 7M20 4v6h-6",
};
function icon(k) {
  return (
    '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="' +
    paths[k] +
    '"/></svg>'
  );
}
document
  .querySelectorAll("[data-i]")
  .forEach((n) => (n.innerHTML = icon(n.dataset.i)));
function draw() {
  const points = (x, y) => [
    x + 65 * y,
    117 +
      y * 36 -
      80 * Math.exp(-(((x - 348 + y * 105) / 85) ** 2)) -
      36 * Math.exp(-(((x - 160 - y * 30) / 65) ** 2)) +
      9 * Math.sin(x / 35 + y * 5),
  ];
  let art = "";
  for (let i = 0; i <= 29; i++) {
    let d = "";
    for (let x = 0; x < 535; x += 4)
      d += (x ? "L" : "M") + points(x, i / 29).join(",");
    art +=
      '<path d="' +
      d +
      '" stroke="#5379ed" fill="none" stroke-width=".85" opacity="' +
      (0.27 + i * 0.012) +
      '"/>';
  }
  for (let x = 0; x < 530; x += 12) {
    let d = "";
    for (let i = 0; i <= 29; i++)
      d += (i ? "L" : "M") + points(x, i / 29).join(",");
    art +=
      '<path d="' +
      d +
      '" stroke="#668af6" fill="none" stroke-width=".7" opacity=".32"/>';
  }
  art +=
    '<path d="M98 122 Q174 19 317 32 T512 14" fill="none" stroke="#6177e6" stroke-dasharray="4 5"/>';
  for (const [x, y] of [
    [161, 66],
    [317, 32],
    [454, 28],
  ]) {
    art +=
      '<circle cx="' +
      x +
      '" cy="' +
      y +
      '" r="11" fill="#5d74ff" opacity=".13"/><circle cx="' +
      x +
      '" cy="' +
      y +
      '" r="4.5" stroke="white" stroke-width="2" fill="#4664eb"/>';
  }
  $("terrain").innerHTML = art;
}
draw();

let catalog,
  state = {},
  log,
  limit = 12,
  locked = false,
  timer,
  codeTimer,
  syncId = 0,
  lastCheck = 0;
const statusNames = {
  off: "未接入",
  starting: "连接中",
  online: "待绑定",
  retry: "重连中",
  failed: "连接失败",
};
const node = (tag, cls = "", text = "") => {
  const n = document.createElement(tag);
  n.className = cls;
  n.textContent = text;
  return n;
};
function notify(message) {
  const tip = $("toast");
  (document.querySelector("dialog[open]") || document.body).append(tip);
  tip.textContent = message;
  tip.hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => (tip.hidden = true), 4500);
}
async function api(name, data) {
  const opt = { headers: { "X-Desk": "local" } };
  if (data) {
    opt.method = "POST";
    opt.headers["Content-Type"] = "application/json";
    opt.body = JSON.stringify(data);
  }
  const res = await fetch("/api/" + name, opt);
  const body = await res.json();
  if (!res.ok) throw Error(body.detail || "请求失败");
  return body;
}
function renderList() {
  const filter = $("filter").value.trim().toLowerCase();
  const entries = catalog.threads.filter((t) =>
    t.title.toLowerCase().includes(filter),
  );
  $("count").textContent = entries.length;
  $("list").replaceChildren();
  entries.forEach((t) => {
    const btn = node("button", t.id === state.thread ? "active" : "");
    btn.innerHTML = icon("chat");
    btn.append(node("span", "", t.title));
    btn.title = t.title;
    btn.onclick = () =>
      guard(async () => {
        if (state.thread !== t.id) {
          await api("settings", { thread: t.id, write: false });
          limit = 12;
          log = null;
          $("prompt").value = "";
          await sync(true);
        }
        menu(false);
      });
    $("list").append(btn);
  });
  if (!entries.length)
    $("list").append(
      node("p", "note", filter ? "未找到相关对话" : "此目录没有 Codex 会话"),
    );
}
function inline(el, text) {
  for (const token of text.split(
    /(\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|\*\*[^*\n]+\*\*|\x60[^\x60]+\x60)/g,
  )) {
    const link = token.match(/^\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)$/);
    if (link) {
      const a = node("a", "", link[1]);
      a.href = link[2];
      a.target = "_blank";
      a.rel = "noreferrer noopener";
      el.append(a);
    } else if (token.startsWith("**") && token.endsWith("**"))
      el.append(node("strong", "", token.slice(2, -2)));
    else if (token.startsWith("\x60") && token.endsWith("\x60"))
      el.append(node("code", "", token.slice(1, -1)));
    else el.append(document.createTextNode(token));
  }
}
function markdown(text) {
  const el = node("div", "reply");
  let table, pre;
  for (let line of text.split("\n")) {
    if (line.startsWith("\x60\x60\x60")) {
      if (pre) pre = null;
      else {
        pre = node("pre");
        el.append(pre);
      }
      continue;
    }
    if (pre) {
      pre.append(document.createTextNode(line + "\n"));
      continue;
    }
    if (line.startsWith("|")) {
      if (/^[| :\-]+$/.test(line)) continue;
      if (!table) {
        table = node("table");
        el.append(table);
      }
      const row = table.insertRow();
      line
        .replace(/^\||\|$/g, "")
        .split("|")
        .forEach((cell) => inline(row.insertCell(), cell.trim()));
      continue;
    }
    table = null;
    if (!line.trim() || line === "---") continue;
    const n = node(/^#{1,5} /.test(line) ? "h3" : "p");
    inline(
      n,
      line
        .replace(/^#{1,5} /, "")
        .replace(/^- /, "• ")
        .replace(/^> /, ""),
    );
    el.append(n);
  }
  return el;
}
function message(m) {
  const human = m.role === "user",
    el = node("article", "msg" + (human ? " user" : ""));
  const date = m.time ? new Date(m.time * 1000) : null;
  const time = date
    ? date.toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "";
  if (human)
    el.append(
      node("div", "bubble", m.text),
      node("small", "", (m.source || "我") + "  " + time),
    );
  else {
    const author = node("div", "author");
    author.innerHTML = '<img src="/wing.svg" alt="">Codex';
    author.append(node("small", "", time));
    const reply = markdown(m.text);
    el.append(author, reply);
    if (m.text.length > 470 || m.text.split("\n").length > 10) {
      const more = node("button", "more", "展开回答 ↓");
      reply.classList.add("fold");
      more.onclick = () => {
        more.textContent = reply.classList.toggle("fold")
          ? "展开回答 ↓"
          : "收起回答 ↑";
      };
      el.append(more);
    }
  }
  return el;
}
function bottom() {
  const s = $("stream");
  s.scrollTop = s.scrollHeight;
}
function renderLog(older = false) {
  const box = $("history"),
    s = $("stream"),
    oldHeight = s.scrollHeight,
    top = s.scrollTop;
  box.replaceChildren();
  if (log?.more) {
    const btn = node("button", "history", "加载更早消息");
    btn.onclick = () =>
      guard(async () => {
        limit += 12;
        await sync(true, true);
      });
    box.append(btn);
  }
  log?.messages.forEach((m) => box.append(message(m)));
  if (log && !log.messages.length)
    box.append(node("p", "note", "还没有可展示的文本消息。"));
  renderLive();
  if (older) s.scrollTop = top + s.scrollHeight - oldHeight;
  else bottom();
}
function renderLive() {
  const box = $("live");
  box.replaceChildren();
  if (state.job) {
    if (log?.messages.at(-1)?.text !== state.job.text)
      box.append(message({ role: "user", ...state.job }));
    box.append(
      node(
        "div",
        "note",
        "Codex 正在处理 · " + (state.job.preview || state.job.source),
      ),
    );
  } else if (state.error) box.append(node("p", "note error", state.error));
  else if (log?.pending)
    box.append(node("div", "note", "桌面端可能仍在处理，结束后将自动刷新。"));
}
function setButton() {
  const btn = $("send");
  btn.disabled =
    !state.job && (!log || log.pending || !$("prompt").value.trim());
  btn.innerHTML = icon(state.job ? "stop" : "send");
  btn.ariaLabel = state.job ? "停止任务" : "发送";
}
function renderState() {
  const selected = catalog.threads.find((t) => t.id === state.thread);
  $("name").textContent = $("target").textContent =
    selected?.title || "请选择对话";
  const bot =
    state.bound && state.feishu === "online"
      ? "已绑定"
      : statusNames[state.feishu];
  $("botState").textContent = bot;
  $("channel").querySelector("span").textContent = "飞书" + bot;
  $("setupLabel").textContent =
    state.feishu === "off" ? "接入飞书" : "管理飞书";
  $("mode").querySelector("span").textContent = state.write
    ? "工作区写入"
    : "只读沙箱";
  $("mode").classList.toggle("write", state.write);
  $("connection").className = "status ok";
  $("connection").textContent = state.job ? "Codex 处理中" : "Codex 已连接";
  $("auth").hidden = !["failed", "off"].includes(state.feishu);
  $("disconnect").hidden = !$("auth").hidden;
  $("warning").textContent =
    state.warning ||
    {
      starting: "正在加载飞书 SDK，首次启动可能需要一两分钟。",
      retry: "暂时无法建立长连接，正在重试。请检查网络及应用凭证。",
    }[state.feishu] ||
    (state.feishu === "failed" ? "请核对凭证、网络及应用状态后重试。" : "");
  $("pair").disabled =
    state.feishu !== "online" || state.bound || !state.thread;
  $("pair").textContent = state.bound ? "已绑定你的飞书账号" : "生成绑定指令";
  if (state.bound || state.feishu !== "online") $("code").textContent = "";
  setButton();
}
async function sync(force = false, older = false) {
  const prev = state;
  const seq = ++syncId;
  const next = await api("state");
  if (seq !== syncId) return;
  if (!catalog.threads.some((t) => t.id === next.thread) && next.thread)
    catalog = await api("catalog");
  state = next;
  const changed = state.thread !== prev.thread;
  if (changed) $("code").textContent = "";
  if (changed || force) renderList();
  if (
    state.thread &&
    (changed ||
      force ||
      !log ||
      (!state.job &&
        (prev.job || log.pending || Date.now() - lastCheck > 15000)))
  ) {
    const fresh = await api("messages?limit=" + limit);
    if (seq !== syncId || fresh.thread !== state.thread) return;
    lastCheck = Date.now();
    if (
      force ||
      changed ||
      prev.job ||
      JSON.stringify(fresh) !== JSON.stringify(log)
    ) {
      log = fresh;
      renderLog(older);
    }
  } else if (changed) {
    log = null;
    renderLog();
  }
  renderState();
  if (
    JSON.stringify(prev.job) !== JSON.stringify(state.job) ||
    prev.error !== state.error
  ) {
    renderLive();
    bottom();
  }
}
async function reload() {
  catalog = await api("catalog");
  $("host").textContent = catalog.host;
  $("cwd").textContent = $("path").textContent = catalog.cwd;
  await sync(true);
}
async function guard(fn) {
  try {
    await fn();
  } catch (e) {
    if (!catalog || e instanceof TypeError) {
      $("connection").textContent = "连接异常";
      $("connection").className = "status";
      $("name").textContent = "无法读取会话";
      $("live").replaceChildren(
        node("p", "note error", e.message + " · 请检查本地服务后点击刷新。"),
      );
    }
    notify(e.message);
  }
}
function menu(show) {
  $("sidebar").classList.toggle("open", show);
  $("veil").hidden = !show;
}
function openDialog(name) {
  menu(false);
  document.querySelector("dialog[open]")?.close();
  if (name) {
    $(name).showModal();
    $(name).scrollTop = 0;
  }
}
const actions = {
  menu: () => menu($("veil").hidden),
  reload,
  help: () => openDialog("help"),
  close: () => openDialog(),
  setup: () => openDialog("setup"),
  mode: () => openDialog("permissions"),
  disconnect: async () => {
    await api("disconnect", {});
    await sync();
  },
  pair: async () => {
    const result = await api("pair", {});
    $("code").replaceChildren(
      node("code", "", "/bind " + result.code),
      "  5 分钟有效，仅限一次。",
    );
    clearTimeout(codeTimer);
    codeTimer = setTimeout(
      () => ($("code").textContent = "已过期，请重新生成。"),
      300000,
    );
  },
};
for (const action of ["read", "write"])
  actions[action] = async () => {
    await api("settings", { thread: state.thread, write: action === "write" });
    openDialog();
    await sync();
  };
document
  .querySelectorAll("[data-act]")
  .forEach((b) => (b.onclick = () => guard(actions[b.dataset.act])));
document.querySelectorAll("[data-prompt]").forEach(
  (b) =>
    (b.onclick = () => {
      if (!catalog) return;
      $("prompt").value = catalog.quick[b.dataset.prompt];
      $("prompt").focus();
      setButton();
    }),
);
$("veil").onclick = () => menu(false);
$("filter").oninput = () => {
  if (catalog) renderList();
};
$("prompt").oninput = setButton;
$("prompt").onkeydown = (e) => {
  if (
    e.key === "Enter" &&
    !e.shiftKey &&
    !e.isComposing &&
    matchMedia("(min-width:821px)").matches
  ) {
    e.preventDefault();
    if (!state.job && !$("send").disabled) $("compose").requestSubmit();
  }
};
document.onkeydown = (e) => {
  if (e.key === "Escape") menu(false);
  if (
    e.key === "/" &&
    !document.querySelector("dialog[open]") &&
    !["INPUT", "TEXTAREA"].includes(e.target.tagName)
  ) {
    e.preventDefault();
    if (innerWidth <= 820) menu(true);
    $("filter").focus();
  }
};
$("auth").onsubmit = (e) => {
  e.preventDefault();
  guard(async () => {
    $("connect").disabled = true;
    try {
      await api("connect", {
        app: $("appId").value.trim(),
        secret: $("secret").value.trim(),
      });
      await sync();
    } finally {
      $("secret").value = "";
      $("connect").disabled = false;
    }
  });
};
$("compose").onsubmit = (e) => {
  e.preventDefault();
  guard(async () => {
    if (locked) return;
    locked = true;
    try {
      if (state.job) await api("stop", {});
      else {
        await api("send", { thread: state.thread, text: $("prompt").value });
        $("prompt").value = "";
      }
      await sync();
    } finally {
      locked = false;
    }
  });
};
async function poll() {
  if (!locked && !document.hidden) await guard(catalog ? () => sync() : reload);
  setTimeout(poll, state.job ? 1300 : 4000);
}
poll();
