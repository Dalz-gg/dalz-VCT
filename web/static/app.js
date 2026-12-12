// VCT FAN JP Dashboard
// 画面はすべてここで組み立てる。利用者が入力した文字（商品名など）は必ず textContent で入れて、HTMLとして扱わない。

import { composePage } from "./compose.js";

const app = document.getElementById("app");
const KIND_ICON = { background: "image", font: "font", title: "tag", color: "palette" };
const MODE_LABEL = { same: "達成した場所", channel: "指定チャンネル", off: "通知しない" };

const TABS = [
  ["home", "board", "ホーム"], ["members", "users", "メンバー"], ["achievements", "trophy", "実績"],
  ["shop", "cart", "ショップ"], ["compose", "megaphone", "投稿"], ["settings", "gear", "設定"], ["logs", "list", "操作ログ"],
];
const state = {
  me: null, guildId: null, data: null, items: [], tab: "home", kind: "all", showOff: true,
  memberId: null, memberQuery: "", memberSort: "xp", memberPage: 0, memberTab: "timeline", renderId: 0, settingsPage: 0,
};

// ---------- 小さな部品 ----------
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "style") node.style.cssText = value;
    else if (value === true) node.setAttribute(key, "");
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}
// 絵柄の版（/api/me で受け取る）をURLに付けて、絵文字を描き直したあとに古い画像が表示されないようにする
let iconVersion = "";
const icon = (key, cls = "ico") => el("img", { class: cls, src: `/icons/${key}.png${iconVersion ? `?v=${iconVersion}` : ""}`, alt: "" });
const fmt = (n) => Number(n).toLocaleString("ja-JP");

function toast(message, kind = "check") {
  const node = el("div", { class: "toast cut" }, icon(kind), el("span", { text: message }));
  document.getElementById("toasts").append(node);
  setTimeout(() => node.remove(), kind === "cross" ? 6000 : 3500);
}

async function api(path, options = {}) {
  const init = { credentials: "same-origin", ...options };
  if (options.json !== undefined) {
    init.body = JSON.stringify(options.json);
    init.headers = { "Content-Type": "application/json" };
  }
  const res = await fetch(path, init);
  if (res.status === 401) { renderLogin(); throw new Error("ログインしてください。"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `エラーが発生しました（${res.status}）`);
  return data;
}

// ボタンを押している間はくるくるを出し、終わったら結果をお知らせする
async function busy(button, task) {
  button.classList.add("loading");
  button.disabled = true;
  try {
    const result = await task();
    if (result?.message) toast(result.message);
    if (result?.note) toast(result.note, "alert");
    return result;
  } catch (err) {
    toast(err.message, "cross");
  } finally {
    button.classList.remove("loading");
    button.disabled = false;
  }
}

// ---------- ログイン ----------
function renderLogin() {
  app.replaceChildren(
    el("div", { class: "login" },
      el("div", { class: "login-card cut" },
        el("div", { class: "hatch" }, el("i"), el("i"), el("i"), el("i")),
        el("div", { class: "eyebrow", text: "VCT FAN JP // CONTROL" }),
        el("h1", { text: "DASHBOARD" }),
        el("p", { text: "BOTの設定やショップを、画面から操作できます。サーバー管理の権限を持つメンバーだけが使えます。" }),
        el("a", { class: "btn primary block cut", href: "/login" }, "Discordでログイン", icon("next")),
      ),
    ),
  );
}

// ---------- 全体の枠 ----------
function renderShell() {
  const { me } = state;
  const guild = me.guilds.find((g) => g.id === state.guildId);
  const select = el("select", { class: "input", "aria-label": "サーバー", onchange: (e) => openGuild(e.target.value) },
    me.guilds.map((g) => el("option", { value: g.id, selected: g.id === state.guildId, text: g.name })));
  const tabs = TABS;

  app.replaceChildren(
    el("header", { class: "topbar" },
      el("a", { class: "brand", href: "#" }, el("span", { class: "brand-mark cut" }),
        el("span", { class: "brand-name" }, me.brand, el("small", { text: "DASHBOARD" }))),
      el("div", { class: "spacer" }),
      el("div", { class: "guild-switch" }, guild?.icon ? el("img", { class: "cut", src: guild.icon, alt: "" }) : null, select),
      el("div", { class: "user" }, el("img", { class: "cut", src: me.user.avatar, alt: "" }),
        el("span", { class: "name", text: me.user.name }),
        el("a", { class: "btn ghost cut", href: "/logout", title: "ログアウト" }, "ログアウト")),
    ),
    el("nav", { class: "tabs" }, tabs.map(([key, ico, label]) =>
      el("button", { class: `tab${state.tab === key ? " active" : ""}`, onclick: () => switchTab(key) }, icon(ico), label))),
    el("main", { id: "page" }, el("div", { class: "boot" }, el("span", { class: "spinner" }))),
  );
}

function pageHead(eyebrow, title, ...right) {
  return [
    el("div", { class: "page-head" },
      el("div", {}, el("div", { class: "eyebrow", text: eyebrow }), el("h1", { text: title })),
      el("div", { class: "spacer" }), ...right),
    el("div", { class: "rule" }),
  ];
}

// 画面の切り替えはURL（#/サーバーID/タブ[/メンバーID]）で行う。ブラウザの「戻る」でも前の画面に戻れる
function go(hash) {
  if (location.hash === hash) route();
  else location.hash = hash;  // → hashchange で route() が呼ばれる
}
const switchTab = (tab) => go(`#/${state.guildId}/${tab}`);
const openMember = (id) => { state.memberTab = "timeline"; go(`#/${state.guildId}/members/${id}`); };
const openGuild = (id) => go(`#/${id}/${state.memberId ? "home" : state.tab}`);

async function route() {
  const [, hashGuild, hashTab, hashMember] = location.hash.split("/");
  const ids = state.me.guilds.map((g) => g.id);
  let saved = null;
  try { saved = localStorage.getItem("dz-guild"); } catch {}
  const guildId = ids.includes(hashGuild) ? hashGuild : ids.includes(saved) ? saved : ids[0];
  state.tab = TABS.some(([key]) => key === hashTab) ? hashTab : "home";
  state.memberId = state.tab === "members" && /^\d+$/.test(hashMember || "") ? hashMember : null;
  const changed = guildId !== state.guildId;
  state.guildId = guildId;
  try { localStorage.setItem("dz-guild", guildId); } catch {}
  renderShell();
  window.scrollTo(0, 0);
  if (changed || !state.data) {
    state.data = null;
    await loadGuild();
  } else {
    renderPage();
  }
}

async function loadGuild() {
  try {
    const [data, items] = await Promise.all([api(`/api/guilds/${state.guildId}`), api(`/api/guilds/${state.guildId}/items`)]);
    state.data = data;
    state.items = items.items;
    renderPage();
  } catch (err) {
    document.getElementById("page")?.replaceChildren(el("div", { class: "notice" }, icon("alert"), el("p", { text: err.message })));
  }
}

// 表示中のページを作り直す。データを取りに行くページは、待っている間に別のページへ移っていたら捨てる
async function renderPage() {
  const page = document.getElementById("page");
  if (!page || !state.data) return;
  const id = ++state.renderId;
  const sync = { shop: shopPage, settings: settingsPage }[state.tab];
  if (sync) return page.replaceChildren(...sync());
  if (!page.querySelector(".page-head")) page.replaceChildren(el("div", { class: "boot" }, el("span", { class: "spinner" })));
  try {
    const build = state.memberId ? memberPage : { home: homePage, members: membersPage, achievements: achievementsPage, logs: logsPage, compose: composeTab }[state.tab];
    const nodes = await build();
    if (id === state.renderId) page.replaceChildren(...nodes);
  } catch (err) {
    if (id === state.renderId) page.replaceChildren(el("div", { class: "notice" }, icon("alert"), el("p", { text: err.message })));
  }
}

// メッセージ作成（web/static/compose.js）に、この画面の部品を渡す
const composeTab = () => composePage({ el, icon, api, busy, toast, state, channelSelect, pageHead });

// ==========================================
// サーバー設定
// ==========================================
function channelSelect(selected, { textOnly = false } = {}) {
  const groups = new Map();
  for (const ch of state.data.channels) {
    if (textOnly && ch.kind !== "text") continue;
    if (!groups.has(ch.category)) groups.set(ch.category, []);
    groups.get(ch.category).push(ch);
  }
  const select = el("select", { class: "input" }, el("option", { value: "", text: "チャンネルを選ぶ" }));
  for (const [category, channels] of groups) {
    const group = el("optgroup", { label: category || "カテゴリーなし" });
    for (const ch of channels) {
      const name = `${ch.kind === "forum" ? "▤ " : "# "}${ch.name}${ch.ok ? "" : "（BOTが投稿できません）"}`;
      group.append(el("option", { value: ch.id, selected: ch.id === selected, text: name }));
    }
    select.append(group);
  }
  return select;
}

const channelName = (id) => {
  const ch = state.data.channels.find((c) => c.id === id);
  return ch ? `#${ch.name}` : "（見つからないチャンネル）";
};

function card(iconKey, title, description, ...body) {
  return el("section", { class: "card cut" },
    el("div", { class: "card-head" }, icon(iconKey, "ico lg"),
      el("div", {}, el("h2", { text: title }), el("p", { text: description }))),
    ...body);
}

function settingsPage() {
  const d = state.data;
  return [
    ...pageHead("SETTINGS // サーバー設定", d.guild.name),
    el("div", { class: "grid" }, introCard(), notifyCard("levelup", "levelup", "レベルアップ通知", "レベルが上がったときのお知らせを送る場所"),
      notifyCard("achievement", "trophy", "実績解除の通知", "実績を解除したときのお知らせを送る場所"),
      panelCard("command_guide", "command", "コマンド一覧パネル", "種類ごとのボタンを押すと、その人だけに見えるコマンドのリストが出て、押すだけで実行できるパネルです。チャンネルの一番下に常に表示します。"),
      panelCard("wallet_panel", "points", "財布作成パネル", "財布の作成と残高の確認ができるパネルを、チャンネルの一番下に常に表示します。"),
      panelsCard()),
    botSettingsCard(),
  ];
}

// /settings と同じ「BOTが使うチャンネル・ロール」の設定。ページごとに切り替えて、選んだらすぐ保存する
function botSettingsCard() {
  const conf = state.data.bot_settings;
  const page = Math.min(state.settingsPage, conf.pages.length - 1);
  const segment = el("div", { class: "segment", role: "group" });
  conf.pages.forEach((p, i) => {
    const done = p.items.filter((it) => it.value).length;
    segment.append(el("button", { type: "button", class: i === page ? "active" : "", text: `${p.title} ${done}/${p.items.length}`,
      onclick: () => { state.settingsPage = i; renderPage(); } }));
  });
  const options = (kind) => {
    if (kind === "channel") return null;
    const list = kind === "role" ? conf.roles : kind === "category" ? conf.categories : conf.staff;
    const prefix = kind === "role" ? "@" : kind === "category" ? "▾ " : "";
    return list.map((o) => ({ id: o.id, name: prefix + o.name }));
  };
  const rows = conf.pages[page].items.map((it) => {
    let select;
    if (it.kind === "channel") {
      select = channelSelect(it.value);
      select.firstChild.textContent = "未設定";
    } else {
      select = el("select", { class: "input" }, el("option", { value: "", text: "未設定" }),
        options(it.kind).map((o) => el("option", { value: o.id, selected: o.id === it.value, text: o.name })));
    }
    if (it.value && it.found === false) {
      select.append(el("option", { value: it.value, selected: true, text: "（見つかりません）" }));
    }
    select.onchange = () => busy(select, async () => {
      const res = await api(`/api/guilds/${state.guildId}/bot-settings`, { method: "POST", json: { key: it.key, value: select.value || null } });
      await loadGuild();
      return res;
    });
    const dot = it.value && it.found !== false ? "dot on" : "dot bad";
    return el("div", { class: "setting-row" },
      el("span", { class: dot }), el("div", { class: "grow" }, el("b", { text: it.label })), select);
  });
  return el("div", { class: "wide-card" }, card("gear", "BOTの設定", "BOTが使うチャンネル・ロール・カテゴリ・担当者。Discordの /settings と同じ内容です。未設定の機能は動きません。",
    el("div", { class: "field" }, segment),
    el("div", { class: "list" }, rows)));
}

function introCard() {
  const current = state.data.intro.channel_id;
  const select = channelSelect(current);
  const save = el("button", { class: "btn primary cut" }, icon("check"), "設定してパネルを置く");
  save.onclick = () => busy(save, async () => {
    if (!select.value) throw new Error("チャンネルを選んでください。");
    const res = await api(`/api/guilds/${state.guildId}/intro`, { method: "POST", json: { channel_id: select.value } });
    await loadGuild();
    return res;
  });
  return card("intro", "自己紹介", "カードを投稿するチャンネル。テキストチャンネルはパネルをピン止め、フォーラムは一番上に固定します。",
    el("div", { class: "status" }, el("span", { class: `dot${current ? " on" : ""}` }), current ? `設定中: ${channelName(current)}` : "まだ設定されていません"),
    el("label", { class: "field" }, el("span", { text: "チャンネル" }), select),
    el("div", { class: "actions" }, save));
}

function notifyCard(target, iconKey, title, description) {
  const conf = state.data.notify[target];
  let mode = conf.mode;
  const select = channelSelect(conf.channel_id, { textOnly: true });
  const channelField = el("label", { class: "field" }, el("span", { text: "送るチャンネル" }), select);
  const segment = el("div", { class: "segment", role: "group" });
  const paint = () => {
    segment.querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
    channelField.classList.toggle("hidden", mode !== "channel");
  };
  for (const key of ["same", "channel", "off"]) {
    segment.append(el("button", { type: "button", "data-mode": key, text: MODE_LABEL[key], onclick: () => { mode = key; paint(); } }));
  }
  paint();
  const save = el("button", { class: "btn primary cut" }, icon("check"), "保存");
  save.onclick = () => busy(save, async () => {
    if (mode === "channel" && !select.value) throw new Error("送るチャンネルを選んでください。");
    const res = await api(`/api/guilds/${state.guildId}/notify`, { method: "POST", json: { target, mode, channel_id: select.value || null } });
    await loadGuild();
    return res;
  });
  const now = conf.mode === "channel" ? channelName(conf.channel_id) : MODE_LABEL[conf.mode];
  return card(iconKey, title, description,
    el("div", { class: "status" }, el("span", { class: `dot${conf.mode !== "off" ? " on" : ""}` }), `現在: ${now}`),
    el("div", { class: "field" }, el("span", { text: "送り先" }), segment),
    channelField,
    el("div", { class: "actions" }, save));
}

function panelCard(kind, iconKey, title, description) {
  const select = channelSelect(null, { textOnly: true });
  const save = el("button", { class: "btn primary cut" }, icon(iconKey), "ピン止めする");
  save.onclick = () => busy(save, async () => {
    if (!select.value) throw new Error("チャンネルを選んでください。");
    const res = await api(`/api/guilds/${state.guildId}/panels`, { method: "POST", json: { kind, channel_id: select.value } });
    await loadGuild();
    return res;
  });
  const placed = state.data.panels.filter((p) => p.kind === kind).map((p) => channelName(p.channel_id));
  return card(iconKey, title, description,
    el("div", { class: "status" }, el("span", { class: `dot${placed.length ? " on" : ""}` }), placed.length ? `設置中: ${placed.join("、")}` : "まだ設置されていません"),
    el("label", { class: "field" }, el("span", { text: "チャンネル" }), select),
    el("div", { class: "actions" }, save));
}

function panelsCard() {
  const panels = state.data.panels;
  const rows = panels.map((p) => {
    const remove = el("button", { class: "btn ghost cut", title: "ピン止めを解除" }, icon("trash"), "解除");
    remove.onclick = () => {
      if (!confirm(`${channelName(p.channel_id)} の「${p.label}」のピン止めを解除しますか？パネルのメッセージは消えます。`)) return;
      busy(remove, async () => {
        const res = await api(`/api/guilds/${state.guildId}/panels/${p.channel_id}`, { method: "DELETE" });
        await loadGuild();
        return res;
      });
    };
    return el("div", { class: "list-row" }, icon({ intro_panel: "intro", wallet_panel: "points" }[p.kind] || "command"),
      el("div", { class: "grow" }, el("b", { text: p.label }), el("small", { text: channelName(p.channel_id) })), remove);
  });
  return card("list", "ピン止め中のパネル", "新しいメッセージが来るたびに一番下へ送り直しているパネルです。",
    el("div", { class: "list" }, rows.length ? rows : el("div", { class: "empty", text: "ピン止め中のパネルはありません。" })));
}

// ==========================================
// ショップ
// ==========================================
function shopPage() {
  const kinds = state.me.kinds;
  const visible = state.items.filter((i) => (state.kind === "all" || i.kind === state.kind) && (state.showOff || i.active));
  const count = (kind) => state.items.filter((i) => kind === "all" || i.kind === kind).length;
  const chip = (key, label, ico) => el("button", {
    class: `chip cut${state.kind === key ? " active" : ""}`, onclick: () => { state.kind = key; renderPage(); },
  }, ico ? icon(ico) : null, label, el("span", { class: "count", text: count(key) }));

  const showOff = el("input", { type: "checkbox", checked: state.showOff, onchange: (e) => { state.showOff = e.target.checked; renderPage(); } });
  const seed = el("button", { class: "btn ghost cut" }, icon("gift"), "スターター商品を登録");
  seed.onclick = () => busy(seed, async () => {
    const res = await api(`/api/guilds/${state.guildId}/items/seed`, { method: "POST" });
    await loadGuild();
    return res;
  });
  const add = el("button", { class: "btn primary cut", onclick: () => openAddModal() }, icon("plus"), "商品を追加");

  const grid = visible.length
    ? el("div", { class: "items" }, visible.map(itemCard))
    : el("div", { class: "notice" }, icon("cart"), el("h2", { text: "商品がありません" }),
      el("p", { text: "「商品を追加」から登録するか、スターター商品（背景・称号・カラー）をまとめて登録できます。" }));

  const onSale = state.items.filter((i) => i.active).length;
  return [
    ...pageHead("SHOP // ショップ管理", "ショップ", el("div", { class: "muted", text: `販売中 ${onSale} / 全 ${state.items.length} 商品` })),
    el("div", { class: "toolbar" },
      el("div", { class: "chips" }, chip("all", "すべて"), Object.entries(kinds).map(([k, label]) => chip(k, label, KIND_ICON[k]))),
      el("div", { class: "spacer" }),
      el("label", { class: "switch" }, showOff, "販売停止も表示"),
      seed, add),
    grid,
  ];
}

function itemVisual(item) {
  const box = el("div", { class: "visual" });
  if (item.thumb) box.append(el("img", { src: item.thumb, alt: "", loading: "lazy" }));
  else if (item.kind === "title") box.append(el("span", { class: "pill", text: item.name }));
  else if (item.kind === "color") {
    box.append(el("div", { class: "swatch", style: `background: linear-gradient(135deg, ${safeColor(item.value)}, #0e131c 120%)` }),
      el("span", { class: "hex", text: item.value }));
  }
  if (!item.active) box.append(el("span", { class: "badge", text: "販売停止" }));
  return box;
}

const safeColor = (v) => (/^#[0-9a-fA-F]{6}$/.test(v || "") ? v : "#888888");

function itemCard(item) {
  return el("button", { class: `item cut${item.active ? "" : " off"}`, onclick: () => openItem(item) },
    itemVisual(item),
    el("div", { class: "item-body" },
      el("div", { class: "item-kind" }, icon(KIND_ICON[item.kind]), state.me.kinds[item.kind]),
      el("div", { class: "item-name", text: item.name }),
      el("div", { class: "item-foot" },
        el("span", { class: "price" }, fmt(item.price), el("small", { text: "FP" })),
        el("span", { class: "state" }, el("span", { class: `dot${item.active ? " on" : ""}` }), item.active ? "販売中" : "停止中"))));
}

function sheet(kind, iconKey, title, body, foot) {
  const scrim = el("div", { class: "scrim" });
  const panel = el("div", { class: kind === "modal" ? "modal cut" : "drawer", role: "dialog", "aria-modal": "true" },
    el("div", { class: "sheet-head" }, icon(iconKey), el("h2", { text: title }),
      el("button", { class: "close", "aria-label": "閉じる", onclick: () => close() }, icon("cross"))),
    el("div", { class: "sheet-body" }, body),
    el("div", { class: "sheet-foot" }, foot));
  const onKey = (e) => { if (e.key === "Escape") close(); };
  function close() { scrim.remove(); panel.remove(); document.removeEventListener("keydown", onKey); }
  scrim.onclick = close;
  document.addEventListener("keydown", onKey);
  document.body.append(scrim, panel);
  return close;
}

function field(label, input, hint) {
  return el("label", { class: "field" }, el("span", { text: label }), input, hint ? el("small", { class: "hint", text: hint }) : null);
}

function openItem(item) {
  const name = el("input", { class: "input", value: item.name, maxlength: item.kind === "title" ? 30 : 50 });
  const desc = el("textarea", { class: "input", maxlength: 80 }, item.description);
  const price = el("input", { class: "input", type: "number", min: 0, value: item.price });
  const active = el("input", { type: "checkbox", checked: item.active });
  let colorInputs = null;
  if (item.kind === "color") colorInputs = colorField(item.value);

  const previewBox = el("div", { class: "preview-box" }, el("span", { class: "muted", text: "あなたのプロフィールカードで試着できます" }));
  const previewBtn = el("button", { class: "btn ghost cut", type: "button" }, icon("image"), "試着する");
  previewBtn.onclick = () => busy(previewBtn, () => new Promise((resolve, reject) => {
    const img = el("img", { alt: "試着プレビュー" });
    img.onload = () => { previewBox.replaceChildren(img); resolve(); };
    img.onerror = () => reject(new Error("プレビューを作れませんでした。"));
    img.src = `/api/guilds/${state.guildId}/items/${item.id}/preview.png?t=${Date.now()}`;
  }));

  const save = el("button", { class: "btn primary cut" }, icon("check"), "保存");
  const close = sheet("drawer", KIND_ICON[item.kind], `${state.me.kinds[item.kind]}を編集`, [
    itemVisual(item),
    el("div", { style: "height:18px" }),
    field(item.kind === "title" ? "称号（カードに表示される文字）" : "商品名", name),
    field("説明（任意・80文字まで）", desc),
    field("価格（FP）", price),
    colorInputs ? field("カラー", colorInputs.row) : null,
    el("label", { class: "switch" }, active, "販売中にする"),
    el("div", { style: "height:22px" }),
    el("div", { class: "row" }, el("div", { class: "field", style: "margin:0" }, el("span", { text: "あなたのカードで試着" })), el("div", { style: "flex:none" }, previewBtn)),
    previewBox,
  ], [el("button", { class: "btn ghost cut", onclick: () => close() }, "閉じる"), save]);

  save.onclick = () => busy(save, async () => {
    const body = { name: name.value, description: desc.value, price: price.value, active: active.checked };
    if (colorInputs) body.value = colorInputs.value();
    const res = await api(`/api/guilds/${state.guildId}/items/${item.id}`, { method: "PATCH", json: body });
    await loadGuild();
    close();
    return res;
  });
}

function colorField(initial = "#FF4655") {
  const picker = el("input", { type: "color", value: safeColor(initial) });
  const text = el("input", { class: "input", value: initial || "#FF4655", maxlength: 7 });
  picker.oninput = () => { text.value = picker.value.toUpperCase(); text.dispatchEvent(new Event("input")); };
  text.addEventListener("input", () => { if (/^#[0-9a-fA-F]{6}$/.test(text.value)) picker.value = text.value; });
  return { row: el("div", { class: "color-row" }, picker, text), value: () => text.value, text };
}

function openAddModal() {
  let kind = "background";
  let file = null;
  const name = el("input", { class: "input", maxlength: 50, placeholder: "例: ネオンシティ" });
  const desc = el("textarea", { class: "input", maxlength: 80, placeholder: "ショップに表示される説明" });
  const price = el("input", { class: "input", type: "number", min: 0, value: 1000 });
  const color = colorField();
  const fileInput = el("input", { type: "file", class: "hidden" });
  const drop = el("div", { class: "drop", tabindex: 0, onclick: () => fileInput.click() });
  const preview = el("div", { class: "visual", style: "margin-bottom:16px" });

  const kinds = el("div", { class: "kinds" });
  const kindFields = el("div");

  function paintDrop() {
    const what = kind === "background" ? "背景画像（1200×640に自動で切り抜き・10MBまで）" : "フォントファイル（.ttf / .otf / .ttc・20MBまで）";
    drop.replaceChildren(icon(kind === "background" ? "image" : "font", "ico lg"),
      el("b", { text: file ? file.name : "クリックまたはドラッグで選ぶ" }), el("small", { text: what }));
  }
  function paintPreview() {
    preview.replaceChildren();
    // 見本を出せるものだけ表示する（背景はファイルを選んでから。フォントは登録後の一覧で見本を出す）
    preview.classList.toggle("hidden", kind === "font" || (kind === "background" && !file));
    if (kind === "background" && file) preview.append(el("img", { src: URL.createObjectURL(file), alt: "" }));
    else if (kind === "title") preview.append(el("span", { class: "pill", text: name.value || "称号の見本" }));
    else if (kind === "color") {
      preview.append(el("div", { class: "swatch", style: `background: linear-gradient(135deg, ${safeColor(color.value())}, #0e131c 120%)` }),
        el("span", { class: "hex", text: color.value() }));
    } else preview.append(icon(KIND_ICON[kind], "ico lg"));
  }
  function paint() {
    kinds.querySelectorAll(".kind").forEach((b) => b.classList.toggle("active", b.dataset.kind === kind));
    fileInput.accept = kind === "background" ? "image/*" : ".ttf,.otf,.ttc";
    name.maxLength = kind === "title" ? 30 : 50;
    name.placeholder = { background: "例: ネオンシティ", font: "例: ゴシック極太", title: "例: エイムの鬼", color: "例: サイバーブルー" }[kind];
    kindFields.replaceChildren(...[
      kind === "background" || kind === "font" ? field("ファイル", drop) : null,
      kind === "color" ? field("カラー", color.row, "リング・バー・称号の色になります") : null,
    ].filter(Boolean));
    paintDrop();
    paintPreview();
  }
  for (const [key, label] of Object.entries(state.me.kinds)) {
    kinds.append(el("button", { class: "kind cut", type: "button", "data-kind": key,
      onclick: () => { kind = key; file = null; paint(); } }, icon(KIND_ICON[key]), label));
  }
  fileInput.onchange = () => { file = fileInput.files[0] || null; paintDrop(); paintPreview(); };
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    file = e.dataTransfer.files[0] || null;
    paintDrop();
    paintPreview();
  });
  name.addEventListener("input", () => kind === "title" && paintPreview());
  color.text.addEventListener("input", paintPreview);

  const submit = el("button", { class: "btn primary cut" }, icon("plus"), "登録する");
  const close = sheet("modal", "cart", "商品を追加", [
    kinds, preview, kindFields,
    field("名前", name),
    field("説明（任意・80文字まで）", desc),
    field("価格（FP）", price),
  ], [el("button", { class: "btn ghost cut", onclick: () => close() }, "キャンセル"), submit]);
  paint();

  submit.onclick = () => busy(submit, async () => {
    const form = new FormData();
    form.append("kind", kind);
    form.append("name", name.value);
    form.append("description", desc.value);
    form.append("price", price.value);
    if (kind === "color") form.append("color", color.value());
    if (kind === "background" || kind === "font") {
      if (!file) throw new Error("ファイルを選んでください。");
      form.append("file", file);
    }
    const res = await api(`/api/guilds/${state.guildId}/items`, { method: "POST", body: form });
    state.kind = kind;
    await loadGuild();
    close();
    return res;
  });
}

// ==========================================
// 共通の部品（日時・時間・ゲージ）
// ==========================================
const JST = { timeZone: "Asia/Tokyo" };
const fmtTime = (iso) => (iso ? new Date(iso).toLocaleString("ja-JP", { ...JST, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString("ja-JP", { ...JST, year: "numeric", month: "2-digit", day: "2-digit" }) : "—");
const vcText = (sec) => `${fmt(Math.floor(sec / 3600))}時間${Math.floor((sec % 3600) / 60)}分`;
const pct = (ratio) => `${Math.round(ratio * 100)}%`;
const avatar = (src, cls = "avatar") => el("img", { class: `${cls} cut`, src, alt: "", loading: "lazy" });
function bar(ratio, color) {
  return el("div", { class: "bar" }, el("i", { style: `width:${Math.max(0, Math.min(1, ratio)) * 100}%${color ? `;background:${color}` : ""}` }));
}
function tile(iconKey, label, value, sub) {
  return el("div", { class: "tile cut" }, icon(iconKey),
    el("div", {}, el("div", { class: "tile-label", text: label }), el("div", { class: "tile-value", text: value }),
      sub ? el("div", { class: "tile-sub", text: sub }) : null));
}
function panel(iconKey, title, ...body) {
  return el("section", { class: "card cut" }, el("div", { class: "card-head compact" }, icon(iconKey), el("h2", { text: title })), ...body);
}
const medal = (rank) => (rank <= 3 ? icon(`medal${rank}`) : el("span", { class: "rank", text: `#${rank}` }));

function logRow(log) {
  return el("div", { class: "log-row" },
    el("div", { class: "log-time", text: fmtTime(log.at) }),
    el("div", { class: "log-who" }, avatar(log.admin.avatar, "avatar sm"), el("span", { text: log.admin.name })),
    el("span", { class: "tag", text: log.action }),
    el("div", { class: "log-detail" },
      log.target.id ? el("button", { class: "link", onclick: () => openMember(log.target.id), text: log.target.name }) : el("span", { class: "muted", text: log.target.name }),
      el("span", { class: "sub", text: ` ${log.detail}` })));
}

// ==========================================
// ホーム
// ==========================================
async function homePage() {
  const d = await api(`/api/guilds/${state.guildId}/overview`);
  const s = d.stats;
  const maxLevel = Math.max(1, ...d.levels.map((l) => l.count));
  return [
    ...pageHead("OVERVIEW // ホーム", state.data.guild.name),
    el("div", { class: "tiles" },
      tile("users", "メンバー", fmt(s.members), `活動あり ${fmt(s.active)}人`),
      tile("points", "財布を作った人", fmt(s.wallets), `流通 ${fmt(s.dp_total)} FP`),
      tile("chat", "メッセージ", fmt(s.messages)),
      tile("speaker", "VCの合計", `${fmt(s.vc_hours)}時間`),
      tile("trophy", "実績の解除", fmt(s.achievements)),
      tile("cart", "販売中の商品", fmt(s.items))),
    el("div", { class: "grid" },
      panel("levelup", "レベル TOP5",
        el("div", { class: "list" }, d.top.length ? d.top.map((p, i) =>
          el("button", { class: "list-row clickable", onclick: () => openMember(p.id) }, medal(i + 1), avatar(p.avatar, "avatar sm"),
            el("div", { class: "grow" }, el("b", { text: p.name }), bar(p.progress)),
            el("span", { class: "lv", text: `Lv.${p.level}` }))) : el("div", { class: "empty", text: "まだ活動の記録がありません。" }))),
      panel("chart", "レベルの分布",
        el("div", { class: "hist" }, d.levels.map((l) =>
          el("div", { class: "hist-row" }, el("span", { class: "muted", text: l.label }), bar(l.count / maxLevel), el("b", { text: `${fmt(l.count)}人` }))))),
      panel("list", "最近の運営の操作",
        el("div", { class: "logs" }, d.logs.length ? d.logs.map(logRow) : el("div", { class: "empty", text: "操作はまだありません。" })),
        el("div", { class: "actions" }, el("button", { class: "btn ghost cut", onclick: () => switchTab("logs") }, "すべて見る", icon("next"))))),
  ];
}

// ==========================================
// メンバー一覧
// ==========================================
const SORTS = [["xp", "レベル順"], ["dp", "FP順"], ["messages", "メッセージ順"], ["reactions", "リアクション順"], ["vc_seconds", "VC時間順"], ["achievements", "実績順"], ["joined", "参加が新しい順"]];

async function membersPage() {
  const listBox = el("div");
  const counter = el("div", { class: "muted" });
  const query = () => `q=${encodeURIComponent(state.memberQuery)}&sort=${state.memberSort}`;
  const csv = el("a", { class: "btn ghost cut", href: `/api/guilds/${state.guildId}/members.csv?${query()}` }, icon("list"), "CSVで保存");

  async function load() {
    const id = state.renderId;
    const d = await api(`/api/guilds/${state.guildId}/members?${query()}&page=${state.memberPage}`);
    if (id !== state.renderId) return;
    csv.href = `/api/guilds/${state.guildId}/members.csv?${query()}`;
    counter.textContent = `${fmt(d.total)}人`;
    const pages = Math.max(1, Math.ceil(d.total / d.page_size));
    const pager = el("div", { class: "pager" },
      el("button", { class: "btn ghost cut", disabled: d.page <= 0, onclick: () => { state.memberPage--; load(); } }, icon("prev")),
      el("span", { class: "muted", text: `${d.page + 1} / ${pages}` }),
      el("button", { class: "btn ghost cut", disabled: d.page >= pages - 1, onclick: () => { state.memberPage++; load(); } }, icon("next")));
    listBox.replaceChildren(
      el("div", { class: "mtable" },
        el("div", { class: "mrow head" }, el("span", { text: "#" }), el("span", { text: "メンバー" }), el("span", { text: "レベル" }),
          el("span", { class: "num", text: "FP" }), el("span", { class: "num hide-sm", text: "メッセージ" }), el("span", { class: "num hide-sm", text: "VC" }),
          el("span", { class: "num hide-sm", text: "実績" })),
        d.members.length ? d.members.map((m, i) => memberRow(m, d.page * d.page_size + i + 1)) : el("div", { class: "empty", text: "見つかりませんでした。" })),
      pages > 1 ? pager : null);
  }

  let timer = null;
  const search = el("input", { class: "input search", type: "search", placeholder: "名前・ユーザー名・IDで検索", value: state.memberQuery,
    oninput: (e) => { clearTimeout(timer); timer = setTimeout(() => { state.memberQuery = e.target.value; state.memberPage = 0; load().catch((err) => toast(err.message, "cross")); }, 250); } });
  const sort = el("select", { class: "input", onchange: (e) => { state.memberSort = e.target.value; state.memberPage = 0; load().catch((err) => toast(err.message, "cross")); } },
    SORTS.map(([k, label]) => el("option", { value: k, selected: k === state.memberSort, text: label })));
  await load();
  return [
    ...pageHead("MEMBERS // メンバー", "メンバー", counter, csv),
    el("div", { class: "toolbar" }, el("div", { class: "search-wrap" }, icon("users"), search), el("div", { class: "sort-wrap" }, sort)),
    listBox,
  ];
}

function memberRow(m, rank) {
  return el("button", { class: "mrow", onclick: () => openMember(m.id) },
    el("span", { class: "rank-cell" }, state.memberSort === "joined" ? el("span", { class: "rank", text: `#${rank}` }) : medal(rank)),
    el("span", { class: "who" }, avatar(m.avatar), el("span", { class: "who-text" }, el("b", { text: m.name }), el("small", { text: `@${m.username}` }))),
    el("span", { class: "lv-cell" }, el("span", { class: "lv", text: `Lv.${m.level}` }), bar(m.progress)),
    el("span", { class: "num" }, m.wallet ? fmt(m.dp) : el("span", { class: "muted", text: "財布なし" })),
    el("span", { class: "num hide-sm", text: fmt(m.messages) }),
    el("span", { class: "num hide-sm", text: vcText(m.vc_seconds) }),
    el("span", { class: "num hide-sm", text: fmt(m.achievements) }));
}

// ==========================================
// メンバー詳細
// ==========================================
async function memberPage() {
  const base = `/api/guilds/${state.guildId}/members/${state.memberId}`;
  const d = await api(base);
  const m = d.member, s = d.stats;
  const reload = () => renderPage();
  const act = (button, path, options) => busy(button, async () => { const res = await api(`${base}${path}`, options); await reload(); return res; });

  const header = el("section", { class: "card cut member-head" },
    avatar(m.avatar, "avatar xl"),
    el("div", { class: "grow" },
      el("div", { class: "eyebrow", text: `MEMBER // ${m.id}` }),
      el("h1", { text: m.name }),
      el("div", { class: "muted", text: `@${m.username} ・ 参加 ${fmtDate(m.joined_at)} ・ アカウント作成 ${fmtDate(m.created_at)}` }),
      el("div", { class: "roles" }, m.roles.map((r) => el("span", { class: "role" }, el("i", { style: `background:${r.color || "#8C94A2"}` }), r.name)))),
    el("div", { class: "head-badges" },
      el("span", { class: `tag${s.wallet ? " ok" : ""}`, text: s.wallet ? "財布あり" : "財布なし" })));

  const statsBox = el("div", { class: "tiles small" },
    el("div", { class: "tile cut wide" }, icon("levelup"),
      el("div", { class: "grow" }, el("div", { class: "tile-label", text: "レベル" }),
        el("div", { class: "tile-value", text: `Lv.${s.level}` }), bar(s.progress),
        el("div", { class: "tile-sub", text: `${fmt(s.xp_in_level)} / ${fmt(s.xp_needed)} XP（累計 ${fmt(s.xp)} XP）` }))),
    tile("points", "FP", s.wallet ? fmt(s.dp) : "—", s.wallet ? null : "財布を作っていません"),
    tile("chat", "メッセージ", fmt(s.messages)),
    tile("check", "リアクション", fmt(s.reactions)),
    tile("speaker", "VC", vcText(s.vc_seconds)),
    tile("calendar", "デイリー", `${fmt(s.daily_streak)}日連続`, `最長 ${s.best_streak}日 ・ 合計 ${s.daily_total}回 ・ 最終 ${fmtTime(s.last_daily_at)}`));

  const cardImg = el("div", { class: "preview-box" }, el("span", { class: "spinner" }));
  const img = el("img", { alt: "プロフィールカード", onload: () => cardImg.replaceChildren(img), onerror: () => cardImg.replaceChildren(el("span", { class: "muted", text: "カードを表示できませんでした" })) });
  img.src = `${base}/card.png?t=${Date.now()}`;

  const done = d.achievements.filter((a) => a.unlocked_at).length;
  const tabs = [["timeline", "list", "行動履歴"], ["achievements", "trophy", `実績 ${done}/${d.achievements.length}`], ["items", "bag", `アイテム ${d.inventory.length}`], ["intro", "intro", "自己紹介"]];
  if (d.can_edit) tabs.push(["edit", "edit", "編集・リセット"]);
  const body = el("div");
  const subTabs = el("div", { class: "sub-tabs" });
  function show(key) {
    state.memberTab = key;
    subTabs.querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.key === key));
    body.replaceChildren(...{ timeline: timelineView, achievements: achievementsView, items: itemsView, intro: introView, edit: editView }[key]());
  }
  for (const [key, ico, label] of tabs) subTabs.append(el("button", { "data-key": key, onclick: () => show(key) }, icon(ico), label));

  function timelineView() {
    const ICON = { dp: "points", achievement: "trophy", item: "bag", admin: "shield" };
    if (!d.timeline.length) return [el("div", { class: "empty", text: "まだ記録がありません。" })];
    return [el("div", { class: "timeline" }, d.timeline.map((t) => el("div", { class: `tl-row ${t.type}` },
      icon(ICON[t.type]),
      el("div", { class: "grow" }, el("div", { text: t.text }), el("small", { class: "muted", text: `${fmtTime(t.at)}${t.by ? ` ・ ${t.by}` : ""}` })),
      t.type === "dp" ? el("div", { class: "amount" }, el("b", { class: t.amount >= 0 ? "plus" : "minus", text: `${t.amount >= 0 ? "+" : ""}${fmt(t.amount)} FP` }),
        el("small", { class: "muted", text: `残高 ${fmt(t.balance)}` })) : null))),
      el("p", { class: "muted small", text: "チャット・リアクション・VCで少しずつ増えるFPは省いています。" })];
  }

  function achievementsView() {
    const cats = new Map(d.categories.map((c) => [c.key, c]));
    const groups = d.categories.map((c) => [c, d.achievements.filter((a) => a.category === c.key)]);
    return groups.map(([c, list]) => el("div", { class: "ach-group" },
      el("div", { class: "ach-cat" }, icon(`cat_${c.key}`), el("b", { text: c.name }),
        el("span", { class: "muted", text: `${list.filter((a) => a.unlocked_at).length} / ${list.length}` })),
      list.map((a) => {
        const hidden = a.secret && !a.unlocked_at;
        const btn = !d.can_edit ? null : a.unlocked_at
          ? el("button", { class: "btn ghost cut sm" }, icon("trash"), "取り消し")
          : el("button", { class: "btn ghost cut sm" }, icon("check"), "解除する");
        if (btn) btn.onclick = () => {
          if (a.unlocked_at) {
            if (!confirm(`「${a.name}」の解除を取り消しますか？受け取った報酬はそのまま残ります。`)) return;
            act(btn, `/achievements/${a.id}`, { method: "DELETE" });
          } else {
            if (!confirm(`「${a.name}」を解除しますか？報酬（+${a.reward_dp} FP / +${a.reward_xp} XP）も付与されます。`)) return;
            act(btn, "/achievements", { method: "POST", json: { achievement: a.id } });
          }
        };
        return el("div", { class: `ach-row${a.unlocked_at ? " done" : ""}` },
          el("div", { class: "grow" },
            el("div", {}, el("b", { text: hidden ? "？？？（シークレット）" : a.name })),
            el("small", { class: "muted", text: hidden ? "条件は非公開です" : a.desc }),
            bar(a.ratio, cats.get(a.category)?.color)),
          el("div", { class: "ach-state" },
            el("small", { class: a.unlocked_at ? "ok-text" : "muted", text: a.unlocked_at ? `${fmtDate(a.unlocked_at)} 達成` : a.label || "" }),
            el("small", { class: "muted", text: `サーバー達成率 ${pct(a.rate)}` })),
          btn);
      })));
  }

  function itemsView() {
    const rows = d.inventory.map((i) => {
      const btn = d.can_edit ? el("button", { class: "btn ghost cut sm" }, icon("trash"), "没収") : null;
      if (btn) btn.onclick = () => { if (confirm(`「${i.name}」を没収しますか？返金はされません。`)) act(btn, `/items/${i.id}`, { method: "DELETE" }); };
      return el("div", { class: "list-row" }, icon(KIND_ICON[i.kind] || "bag"),
        el("div", { class: "grow" }, el("b", { text: i.name }), el("small", { text: `${state.me.kinds[i.kind] || ""} ・ ${fmtDate(i.acquired_at)} 入手` })),
        i.equipped ? el("span", { class: "tag ok", text: "装備中" }) : null, btn);
    });
    const out = [el("div", { class: "list" }, rows.length ? rows : el("div", { class: "empty", text: "アイテムを持っていません。" }))];
    if (d.can_edit && d.giftable.length) {
      const select = el("select", { class: "input" }, d.giftable.map((i) => el("option", { value: i.id, text: `${state.me.kinds[i.kind]}：${i.name}` })));
      const give = el("button", { class: "btn primary cut" }, icon("gift"), "プレゼント");
      give.onclick = () => act(give, "/items", { method: "POST", json: { item_id: select.value } });
      out.push(el("div", { class: "give" }, field("アイテムをプレゼント（FPは減りません）", el("div", { class: "row" }, select, el("div", { style: "flex:none" }, give)))));
    }
    return out;
  }

  function introView() {
    if (!d.intro) return [el("div", { class: "empty", text: "自己紹介はまだ書かれていません。" })];
    const LABELS = [["nickname", "名前"], ["personality", "性格を一言で"], ["games", "好きなゲーム"], ["playtime", "遊べる時間・プレイスタイル"], ["about", "ひとこと"]];
    return [el("dl", { class: "intro" }, LABELS.map(([k, label]) => [el("dt", { text: label }), el("dd", { text: d.intro[k] || "未記入" })]).flat()),
      s.bio ? el("p", { class: "muted", text: `プロフィールの一言: ${s.bio}` }) : null];
  }

  function editView() {
    const fieldSel = el("select", { class: "input" }, d.fields.map((f) => el("option", { value: f.key, text: `${f.label}（現在 ${fmt(f.value)}）` })));
    const value = el("input", { class: "input", type: "number", min: 0, value: d.fields[0].value });
    fieldSel.onchange = () => { value.value = d.fields.find((f) => f.key === fieldSel.value).value; };
    const save = el("button", { class: "btn primary cut" }, icon("check"), "保存");
    save.onclick = () => act(save, "/set", { method: "POST", json: { field: fieldSel.value, value: value.value } });

    const partSel = el("select", { class: "input" }, d.resets.map((r) => el("option", { value: r.key, text: r.label })));
    const reset = el("button", { class: "btn danger cut" }, icon("reset"), "リセット");
    reset.onclick = () => {
      const label = d.resets.find((r) => r.key === partSel.value).label;
      if (!confirm(`${m.name} の「${label}」をリセットします。元に戻せません。よろしいですか？`)) return;
      act(reset, "/reset", { method: "POST", json: { part: partSel.value } });
    };
    return [el("div", { class: "grid" },
      panel("edit", "値を編集", field("項目", fieldSel), field("新しい値", value, "レベルを変えると、そのレベルの最初のXPになります。レベルアップ報酬は出ません。"),
        el("div", { class: "actions" }, save)),
      panel("reset", "リセット", field("リセットする項目", partSel, "実績をリセットしても、受け取り済みの報酬はそのまま残ります。"),
        el("div", { class: "actions" }, reset)))];
  }

  show(tabs.some(([k]) => k === state.memberTab) ? state.memberTab : "timeline");
  return [
    el("button", { class: "back", onclick: () => switchTab("members") }, icon("prev"), "メンバー一覧"),
    header,
    el("div", { class: "member-grid" }, el("section", { class: "card cut" }, el("div", { class: "card-head compact" }, icon("intro"), el("h2", { text: "プロフィールカード" })), cardImg), statsBox),
    subTabs, body,
  ];
}

// ==========================================
// 実績
// ==========================================
async function achievementsPage() {
  const d = await api(`/api/guilds/${state.guildId}/achievements`);
  return [
    ...pageHead("ACHIEVEMENTS // 実績", "実績の達成状況", el("div", { class: "muted", text: `記録のあるメンバー ${fmt(d.total)}人` })),
    ...d.categories.map((c) => el("section", { class: "card cut ach-section" },
      el("div", { class: "card-head compact" }, icon(`cat_${c.key}`), el("h2", { text: c.name }),
        el("span", { class: "muted", text: `${c.achievements.length}個` })),
      el("div", { class: "list" }, c.achievements.map((a) => el("div", { class: "ach-row" },
        el("div", { class: "grow" },
          el("div", {}, el("b", { text: a.name }), a.secret ? el("span", { class: "tag", text: "シークレット" }) : null,
            !a.auto ? el("span", { class: "tag", text: "運営承認・イベント" }) : null),
          el("small", { class: "muted", text: a.desc }),
          bar(a.rate, c.color)),
        el("div", { class: "ach-state" },
          el("b", { text: pct(a.rate) }), el("small", { class: "muted", text: `${fmt(a.count)}人が達成` }),
          el("small", { class: "muted", text: `+${fmt(a.reward_dp)} FP / +${a.reward_xp} XP${a.reward_title ? ` ・ 称号「${a.reward_title}」` : ""}` }))))))),
  ];
}

// ==========================================
// 操作ログ
// ==========================================
async function logsPage() {
  const d = await api(`/api/guilds/${state.guildId}/logs`);
  return [
    ...pageHead("LOG // 操作ログ", "運営の操作ログ", el("div", { class: "muted", text: "直近200件 ・ コマンドとWebの両方" })),
    el("section", { class: "card cut" }, el("div", { class: "logs" }, d.logs.length ? d.logs.map(logRow) : el("div", { class: "empty", text: "操作はまだありません。" }))),
  ];
}

// ---------- 起動 ----------
async function start() {
  const params = new URLSearchParams(location.search);
  if (params.get("error")) {
    history.replaceState(null, "", "/");
    setTimeout(() => toast("ログインに失敗しました。もう一度お試しください。", "cross"), 0);
  }
  try {
    state.me = await api("/api/me");
    iconVersion = state.me.icon_version || "";
  } catch {
    return;  // ログイン画面を表示済み
  }
  if (!state.me.guilds.length) {
    app.replaceChildren(el("div", { class: "notice" }, icon("lock"), el("h2", { text: "管理できるサーバーがありません" }),
      el("p", { text: "BOTが参加していて、あなたが「サーバー管理」の権限を持っているサーバーだけが表示されます。" }),
      el("a", { class: "btn ghost cut", href: "/logout" }, "ログアウト")));
    return;
  }
  window.addEventListener("hashchange", () => route());
  await route();
}

start();
