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
  latest = "",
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
let view = "grouped",
  organizedTid = null;
const expanded = new Set(),
  drafts = new Map();
const current = () => catalog?.threads.find((t) => t.id === state.thread);
const projectTitle = (t) =>
  catalog.projects.find((p) => p.id === t?.project)?.name || "未归类";
function row(t, grouped) {
  const btn = node(
    "button",
    "thread" + (t.id === state.thread ? " active" : ""),
  );
  btn.innerHTML = icon("chat");
  const label = node("div", "threadName");
  label.append(node("span", "", t.title));
  const day = new Date(t.time * 1000).toLocaleDateString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
  });
  if (!grouped)
    label.append(
      node(
        "small",
        "",
        (t.archived ? "归档 · " : "") + projectTitle(t) + " · " + day,
      ),
    );
  btn.append(label);
  btn.title = t.title + " · " + t.cwd;
  btn.onclick = () =>
    guard(async () => {
      if (state.thread !== t.id) {
        if (
          state.bound &&
          !confirm(
            "飞书也将切换到「" + t.title + "」，权限将恢复只读。是否继续？",
          )
        )
          return;
        await api("settings", {
          thread: t.id,
          write: false,
          confirm: state.bound,
        });
        await sync(true);
      }
      menu(false);
    });
  return btn;
}
function renderList() {
  const filter = $("filter").value.trim().toLowerCase();
  const entries = catalog.threads.filter((t) =>
    filter
      ? (t.title + " " + projectTitle(t)).toLowerCase().includes(filter)
      : t.archived === (view === "archive"),
  );
  const grouped = view === "grouped" && !filter;
  for (const btn of $("views").children)
    btn.classList.toggle("chosen", !filter && btn.dataset.view === view);
  $("caption").textContent = filter
    ? "搜索结果"
    : grouped
      ? "本机项目"
      : view === "all"
        ? "全部对话"
        : "已归档";
  $("count").textContent = entries.length + " 条";
  $("addProject").hidden = !grouped;
  const list = $("list");
  list.replaceChildren();
  if (grouped) {
    for (const p of catalog.projects) {
      const items = entries.filter((t) => t.project === p.id),
        open = expanded.has(p.id);
      const head = node("button", "group");
      head.innerHTML = icon(open ? "down" : "right") + icon("folder");
      head.setAttribute("aria-expanded", open);
      head.title = p.roots.join(" · ") || p.name;
      head.append(node("span", "", p.name), node("small", "", items.length));
      head.onclick = () => {
        if (open) expanded.delete(p.id);
        else expanded.add(p.id);
        renderList();
      };
      list.append(head);
      if (open) {
        const box = node("div", "branches");
        items.forEach((t) => box.append(row(t, true)));
        if (!items.length) box.append(node("small", "empty", "暂无对话"));
        list.append(box);
      }
    }
  } else {
    entries.forEach((t) => list.append(row(t, false)));
    if (!entries.length)
      list.append(node("p", "note", filter ? "未找到相关对话" : "暂无对话"));
  }
}
for (const btn of $("views").children)
  btn.onclick = () => {
    if (!catalog) return;
    $("filter").value = "";
    view = btn.dataset.view;
    renderList();
  };
function organize(create) {
  if (!catalog) return;
  organizedTid = state.thread;
  $("organizeTitle").textContent = create ? "新建 Codex 项目" : "移动到项目";
  $("newFields").hidden = $("newFields").disabled = !create;
  $("moveFields").hidden = $("moveFields").disabled = create;
  $("saveProject").textContent = create ? "创建项目" : "确认移动";
  $("newName").value = "";
  $("newRoot").value = state.cwd || "";
  if (!create) {
    const t = current();
    if (!t) return;
    $("moveInfo").textContent =
      projectTitle(t) + " / " + t.title + " · " + t.cwd;
    $("destination").replaceChildren(new Option("选择项目", ""));
    for (const p of catalog.projects)
      if (p.id !== "other" && p.id !== t.project)
        $("destination").append(new Option(p.name, p.id));
  }
  openDialog("organize");
}
$("projectForm").onsubmit = (e) => {
  e.preventDefault();
  guard(async () => {
    $("saveProject").disabled = true;
    try {
      let id = $("destination").value;
      if (!$("newFields").disabled) {
        id = (
          await api("project", {
            name: $("newName").value,
            root: $("newRoot").value,
          })
        ).id;
      } else {
        if (organizedTid !== state.thread)
          throw Error("对话已切换，请重新选择。");
        await api("move", { thread: organizedTid, project: id });
      }
      view = "grouped";
      $("filter").value = "";
      expanded.add(id);
      openDialog();
      await reload();
      notify("已更新 Codex 项目");
    } finally {
      $("saveProject").disabled = false;
    }
  });
};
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
  if (log?.cursor) {
    const btn = node("button", "history", "加载更早消息");
    btn.onclick = () =>
      guard(async () => {
        btn.disabled = true;
        try {
          const saved = log,
            page = await api(
              "messages?cursor=" + encodeURIComponent(saved.cursor),
            );
          if (log !== saved || page.thread !== state.thread) return;
          log = {
            ...saved,
            messages: [...page.messages, ...saved.messages],
            cursor: page.cursor,
          };
          renderLog(true);
        } finally {
          btn.disabled = false;
        }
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
    !state.job &&
    (!log || current()?.archived || log.pending || !$("prompt").value.trim());
  btn.innerHTML = icon(state.job ? "stop" : "send");
  btn.ariaLabel = state.job ? "停止任务" : "发送";
}
function renderState() {
  $("activeModel").querySelector("span").textContent=state.modelLabel||"模型与额度";
  const selected = catalog.threads.find((t) => t.id === state.thread);
  $("name").textContent = $("target").textContent =
    selected?.title || "请选择对话";
  $("projectName").textContent = selected
    ? projectTitle(selected) + (selected.archived ? " · 已归档" : "")
    : "本机";
  $("path").textContent = $("cwd").textContent = selected?.cwd || state.cwd;
  $("path").title = state.cwd;
  $("moveButton").hidden = !selected || selected.archived;
  $("moveButton").disabled = !!state.job;
  $("prompt").disabled = $("mode").disabled = !!selected?.archived;
  $("prompt").placeholder = selected?.archived
    ? "已归档，仅供浏览"
    : "给 Codex 发消息，继续当前研究…";
  const bot =
    state.bound && state.feishu === "online"
      ? "已绑定"
      : statusNames[state.feishu];
  $("botState").textContent = bot;
  $("channel").querySelector("span").textContent = "飞书" + bot;
  $("setupLabel").textContent =
    state.feishu === "off" ? "接入飞书" : "管理飞书";
  $("fullNotice").hidden = !state.fullAvailable;
  $("remoteFull").hidden = !state.feishuFull;
  $("mode").querySelector("span").textContent = state.feishuFull ? "网页只读 · 飞书完整访问" : state.write
    ? "工作区写入"
    : "只读沙箱";
  $("mode").classList.toggle("write", state.write || state.feishuFull);
  $("connection").className = "status ok";
  $("connection").title = state.runtime || "";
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
  if (next.thread && next.thread !== prev.thread && !force)
    catalog = await api("catalog");
  if (seq !== syncId) return;
  state = next;
  if ($("permissions").open && state.epoch !== prev.epoch) $("permissions").close();
  const changed = state.thread !== prev.thread;
  if (changed) {
    if (prev.thread) drafts.set(prev.thread, $("prompt").value);
    $("prompt").value = drafts.get(state.thread) || "";
    $("code").textContent = "";
    log = null;
    latest = "";
    $("history").replaceChildren();
    $("live").replaceChildren();
    $("send").disabled = true;
    const t = current();
    if (t) {
      expanded.add(t.project);
      view = t.archived ? "archive" : "grouped";
      $("filter").value = "";
    }
  }
  if (changed || force) renderList();
  if (
    state.thread &&
    (changed ||
      force ||
      !log ||
      (!state.job &&
        (prev.job || log.pending || Date.now() - lastCheck > 15000)))
  ) {
    const fresh = await api("messages");
    if (seq !== syncId || fresh.thread !== state.thread) return;
    lastCheck = Date.now();
    const key = JSON.stringify(fresh);
    if (force || changed || prev.job || key !== latest) {
      latest = key;
      log = fresh;
      renderLog(older);
    }
  } else if (changed) {
    log = null;
    renderLog();
  }
  renderState();
  if (changed || force) bottom();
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
  if (!catalog.projects) throw Error("请重启工作台服务以使用项目视图。");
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
let panelBusy=false;
async function panelRequest(value){
  if (panelBusy) return;
  panelBusy=true;
  const target=$("phoneCard");
  if (!$("panel").open){
    openDialog("panel");
    target.replaceChildren(node("p","note","正在读取本机 Codex 设置和额度…"));
  }
  target.setAttribute("aria-busy","true");
  try{
    const params=value?{nonce:value.menu,key:value.choice}:{};
    let result=await api("panel",params);
    if(result.confirm){
      if(!confirm("切换也会改变飞书目标对话，并重置为只读。是否继续？"))return;
      result=await api("panel",{...params,confirm:true});
    }
    const card=result.card;
    target.replaceChildren(node("div","panelHead",card.header.title.content));
    const control=spec=>{
      const b=node("button",spec.type==="primary"?"highlight":"",spec.text.content);
      b.onclick=()=>guard(()=>panelRequest(spec.value));
      return b;
    };
    for (const part of card.elements){
      if(part.tag==="hr"){target.append(node("hr"));continue}
      const row=node("div","part "+part.tag);
      if(part.text)row.append(node("span","",part.text.content));
      if(part.extra)row.append(control(part.extra));
      if(part.actions)part.actions.forEach(spec=>row.append(control(spec)));
      if(part.elements)row.append(node("small","",part.elements.map(e=>e.content).join(" ")));
      target.append(row);
    }
    $("panel").scrollTop=0;
    await sync();
  }catch(error){
    if(!value)target.replaceChildren(node("p","note error",error.message));
    throw error;
  }finally{panelBusy=false;target.removeAttribute("aria-busy")}
}
const actions = {
  panel:()=>panelRequest(),
  menu: () => menu($("veil").hidden),
  reload,
  create: () => organize(true),
  move: () => organize(false),
  help: () => openDialog("help"),
  close: () => openDialog(),
  setup: () => openDialog("setup"),
  mode: () => {
    $("permissions").dataset.epoch = state.epoch;
    $("permissionPath").textContent = "执行目录 · " + state.cwd;
    openDialog("permissions");
  },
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
    await api("settings", {
      thread: state.thread,
      epoch: Number($("permissions").dataset.epoch),
      write: action === "write",
    });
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
