"use strict";
const $ = (s) => document.querySelector(s);
const panel = $("#panel"),
  main = $("#main");
const glyphs = {
  home: "M3 4h4v16H3z M10 4h3v16h-3z M16 5l3-1 3 15-3 1z",
  tasks: "M7 5H4v16h16V5h-3 M8 3h8v4H8z M8 13l3 3 5-5",
  loans: "M3 7h17l-4-4 M21 17H4l4 4",
  stats: "M4 20V9h3v11z M11 20V4h3v16z M18 20v-7h3v7z",
  ai: "M10 4c1 6 2 8 8 9-6 1-7 3-8 9-1-6-2-8-8-9 6-1 7-3 8-9z M19 2v6 M16 5h6",
  person: "M5 21v-2a6 5 0 0 1 6-5h2a6 5 0 0 1 6 5v2 M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0",
  plus: "M5 12h14M12 5v14",
  x: "M6 6l12 12M6 18L18 6",
  book: "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
  calendar: "M3 6h18v15H3z M7 3v5M17 3v5M3 11h18",
  right: "M9 5l7 7-7 7",
  down: "M5 9l7 7 7-7",
  arrow: "M3 12h17m-6-6 6 6-6 6",
  search: "M17 10A7 7 0 1 1 3 10a7 7 0 1 1 14 0M15 15l6 6",
  grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  list: "M4 6h.5M4 12h.5M4 18h.5M9 6h12M9 12h12M9 18h12",
  check: "M5 12l5 5 9-10",
  edit: "M4 16L17 3l4 4L8 20l-5 1zM14 6l4 4",
  trash: "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7",
  file: "M21 11L11 21A6 6 0 0 1 3 13L14 2a4 4 0 0 1 6 6L9 19a2 2 0 0 1-3-3L16 6",
  send: "M12 21V3m-7 7 7-7 7 7",
  save: "M12 3v12m-5-5 5 5 5-5M3 16v5h18v-5",
  sync: "M12 16V3M7 8l5-5 5 5M3 16v5h18v-5",
  star: "M12 2l3 7 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1z",
};
const icon = (n) =>
  `<svg width="18" height="18" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${glyphs[n]}"/></svg>`;
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"]/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c],
  );
const btn = (act, text, cls = "", ico = "", title = "") =>
  `<button type="button" data-go="${act}" class="${cls}" ${title ? 'aria-label="' + esc(title) + '" title="' + esc(title) + '"' : ""}>${ico ? icon(ico) : ""}${text}</button>`;
const empty = (s) => `<div class="empty">${s}</div>`;
const roles = { admin: "管理员", editor: "读者", viewer: "只读" };
const tabs = { home: "我的书架", tasks: "阅读计划", loans: "借阅管理", stats: "阅读统计" };
const nameOf = [
  "",
  "小王子",
  "瓦尔登湖",
  "飞鸟集",
  "海底两万里",
  "朝花夕拾",
  "月亮与六便士",
  "山月记",
  "鲁滨逊漂流记",
];
const stages = ["全部", "在读", "想读", "已读完"];
const phase = (b) => (b.page === b.pages ? 3 : b.page ? 1 : 2);
const pct = (a, b) => (b ? Math.round((a / b) * 100) : 0);
const bar = (n) => `<span class="bar"><i style="width:${n}%"></i></span>`;
let token = sessionStorage.getItem("shelf"),
  user,
  state,
  tab = "home",
  filter = 0,
  search = "",
  grid = true,
  timer;
const book = (id) => state.books.find((b) => b.id === id);
const task = (id) => state.tasks.find((t) => t.id === id);
const canEdit = () => user?.role !== "viewer";
const cover = (b) =>
  `<span class="jacket c${b.cover}">${nameOf[b.cover] === b.title ? `<img src="/static/cover${b.cover}.svg" alt="">` : `<span class="generic">${icon("book")}<b>${esc(b.title.slice(0, 24))}</b><small>${esc(b.author.slice(0, 14))}</small></span>`}</span>`;
const byDue = (a, b) => (a.due || "9999").localeCompare(b.due || "9999");
const day = (d) => (d ? Math.round((Date.parse(d) - Date.parse(state.today)) / 86400000) : null);
const date = (d) =>
  !d
    ? "不限期"
    : day(d) < 0
      ? "逾期 " + -day(d) + " 天"
      : day(d) === 0
        ? "今天"
        : day(d) === 1
          ? "明天"
          : d.slice(5).replace("-", "/");
const when = (d) => `<small class="date ${d && day(d) <= 0 ? "hot" : ""}">${date(d)}</small>`;
function notify(text) {
  const n = $("#notice");
  clearTimeout(timer);
  (panel.open ? panel : document.body).append(n);
  n.textContent = text;
  n.className = "on";
  timer = setTimeout(() => (n.className = ""), 3300);
}
function reset() {
  token = user = null;
  sessionStorage.removeItem("shelf");
  filter = 0;
  search = "";
  tab = "home";
  panel.close();
}
async function request(path, method = "GET", body = null, raw = false) {
  const headers = {};
  if (token) headers.Authorization = "Bearer " + token;
  if (body && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  const res = await fetch("/api/" + path, { method, headers, body, cache: "no-store" });
  if (!res.ok) {
    const msg = (await res.json().catch(() => ({}))).detail;
    if (res.status === 401 && token) {
      reset();
      main.innerHTML = "";
      await refresh();
      throw Error("登录已失效，请重新登录");
    }
    throw Error(typeof msg === "string" ? msg : "操作未完成，请检查输入并稍后再试");
  }
  return raw ? res : res.json();
}
async function refresh() {
  state = await request(token ? "state" : "showcase");
  render();
}
// 每次刷新都以服务端状态重建书架，不在浏览器缓存私人书单。
function render() {
  $("nav").innerHTML = Object.keys(tabs)
    .map((k) => btn(k, tabs[k], k === tab ? "active" : "", k))
    .join("");
  $("#account").innerHTML =
    btn("chat", "<span>读书助手</span>", "assistant", "ai", "读书助手") +
    (user
      ? btn("profile", `<strong>${esc(user.username)}</strong>${icon("down")}`, "profile", "person")
      : btn("login", "登录 / 注册", "outline", "person"));
  main.innerHTML = { home, tasks, loans, stats }[tab]();
  if (tab === "home") showBooks();
  $("#foot").innerHTML =
    (user ? btn("backup", "导入与导出", "", "save") : "当前展示示例书架，登录后可保存自己的阅读记录。") +
    "<span>拾光书架 · " +
    (user ? roles[user.role] : "访客") +
    "</span>";
}
function home() {
  const { books, tasks, today } = state,
    focus = books.find((b) => phase(b) === 1) || books.find((b) => phase(b) === 2);
  const planned = tasks.filter((t) => !t.done).sort(byDue);
  const dt = new Date(today + "T12:00:00");
  return `<div class="intro">
  <section class="hero">
   <img src="/static/reading.svg" alt="">
   <div class="eyebrow">${icon("calendar")}${dt.getMonth() + 1} 月 ${dt.getDate()} 日　星期${"日一二三四五六"[dt.getDay()]}</div>
   <h1>今天，读点什么？</h1>
   <p>${focus ? `《${esc(focus.title)}》 · 已读 ${focus.page} / ${focus.pages} 页` : "从一本想读的书开始吧。"}</p>
   ${focus ? btn("book:" + focus.id, (focus.page ? "继续阅读" : "开始阅读") + icon("arrow"), "primary", "book") : btn("new", "添加图书", "primary", "plus")}
  </section>
  <section class="card plan">
   <div class="apart"><h2>${icon("tasks")}近期计划</h2>${btn("tasks", "查看全部" + icon("right"), "muted")}</div>
   ${
     planned
       .slice(0, 3)
       .map((t) => taskRow(t, true))
       .join("") ||
     empty(tasks.length ? "计划已全部完成" : btn("newtask", "新建阅读计划", "outline", "plus"))
   }
  </section>
 </div>
 <div class="tools">
  <div class="filters">${stages.map((s, i) => btn("filter:" + i, `${s}<small>${i ? books.filter((b) => phase(b) === i).length : books.length}</small>`, filter === i ? "selected" : "")).join("")}</div>
  <div class="row actions"><label class="search">${icon("search")}<input type="search" id="search" value="${esc(search)}" placeholder="搜索书名、作者" aria-label="搜索书名、作者或分类"></label>
  <div class="switch">${btn("grid", "", grid ? "selected" : "", "grid", "网格显示")}${btn("list", "", grid ? "" : "selected", "list", "列表显示")}</div>
  ${canEdit() ? btn("new", "添加图书", "primary", "plus") : ""}</div>
 </div><div id="shelf"></div>`;
}
function showBooks() {
  const shelf = $("#shelf");
  shelf.className = grid ? "grid" : "listing";
  const result = state.books.filter(
    (b) =>
      (!filter || phase(b) === filter) &&
      [b.title, b.author, b.category].join(" ").toLowerCase().includes(search.trim().toLowerCase()),
  );
  shelf.innerHTML =
    result
      .map((b) => {
        const n = pct(b.page, b.pages),
          p = phase(b);
        return btn(
          "book:" + b.id,
          `<span class="stage tint${b.cover}">${cover(b)}${b.borrower ? '<span class="ribbon">借出</span>' : ""}</span>
    <span class="meta"><b>${esc(b.title)}</b><span>${esc(b.author) || "佚名"}</span></span>
    <span class="progress p${p}">${p === 1 ? bar(n) + n + "%" : (p === 3 ? icon("check") : "") + stages[p]}</span>`,
          "tile",
          "",
          b.title,
        );
      })
      .join("") ||
    empty(search || filter ? "没有匹配的书籍，换个条件试试。" : "书架还是空的，添加一本喜欢的书吧。");
}
function taskRow(t, mini = false) {
  return `<div class="taskrow ${t.done ? "done" : ""}">
 ${btn("toggle:" + t.id, t.done ? icon("check") : "", "tick", "", t.done ? "取消完成" : "标为完成")}
 ${btn("task:" + t.id, `<span>${esc(t.title)}</span>${mini ? "" : `<small>#${t.id}　${esc(book(t.book_id)?.title || "独立任务")} · ${t.due || "未设日期"}</small>`}`, "taskname")}
 ${t.done ? "<small>已完成</small>" : when(t.due)}
 ${mini ? "" : btn("task:" + t.id, "", "muted", canEdit() ? "edit" : "right", "任务详情")}</div>`;
}
const heading = (t, desc, action = "") =>
  `<div class="apart heading"><div><h1>${t}</h1><p>${desc}</p></div>${canEdit() ? action : ""}</div>`;
function tasks() {
  const open = state.tasks.filter((t) => !t.done).sort(byDue),
    done = state.tasks.filter((t) => t.done);
  return (
    heading(
      "阅读计划",
      `还剩 ${open.length} 个待办，已完成 ${done.length} 个。`,
      btn("newtask", "新增任务", "primary", "plus"),
    ) +
    [open, done]
      .map(
        (items, i) =>
          `<section class="card block"><h2>${i ? "已完成" : "待完成"} · ${items.length}</h2>${items.map((t) => taskRow(t)).join("") || empty("暂无任务")}</section>`,
      )
      .join("")
  );
}
function loans() {
  const out = state.books.filter((b) => b.borrower).sort(byDue);
  return (
    heading(
      "借阅管理",
      `共借出 ${out.length} 本，逾期 ${out.filter((b) => b.due && day(b.due) < 0).length} 本。`,
      btn("lend", "登记借出", "primary", "plus"),
    ) +
    `<section class="card block">${out.map((b) => `<div class="loan">${cover(b)}<div class="grow"><b>${esc(b.title)}</b><p>借给 ${esc(b.borrower)} · ${b.due ? b.due + " 前归还" : "未设归还日"}</p></div>${when(b.due)}${canEdit() ? btn("return:" + b.id, "归还", "outline") : ""}${btn("book:" + b.id, "", "muted", "right", "图书详情")}</div>`).join("") || empty("所有书都在架上")}</section>`
  );
}
function stats() {
  const { books, tasks } = state,
    read = books.reduce((sum, b) => sum + b.page, 0),
    done = tasks.filter((t) => t.done).length;
  const groups = new Map();
  books.forEach((b) => groups.set(b.category, (groups.get(b.category) || 0) + 1));
  const metric = ([label, v]) => `<div class="card metric">${label}<strong>${v}</strong></div>`;
  const chart = ([label, n]) =>
    `<div class="chart"><span>${esc(label)}</span>${bar(pct(n, books.length))}<b>${n} 本</b></div>`;
  return (
    heading("阅读统计", "根据当前书架的页码和任务完成情况实时计算。") +
    `<div class="metrics">${[
      ["收藏图书", books.length],
      ["累计已读页数", read],
      ["已读完", books.filter((b) => phase(b) === 3).length],
      ["任务完成率", tasks.length ? pct(done, tasks.length) + "%" : "—"],
    ]
      .map(metric)
      .join("")}</div>
 <div class="charts"><section class="block card"><h2>阅读进度</h2>${stages
   .slice(1)
   .map((s, i) => chart([s, books.filter((b) => phase(b) === i + 1).length]))
   .join("")}</section>
 <section class="card block"><h2>书籍分类</h2>${
   [...groups]
     .sort((a, b) => b[1] - a[1])
     .map(chart)
     .join("") || empty("暂无分类")
 }</section></div>`
  );
}

function modal(title, content, css = "") {
  document.body.append($("#notice"));
  panel.className = css;
  panel.innerHTML = `<div class="apart title"><h2 id="heading">${title}</h2>${btn("close", "", "muted", "x", "关闭")}</div>${content}`;
  if (!panel.open) panel.showModal();
  panel.scrollTop = 0;
}
function field(key, label, value = "", type = "text", extra = "") {
  return `<label>${label}<input type="${type}" name="${key}" value="${esc(value)}" ${extra}></label>`;
}
function form(action, body, save = "保存", left = "") {
  return `<form data-form="${action}">${body}<div class="bottom">${left}<span class="grow"></span>${btn("close", "取消", "outline")}<button class="primary" type="submit">${save}</button></div></form>`;
}
function auth(reg = false) {
  const string = reg ? "注册" : "登录";
  modal(
    string + "拾光书架",
    `<p>${reg ? "创建一个空白书架，记录自己的阅读进度。" : "登录后可管理自己的书籍和阅读任务。"}</p>` +
      form(
        reg ? "register" : "login",
        field(
          "username",
          "用户名",
          "",
          "text",
          'required minlength="3" maxlength="32" autocomplete="username" placeholder="3 至 32 位"',
        ) +
          field(
            "password",
            "密码",
            "",
            "password",
            `required minlength="8" maxlength="128" autocomplete="${reg ? "new" : "current"}-password" placeholder="至少 8 位"`,
          ),
        string,
        btn(reg ? "login" : "register", reg ? "已有账号" : "注册账号", "link"),
      ),
    "narrow",
  );
}
function profile() {
  modal(
    esc(user.username),
    `<p>当前角色 · ${roles[user.role]}</p><div class="menu">
 ${btn("backup", "导入与导出", "outline", "save")}
 ${user.role === "admin" ? btn("admin", "用户权限", "outline", "person") : ""}
 ${btn("logout", "退出登录", "outline danger", "loans")}</div>`,
    "narrow",
  );
}
async function admin() {
  const rows = await request("admin/users");
  modal(
    "用户权限",
    `<p>变更后，该用户需要重新登录。管理员也只能查看自己的书架。</p>` +
      rows
        .map(
          (u) =>
            `<form data-form="role:${u.id}" class="role"><b>${esc(u.username)}</b>
 <select aria-label="${esc(u.username)} 的权限" name="role" ${user.id === u.id ? "disabled" : ""}>${Object.entries(
   roles,
 )
   .map(([v, t]) => `<option value="${v}" ${v === u.role ? "selected" : ""}>${t}</option>`)
   .join("")}</select>
 <button class="outline" ${user.id === u.id ? "disabled" : ""}>保存</button></form>`,
        )
        .join(""),
  );
}
function detail(id) {
  const b = book(id);
  const info = `<div class="detail">${cover(b)}<div><h2>${esc(b.title)}</h2><p>${esc(b.author) || "佚名"} · ${esc(b.category)}</p>
 <p>${stages[phase(b)]} · ${b.page} / ${b.pages} 页</p>${bar(pct(b.page, b.pages))}</div></div>
 <div class="apart"><span>目标读完</span><b>${b.target || "暂无日期"}</b></div>
 <div class="apart"><span>借阅情况</span><b>${b.borrower ? "借给 " + esc(b.borrower) + (b.due ? " · " + b.due + " 还" : "") : "在架"}</b></div>
 ${b.note ? `<p class="note">${esc(b.note)}</p>` : ""}`;
  const actions =
    btn("edit:" + id, "编辑", "link", "edit") +
    btn((b.borrower ? "return:" : "lend:") + id, b.borrower ? "归还" : "借出", "link", "loans");
  modal(
    "图书详情",
    info +
      (canEdit()
        ? form(
            "progress:" + id,
            field("page", "当前读到第几页", b.page, "number", `required min="0" max="${b.pages}"`),
            "更新进度",
            actions,
          )
        : ""),
  );
}
function edit(id) {
  const b = book(id) || {};
  modal(
    id ? "编辑图书" : "添加图书",
    form(
      "book:" + id,
      field("title", "书名", b.title, "text", 'required maxlength="120"') +
        `<div class="pair">${field("author", "作者", b.author, "text", 'maxlength="80"')}${field("category", "分类", b.category, "text", 'maxlength="32" placeholder="未分类"')}
 ${field("pages", "总页数", b.pages, "number", 'required min="1" max="100000"')}${field("page", "已读页数", b.page || 0, "number", 'required min="0" max="100000"')}
 ${field("target", "计划读完", b.target, "date")}<label>封面色系<select name="cover">${["藏蓝", "湖绿", "橘红", "海蓝", "米黄", "松绿", "赤褐", "靛蓝"].map((t, i) => `<option value="${i + 1}" ${b.cover === i + 1 ? "selected" : ""}>${t}</option>`).join("")}</select></label></div>
 <label>读书笔记<textarea name="note" rows="3" maxlength="4000">${esc(b.note)}</textarea></label>`,
      "保存图书",
      id ? btn("removebook:" + id, "删除", "danger", "trash") : "",
    ),
  );
}
function pickBook(selected, all = true) {
  return `<label>关联图书<select name="book_id" ${all ? "" : "required"}>${all ? '<option value="">独立任务</option>' : ""}
 ${state.books
   .filter((b) => all || !b.borrower)
   .map(
     (b) =>
       `<option value="${b.id}" ${selected === b.id ? "selected" : ""}>${esc(b.title)} · ${esc(b.author)}</option>`,
   )
   .join("")}</select></label>`;
}
function editTask(id) {
  const t = task(id) || {};
  modal(
    id ? "任务详情 #" + id : "新增任务",
    form(
      "task:" + id,
      field("title", "任务名称", t.title, "text", 'required maxlength="160"') +
        pickBook(t.book_id) +
        field("due", "截止日期", id ? t.due : state.today, "date") +
        `<label class="row"><input type="checkbox" name="done" ${t.done ? "checked" : ""}>已完成</label>`,
      "保存任务",
      id ? btn("removetask:" + id, "删除", "danger", "trash") : "",
    ),
  );
}
function lend(id) {
  if (!state.books.some((b) => !b.borrower)) return notify("没有可以借出的图书");
  modal(
    "登记借出",
    form(
      "loan",
      pickBook(id, false) +
        field("borrower", "借阅人", "", "text", 'maxlength="64" required') +
        field("due", "预计归还日期", "", "date"),
      "确认借出",
    ),
  );
}
function confirmAction(act, id) {
  const title = act === "removetask" ? task(id).title : book(id).title;
  const label = act === "return" ? "归还" : "删除";
  modal(
    "确认" + label,
    form(
      act + ":" + id,
      `<p>确定${label}「${esc(title)}」吗？${act === "removebook" ? "关联任务将保留。" : ""}</p>`,
      "确认" + label,
    ),
    "narrow",
  );
}
async function saved(path, method, body, message = "已保存") {
  await request(path, method, body);
  panel.close();
  await refresh();
  notify(message);
}
async function go(action) {
  const [cmd, n] = action.split(":"),
    id = Number(n) || 0;
  if (cmd === "close") return panel.close();
  if (cmd === "login" || cmd === "register") return auth(cmd === "register");
  if (cmd === "filter" || cmd === "grid" || cmd === "list") {
    if (cmd === "filter") filter = id;
    else grid = cmd === "grid";
    return render();
  }
  if (Object.hasOwn(tabs, cmd)) {
    tab = cmd;
    render();
    window.scrollTo(0, 0);
    return;
  }
  if (cmd === "book") return detail(id);
  if (!user) return auth();
  if (cmd === "logout") {
    await request("auth/logout", "POST");
    reset();
    pending.clear();
    main.innerHTML = "";
    $("#account").innerHTML = "";
    return refresh();
  }
  if (cmd === "profile") return profile();
  if (cmd === "admin") return admin();
  if (["chat", "example", "confirm", "backup", "download", "attach"].includes(cmd))
    return extra(cmd, id);
  if (!canEdit()) {
    if (cmd === "task") {
      const t = task(id);
      return modal(
        "任务详情 #" + id,
        "<b>" +
          esc(t.title) +
          "</b><p>" +
          (t.done ? "已完成" : "待完成") +
          " · " +
          (t.due || "不限期") +
          "</p>",
      );
    }
    return notify("当前账号只有查看权限");
  }
  switch (cmd) {
    case "lend":
      return lend(id);
    case "edit":
    case "new":
      return edit(id);
    case "task":
    case "newtask":
      return editTask(id);
    case "toggle":
      return saved(
        "tasks/" + id,
        "PATCH",
        { done: !task(id).done },
        task(id).done ? "已恢复任务" : "阅读任务已完成",
      );
    case "removebook":
    case "removetask":
    case "return":
      return confirmAction(cmd, id);
  }
}
async function submit(f) {
  const [cmd, n] = f.dataset.form.split(":"),
    id = Number(n) || 0;
  const data = new FormData(f),
    d = Object.fromEntries(data);
  if (cmd === "login" || cmd === "register") {
    const result = await request("auth/" + cmd, "POST", d);
    token = result.token;
    user = result.user;
    sessionStorage.setItem("shelf", token);
    panel.close();
    filter = 0;
    search = "";
    await refresh();
    notify("欢迎，" + user.username);
    return;
  }
  if (cmd === "role") {
    await request("admin/users/" + id, "PATCH", d);
    await admin();
    notify("权限已更新");
    return;
  }
  if (cmd === "chat" || cmd === "import") return sendFile(cmd, data);
  if (cmd === "book") {
    d.page = +d.page;
    d.pages = +d.pages;
    d.target = d.target || null;
    if (d.page > d.pages) throw Error("已读页数不能超过总页数");
    d.cover = nameOf.indexOf(d.title.trim()) > 0 ? nameOf.indexOf(d.title.trim()) : +d.cover;
    d.category = d.category.trim() || "未分类";
    search = "";
    filter = 0;
    return saved(id ? "books/" + id : "books", id ? "PATCH" : "POST", d);
  }
  if (cmd === "task") {
    d.done = !!d.done;
    d.due = d.due || null;
    d.book_id = +d.book_id || null;
    return saved(id ? "tasks/" + id : "tasks", id ? "PATCH" : "POST", d);
  }
  if (cmd === "progress") return saved("books/" + id, "PATCH", { page: +d.page }, "已更新阅读进度");
  if (cmd === "loan")
    return saved(
      "books/" + d.book_id,
      "PATCH",
      { borrower: d.borrower, due: d.due || null },
      "已登记借出",
    );
  if (cmd === "return") return saved("books/" + id, "PATCH", { borrower: "", due: null }, "图书已归还");
  if (cmd === "removebook" || cmd === "removetask")
    return saved((cmd === "removebook" ? "books/" : "tasks/") + id, "DELETE", null, "已删除");
}
async function guard(element, fn) {
  if (element.disabled) return;
  element.disabled = true;
  try {
    await fn();
  } catch (e) {
    notify(e.message);
  } finally {
    element.disabled = false;
  }
}
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-go]");
  if (el) guard(el, () => go(el.dataset.go));
});
document.addEventListener("submit", (e) => {
  e.preventDefault();
  guard(e.submitter || e.target, () => submit(e.target));
});
document.addEventListener("input", (e) => {
  if (e.target.id === "search") {
    search = e.target.value;
    showBooks();
  }
});
async function init() {
  try {
    if (token) user = await request("auth/me");
    await refresh();
  } catch (e) {
    if (!state) main.innerHTML = empty("连接失败，请刷新页面重试。");
    notify(e.message);
  }
}
init();

const models = { rules: "本地解析", ollama: "Ollama", cloud: "云端模型" };
const prompts = ["查看我的任务", "新增任务 明天整理读书笔记", "查看借阅", "阅读统计"];
let pending = new Map(),
  seq = 0;
function reply(msg, who, src, code) {
  const feed = $("#feed");
  if (!feed) return;
  let confirm = "";
  if (code) {
    pending.set(++seq, code);
    confirm = btn("confirm:" + seq, "确认执行", "primary", "check");
  }
  const item = document.createElement("div");
  item.className = "bubble " + who;
  item.innerHTML = (src ? `<small>${models[src] || esc(src)}</small>` : "") + esc(msg) + confirm;
  feed.append(item);
  feed.scrollTop = feed.scrollHeight;
}
async function chat() {
  pending.clear();
  modal(
    icon("ai") + "读书助手",
    `<div id="feed" aria-live="polite"></div>
 <div class="prompts">${prompts.map((s, i) => btn("example:" + i, s)).join("")}</div>
 <form data-form="chat" id="ask">
 <input type="file" id="file" hidden accept=".txt,.csv,.json" name="file">
 <div id="fileinfo" hidden></div>
 <textarea name="message" rows="2" maxlength="1000" aria-label="消息" placeholder="输入阅读安排，回车发送…"></textarea>
 <div class="row"><select name="provider" aria-label="选择模型"><option value="auto">自动 · 本地优先</option><option value="rules">本地规则</option>
 <option value="ollama" disabled>Ollama · 检查中</option><option value="cloud" disabled>云端 · 检查中</option></select>
 <span class="grow"></span>${btn("attach", "", "muted", "file", "上传书单或任务文件")}<button class="primary" aria-label="发送">${icon("send")}</button></div></form>`,
    "chat",
  );
  reply(
    "想安排哪本书的阅读计划？我可以查进度、登记借阅，也可以帮你增删改查任务。可上传 TXT、CSV 或 JSON 预览导入，限 1 MB、500 条。上传短篇 TXT 并输入“提取任务”，可交给本机 Ollama 筛选待办。写入前需要确认。",
    "bot",
  );
  const feed = $("#feed"),
    s = await request("ai/status");
  if (feed !== $("#feed")) return;
  const opts = $("#ask select").options;
  opts[2].disabled = !s.ollama;
  opts[2].textContent = s.ollama ? "Ollama · " + s.model : "Ollama · 未连接";
  opts[3].disabled = !s.cloud;
  opts[3].textContent = s.cloud ? "云端模型" : "云端 · 未配置";
}
async function extra(cmd, id) {
  if (cmd === "backup") {
    return modal(
      "导入与导出",
      `<p>JSON 备份包含个人书架、阅读进度、笔记、借阅信息和任务。请妥善保管。</p>
  <div class="menu">${btn("download", "导出我的 JSON 备份", "outline", "save")}</div>` +
        (canEdit()
          ? form(
              "import",
              `<p class="note">导入会合并到当前书架，跳过重复图书和任务。支持 UTF-8 编码的 JSON、CSV 或 TXT，最大 16 MB。若想先预览，请使用读书助手。</p>
  <label>选择文件<input type="file" required accept=".json,.csv,.txt" name="file"></label>`,
              "合并导入",
            )
          : ""),
    );
  }
  if (cmd === "download") {
    const res = await request("export", "GET", null, true);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await res.blob());
    link.download = "拾光书架-" + state.today + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    return;
  }
  if (cmd === "attach") {
    const file = $("#file");
    if (id) {
      file.value = "";
      $("#fileinfo").hidden = true;
    } else file.click();
    return;
  }
  if (cmd === "chat") return chat();
  if (cmd === "example") {
    $("#ask").elements.message.value = prompts[id];
    $("#ask textarea").focus();
    return;
  }
  if (cmd === "confirm") {
    const code = pending.get(id),
      feed = $("#feed");
    const res = await request("chat/confirm", "POST", { confirmation: code });
    pending.delete(id);
    if (feed === $("#feed")) {
      $('[data-go="confirm:' + id + '"]').remove();
      reply(res.reply, "bot", res.provider);
    }
    await refresh();
    return;
  }
}
async function sendFile(cmd, data) {
  if (cmd === "import") {
    const result = await request("import", "POST", data);
    panel.close();
    filter = 0;
    search = "";
    await refresh();
    notify(result.message);
    return;
  }
  const file = data.get("file");
  if (!file?.name) data.delete("file");
  const text = data.get("message").trim() || (file?.name ? "分析这份书单" : ""),
    feed = $("#feed"),
    f = $("#ask");
  if (!text) throw Error("请先输入消息");
  reply(text + (file?.name ? "\n" + file.name : ""), "me");
  f.elements.message.value = "";
  f.elements.file.value = "";
  $("#fileinfo").hidden = true;
  const status = document.createElement("small");
  status.textContent = "正在处理…";
  feed.append(status);
  feed.scrollTop = feed.scrollHeight;
  try {
    const res = await request("chat", "POST", data);
    if (feed === $("#feed")) reply(res.reply, "bot", res.provider, res.confirmation);
  } finally {
    status.remove();
  }
}
document.addEventListener("keydown", (e) => {
  if (e.target.matches("#ask textarea") && e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $('#ask button[type=submit], #ask button[aria-label="发送"]').click();
  }
});

document.addEventListener("change", (e) => {
  if (e.target.id !== "file") return;
  const file = e.target.files[0],
    info = $("#fileinfo");
  info.hidden = !file;
  if (file)
    info.innerHTML =
      icon("file") + " " + esc(file.name) + " " + btn("attach:1", "", "muted", "x", "移除附件");
});
