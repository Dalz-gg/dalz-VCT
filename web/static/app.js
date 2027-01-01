// VCT FAN JP Dashboard
// 画面はすべてここで組み立てる。利用者が入力した文字（商品名など）は必ず textContent で入れて、HTMLとして扱わない。

import { composePage } from "./compose.js";

const app = document.getElementById("app");
const KIND_ICON = { background: "image", font: "font", title: "tag", color: "palette" };
const MODE_LABEL = { same: "達成した場所", channel: "指定チャンネル", off: "通知しない" };

// [キー, アイコン, 名前, メニューに出す説明]
const TABS = [
  ["home", "board", "ホーム", "サーバーの概要"], ["members", "users", "メンバー", "一覧・詳細・編集"],
  ["achievements", "trophy", "実績", "カテゴリーごとの達成状況"], ["shop", "cart", "ショップ", "商品の登録・編集"],
  ["compose", "megaphone", "投稿", "埋め込み・V2メッセージを作って送る"], ["polls", "chart", "投票", "投票を作る・結果を見る"], ["settings", "gear", "BOT設定", "通知・パネル・BOTが使うチャンネル"],
  ["guard", "lock", "荒らし対策", "スパム・荒らしの自動対処"],
  ["twitch", "stream", "Twitch通知", "配信が始まったらお知らせ"],
  ["discord", "shield", "サーバー設定", "Discordサーバーの名前・アイコンなど"], ["logs", "list", "操作ログ", "運営の操作の記録"],
];
const state = {
  me: null, guildId: null, data: null, items: [], tab: "home", kind: "all", showOff: true,
  memberId: null, memberQuery: "", memberSort: "xp", memberPage: 0, memberTab: "timeline", renderId: 0, settingsPage: 0,
  achCat: null, memberAchCat: null,
};

// サーバー管理の権限がある人はこの設定画面、無い人はマイページ（/me。web/static/me/。サイトのマイページと同じ見た目）
const currentGuild = () => state.me.guilds.find((g) => g.id === state.guildId);
const isManager = () => !!currentGuild()?.manage;
const tabs = () => TABS;
const brandSub = () => "DASHBOARD";
const myPageUrl = (gid) => `/me#/${gid}/home`;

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

// ---------- 動き（短く・控えめに。「視差効果を減らす」設定のときは動かさない） ----------
const reduceMotion = () => !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
let enterTimer = null;
const clean = (nodes) => nodes.filter((n) => n !== null && n !== undefined && n !== false);
let shownKey = "";

// ページを入れ替える。別のページに移ったときだけ、カードを順に浮かび上がらせて数字を数え上げる
function present(page, nodes) {
  const key = `${state.guildId}/${state.tab}/${state.memberId || ""}`;
  const fresh = key !== shownKey;
  shownKey = key;
  page.replaceChildren(...clean(nodes));
  if (fresh) enter(page);
}

function enter(root) {
  if (reduceMotion()) return;
  [...root.children].forEach((child, i) => child.style.setProperty("--i", Math.min(i, 8)));
  root.querySelectorAll(".tiles, .grid, .items, .cat-grid, .home-grid").forEach((group) =>
    [...group.children].forEach((child, j) => child.style.setProperty("--j", Math.min(j, 10))));
  root.classList.remove("enter");
  void root.offsetWidth;  // アニメーションを最初からやり直す
  root.classList.add("enter");
  clearTimeout(enterTimer);
  enterTimer = setTimeout(() => root.classList.remove("enter"), 2200);
  root.querySelectorAll("[data-count]").forEach(countUp);
}

// ページの一部（サブタブ・カテゴリー）を入れ替えるときの、軽いフェード
function swap(box, nodes) {
  box.replaceChildren(...clean(nodes));
  if (reduceMotion()) return;
  [...box.children].forEach((child, i) => child.style.setProperty("--k", Math.min(i, 10)));
  box.classList.remove("reveal");
  void box.offsetWidth;
  box.classList.add("reveal");
}

// 数字を 0 から数え上げる（data-count に最終の値）
function countUp(node) {
  const target = Number(node.dataset.count);
  if (!Number.isFinite(target) || target <= 0 || reduceMotion()) return;
  const started = performance.now();
  const duration = 900;
  node.textContent = "0";
  const step = (now) => {
    const t = Math.min(1, (now - started) / duration);
    node.textContent = fmt(Math.round(target * (1 - (1 - t) ** 3)));
    if (t < 1 && node.isConnected) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
const countNum = (n, unit = "") => el("span", { class: "num-roll" }, el("span", { "data-count": n }, fmt(n)),
  unit ? el("small", { class: "unit", text: unit.trim() }) : null);

// 読み込み中の骨組み（ページの形に近いもの）
function skeleton() {
  const kind = state.memberId ? "member" : state.tab;
  const bone = (cls, style) => el("div", { class: `sk ${cls}`, style });
  const cardBones = (n) => el("div", { class: "sk-grid" }, Array.from({ length: n }, () =>
    el("div", { class: "sk-card cut" }, bone("sk-line w40"), bone("sk-line w90"), bone("sk-line w70"), bone("sk-line w80"))));
  const head = el("div", { class: "sk-head" }, bone("sk-line sk-eyebrow"), bone("sk-title"));
  const parts = { member: [bone("sk-hero cut"), cardBones(2)],
    home: [bone("sk-hero cut"), el("div", { class: "sk-tiles" }, Array.from({ length: 6 }, () => bone("sk-tile cut"))), cardBones(3)],
    members: [head, bone("sk-bar"), el("div", { class: "sk-card cut" }, Array.from({ length: 8 }, () => bone("sk-line w100 tall")))],
  }[kind] || [head, cardBones(kind === "achievements" ? 6 : 3)];
  return el("div", { class: "skeleton", "aria-busy": "true", "aria-label": "読み込み中" }, ...parts);
}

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
  if (!res.ok) throw new Error(data.message || data.error || `エラーが発生しました（${res.status}）`);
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
        el("p", { text: "メンバーはマイページ（レベル・FP・実績・着せ替え・ショップ・ブラックジャック）、サーバー管理の権限を持つ人はBOTの設定を、画面から操作できます。" }),
        el("a", { class: "btn primary block cut", href: "/login" }, "Discordでログイン", icon("next")),
      ),
    ),
  );
}

// ---------- 全体の枠（固定のヘッダー・タブ・ハンバーガーメニュー） ----------
let shellCleanup = null;
let focusMainAfterRoute = false;

function guildSelect(onchange) {
  return el("select", { class: "input", "aria-label": "サーバーを切り替える", onchange: (e) => onchange(e.target.value) },
    state.me.guilds.map((g) => el("option", { value: g.id, selected: g.id === state.guildId, text: g.name })));
}

function renderShell() {
  shellCleanup?.();
  const { me } = state;
  const guild = me.guilds.find((g) => g.id === state.guildId);
  const current = tabs().find(([key]) => key === state.tab) || tabs()[0];
  const hrefOf = (key) => `#/${state.guildId}/${key}`;

  const burger = el("button", { class: "burger", type: "button", "aria-label": "メニューを開く", "aria-expanded": "false", "aria-controls": "nav-drawer" },
    el("span"), el("span"), el("span"));
  const drawer = navDrawer(guild, burger, hrefOf);
  burger.onclick = () => drawer.open();

  const head = el("div", { class: "shell-head" },
    el("header", { class: "topbar" },
      burger,
      el("a", { class: "brand", href: hrefOf("home"), "aria-label": `${me.brand} ホーム` }, el("span", { class: "brand-mark cut" }),
        el("span", { class: "brand-name" }, me.brand, el("small", { text: brandSub() }))),
      el("div", { class: "crumb" }, icon(current[1]), el("span", { text: current[2] })),
      el("div", { class: "spacer" }),
      el("div", { class: "guild-switch" }, guild?.icon ? el("img", { class: "cut", src: guild.icon, alt: "" }) : null, guildSelect(openGuild)),
      el("div", { class: "user" }, el("img", { class: "cut", src: me.user.avatar, alt: "" }),
        el("span", { class: "name", text: me.user.name }),
        el("a", { class: "btn ghost cut", href: myPageUrl(state.guildId), title: "自分のマイページ" }, "マイページ"),
        el("a", { class: "btn ghost cut", href: "/logout", title: "ログアウト" }, "ログアウト"))),
    el("nav", { class: "tabs", "aria-label": "ページ" }, tabs().map(([key, ico, label]) =>
      el("a", { class: `tab${state.tab === key ? " active" : ""}`, href: hrefOf(key), "aria-current": state.tab === key ? "page" : null },
        icon(ico), label))));

  app.replaceChildren(head, el("main", { id: "page", tabindex: "-1" }, skeleton()), ...drawer.nodes);

  // 固定ヘッダーの高さ（投稿のプレビューなど、ヘッダーの下に貼り付けるものが使う）
  const setHeight = () => document.documentElement.style.setProperty("--head-h", `${head.offsetHeight}px`);
  setHeight();
  const observer = window.ResizeObserver ? new ResizeObserver(setHeight) : null;
  observer?.observe(head);
  shellCleanup = () => { observer?.disconnect(); drawer.close(false); };
}

// ハンバーガーメニュー: Escで閉じる・Tabはメニューの中だけを回る・閉じたら開いたボタンに戻る
function navDrawer(guild, opener, hrefOf) {
  const scrim = el("div", { class: "nav-scrim", hidden: true });
  const closeBtn = el("button", { class: "close", type: "button", "aria-label": "メニューを閉じる" }, icon("cross"));
  const links = tabs().map(([key, ico, label, desc]) =>
    el("a", { class: `nav-link${state.tab === key ? " active" : ""}`, href: hrefOf(key), "aria-current": state.tab === key ? "page" : null,
      onclick: () => { focusMainAfterRoute = true; close(false); } },
      icon(ico), el("span", { class: "grow" }, el("b", { text: label }), el("small", { text: desc })), el("span", { class: "nav-arrow" })));
  const panel = el("aside", { class: "nav-drawer", id: "nav-drawer", role: "dialog", "aria-modal": "true", "aria-label": "メニュー", hidden: true },
    el("div", { class: "nav-head" }, el("span", { class: "brand-mark cut" }),
      el("span", { class: "brand-name" }, state.me.brand, el("small", { text: brandSub() })), el("div", { class: "spacer" }), closeBtn),
    el("div", { class: "nav-body" },
      el("div", { class: "nav-section", text: "SERVER // サーバー" }),
      el("div", { class: "nav-guild" }, guild?.icon ? el("img", { class: "cut", src: guild.icon, alt: "" }) : el("span", { class: "nav-guild-ph cut" }),
        guildSelect((id) => { focusMainAfterRoute = true; close(false); openGuild(id); })),
      el("div", { class: "nav-section", text: "PAGES // ページ" }),
      el("nav", { class: "nav-links", "aria-label": "ページ" }, links)),
    el("div", { class: "nav-foot" }, el("img", { class: "cut", src: state.me.user.avatar, alt: "" }),
      el("span", { class: "grow", text: state.me.user.name }),
      el("a", { class: "btn ghost cut sm", href: myPageUrl(state.guildId) }, "マイページ"),
      el("a", { class: "btn ghost cut sm", href: "/logout" }, "ログアウト")));
  let isOpen = false;
  let hideTimer = null;

  const focusables = () => [...panel.querySelectorAll("a[href], button:not([disabled]), select, input")].filter((n) => n.offsetParent !== null);
  function onKey(e) {
    if (e.key === "Escape") { e.preventDefault(); close(); return; }
    if (e.key !== "Tab") return;
    const list = focusables();
    if (!list.length) return;
    const first = list[0], last = list[list.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
  function open() {
    if (isOpen) return;
    isOpen = true;
    clearTimeout(hideTimer);
    scrim.hidden = panel.hidden = false;
    void panel.offsetWidth;
    scrim.classList.add("open");
    panel.classList.add("open");
    opener.setAttribute("aria-expanded", "true");
    document.body.classList.add("no-scroll");
    document.addEventListener("keydown", onKey);
    (panel.querySelector(".nav-link.active") || closeBtn).focus();
  }
  function close(restore = true) {
    if (!isOpen) return;
    isOpen = false;
    scrim.classList.remove("open");
    panel.classList.remove("open");
    opener.setAttribute("aria-expanded", "false");
    document.body.classList.remove("no-scroll");
    document.removeEventListener("keydown", onKey);
    hideTimer = setTimeout(() => { scrim.hidden = panel.hidden = true; }, reduceMotion() ? 0 : 240);
    if (restore) opener.focus();
  }
  closeBtn.onclick = () => close();
  scrim.onclick = () => close();
  return { nodes: [scrim, panel], open, close };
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
const openMember = (id) => { state.memberTab = "timeline"; state.memberAchCat = null; go(`#/${state.guildId}/members/${id}`); };
const openGuild = (id) => go(`#/${id}/${state.memberId ? "home" : state.tab}`);

async function route() {
  const [, hashGuild, hashTab, hashMember] = location.hash.split("/");
  const ids = state.me.guilds.map((g) => g.id);
  let saved = null;
  try { saved = localStorage.getItem("dz-guild"); } catch {}
  const guildId = ids.includes(hashGuild) ? hashGuild : ids.includes(saved) ? saved : ids[0];
  if (!state.me.guilds.find((g) => g.id === guildId)?.manage) {  // 管理できないサーバーはマイページへ
    try { localStorage.setItem("dz-guild", guildId); } catch {}
    location.replace(myPageUrl(guildId));
    return;
  }
  const changed = guildId !== state.guildId;
  state.guildId = guildId;
  state.tab = tabs().some(([key]) => key === hashTab) ? hashTab : "home";
  const memberId = isManager() && state.tab === "members" && /^\d+$/.test(hashMember || "") ? hashMember : null;
  if (memberId !== state.memberId) state.memberAchCat = null;
  state.memberId = memberId;
  try { localStorage.setItem("dz-guild", guildId); } catch {}
  renderShell();
  window.scrollTo(0, 0);
  if (focusMainAfterRoute) {  // メニューから移ったら、読み上げ・キーボードの位置をページの先頭に
    focusMainAfterRoute = false;
    document.getElementById("page")?.focus({ preventScroll: true });
  }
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
  if (sync && !state.memberId) return present(page, sync());
  if (!page.querySelector(".page-head, .member-head, .hero")) page.replaceChildren(skeleton());
  try {
    const build = state.memberId ? memberPage
      : { home: homePage, members: membersPage, achievements: achievementsPage, logs: logsPage, compose: composeTab, discord: discordPage, polls: pollsPage, guard: guardPage, twitch: twitchPage }[state.tab];
    const nodes = await build();
    if (id === state.renderId) present(page, nodes);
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
    ...pageHead("SETTINGS // BOT設定", "BOT設定", el("div", { class: "muted", text: `${d.guild.name} ・ 機能・見た目・通知・パネル・BOTが使うチャンネルとロール` })),
    featuresCard(),
    el("div", { class: "grid wide-card" }, botProfileCard(), introCard(), notifyCard("levelup", "levelup", "レベルアップ通知", "レベルが上がったときのお知らせを送る場所"),
      notifyCard("achievement", "trophy", "実績解除の通知", "実績を解除したときのお知らせを送る場所"),
      panelCard("command_guide", "command", "コマンド一覧パネル", "種類ごとのボタンを押すと、その人だけに見えるコマンドのリストが出て、押すだけで実行できるパネルです。チャンネルの一番下に常に表示します。"),
      panelCard("wallet_panel", "points", "FPの案内パネル", "FPの貯め方の説明と、残高を確認できるボタンのパネルを、チャンネルの一番下に常に表示します。"),
      panelCard("level_panel", "levelup", "レベルの案内パネル", "XPの貯め方・レベルの目安・レベルアップ報酬の説明と、自分のレベルを確認できるボタンのパネルを、チャンネルの一番下に常に表示します。"),
      panelCard("achievement_panel", "trophy", "実績の案内パネル", "実績の種類・報酬・シークレット実績の説明と、自分の達成状況を見られるボタンのパネルを、チャンネルの一番下に常に表示します。"),
      panelCard("apex_panel", "crosshair", "Apex 連携ボード", "Apex の UID 連携・自分の戦績・サーバー内ランキング・オンライン状況のボタンがあるボードを、チャンネルの一番下に常に表示します。ランクロールは「BOTの設定 → Apexランクロール」で決めます。"),
      panelCard("apex_board", "server", "Apex インフォボード", "上にランクの今のマップ（切り替わったら書き換え）、下に今のシーズンの名前と画像と、シーズン・マップ（カジュアルとランク）・プレデター・ランク分布・サーバー・ランダム（レジェンド・武器・マップ）のボタンがついたボードを、チャンネルの一番下に常に表示します。1つのチャンネルに置けるボードは1つなので、連携ボードとは別のチャンネルに置いてください。"),
      panelsCard()),
    ...(state.data.vct_notify ? [vctNotifyCard()] : []),
    botSettingsCard(),
  ];
}

const isAdmin = () => !!state.me.guilds.find((g) => g.id === state.guildId)?.admin;

// 機能の ON/OFF（このサーバーだけ）。切り替えたらすぐ保存する
function featuresCard() {
  const rows = state.data.features.map((f) => {
    const input = el("input", { type: "checkbox", checked: f.enabled, "aria-label": `${f.label}を使う` });
    input.onchange = () => busy(input, async () => {
      try {
        const res = await api(`/api/guilds/${state.guildId}/features`, { method: "POST", json: { key: f.key, enabled: input.checked } });
        state.data.features = res.features;
        return res;
      } finally {
        renderPage();
      }
    });
    const note = f.enabled && f.blocked_by.length ? `「${f.blocked_by.join("・")}」が OFF なので使えません`
      : f.requires.length ? `※「${f.requires.join("・")}」も ON のときに使えます` : "";
    const on = f.enabled && !f.blocked_by.length;
    return el("div", { class: "list-row" }, icon(f.icon),
      el("div", { class: "grow" }, el("b", { text: f.label }), el("small", { text: f.desc }),
        note ? el("small", { class: `feature-note${on ? "" : " warn"}`, text: note }) : null),
      el("label", { class: "switch" }, input));
  });
  return card("gear", "機能の ON/OFF", "このサーバーで使う機能を選びます。OFF にすると、コマンドは「このサーバーでは使えません」と本人だけに返し、自動の処理やパネルのボタンも止まります。",
    el("div", { class: "list feature-list" }, rows),
    el("p", { class: "hint", text: "ここにない機能（募集・VC通知・ウェルカムなど）は、設定やパネルを置くまで動きません。" }));
}

// このサーバーでのBOTの名前とアイコン（ほかのサーバーには影響しない）
function botProfileCard() {
  const p = state.data.bot_profile;
  const url = `/api/guilds/${state.guildId}/bot-profile`;
  const done = (res) => { state.data.bot_profile = res.bot_profile; renderPage(); return res; };

  const file = el("input", { type: "file", accept: "image/png,image/jpeg,image/gif", class: "hidden" });
  const change = el("button", { class: "btn ghost cut sm", type: "button" }, icon("image"), "画像を選ぶ");
  const reset = p.custom_avatar ? el("button", { class: "btn ghost cut sm", type: "button" }, icon("reset"), "元に戻す") : null;
  change.onclick = () => file.click();
  file.onchange = () => {
    if (!file.files[0]) return;
    const form = new FormData();
    form.append("file", file.files[0]);
    file.value = "";
    busy(change, async () => done(await api(`${url}/avatar`, { method: "POST", body: form })));
  };
  if (reset) reset.onclick = () => {
    if (!confirm("このサーバーでのBOTのアイコンを元に戻しますか？")) return;
    const form = new FormData();
    form.append("remove", "1");
    busy(reset, async () => done(await api(`${url}/avatar`, { method: "POST", body: form })));
  };

  const nick = el("input", { class: "input", value: p.nick, maxlength: 32, placeholder: p.default_name });
  const save = el("button", { class: "btn primary cut" }, icon("check"), "保存");
  save.onclick = () => busy(save, async () => done(await api(url, { method: "PATCH", json: { nick: nick.value } })));

  return card("eye", "このサーバーでのBOTの見た目", "名前とアイコンを、このサーバーだけ変えます。ほかのサーバーの表示は変わりません。",
    el("div", { class: "img-control" }, el("img", { class: "g-icon cut", src: p.avatar, alt: "BOTのアイコン" }),
      el("div", { class: "grow" }, el("b", { text: p.name }),
        el("small", { class: "muted", text: p.custom_avatar ? "このサーバー専用のアイコンを使っています" : "元のアイコンを使っています（PNG・JPEG・GIF、10MBまで）" }),
        el("div", { class: "row-btns" }, change, reset)), file),
    field("名前（32文字まで・空にすると元の名前）", nick, p.can_nick ? null : "BOTに「ニックネームの変更」の権限がないと変えられません。"),
    el("div", { class: "actions" }, save));
}

// VCT の自動お知らせ（ニュース・試合開始・試合結果）の投稿先
const VCT_NOTIFY = [
  ["news", "megaphone", "ニュース", "VCT FAN に新しい記事が出たら投稿します（5分ごとに確認）"],
  ["start", "bell", "試合開始", "試合が始まったら投稿します"],
  ["result", "trophy", "試合結果", "試合が終わったらスコアを投稿します"],
];

function vctNotifyCard() {
  const conf = state.data.vct_notify;
  const roles = state.data.bot_settings.roles;
  const roleName = (id) => {
    const r = roles.find((x) => x.id === id);
    return r ? `@${r.name}` : "（見つからないロール）";
  };
  const rows = VCT_NOTIFY.map(([kind, ico, label, description]) => {
    const cur = conf[kind];
    const channel = channelSelect(cur.channel_id, { textOnly: true });
    channel.firstChild.textContent = "投稿しない";
    if (cur.channel_id && cur.found === false) {
      channel.append(el("option", { value: cur.channel_id, selected: true, text: "（見つかりません）" }));
    }
    const role = el("select", { class: "input" }, el("option", { value: "", text: "メンションしない" }),
      roles.map((r) => el("option", { value: r.id, selected: r.id === cur.role_id, text: `@${r.name}` })));
    const save = el("button", { class: "btn primary cut" }, icon("check"), "保存");
    save.onclick = () => busy(save, async () => {
      const res = await api(`/api/guilds/${state.guildId}/vct-notify`, {
        method: "POST", json: { kind, channel_id: channel.value || null, role_id: channel.value ? role.value || null : null },
      });
      await loadGuild();
      return res;
    });
    const buttons = [save];
    if (kind === "news" && cur.channel_id && cur.found !== false) {
      const test = el("button", { class: "btn ghost cut", title: "いちばん新しいニュースを1件、いまのチャンネルに送ります" }, icon("megaphone"), "試しに1件送る");
      test.onclick = () => busy(test, () => api(`/api/guilds/${state.guildId}/vct-notify/test`, { method: "POST" }));
      buttons.push(test);
    }
    const on = cur.channel_id && cur.found !== false;
    const now = on ? `${channelName(cur.channel_id)} に投稿${cur.role_id ? `・${roleName(cur.role_id)} をメンション` : ""}`
      : cur.channel_id ? "チャンネルが見つかりません。選び直してください" : "投稿しない";
    return el("div", { class: "vct-row" },
      el("div", { class: "vct-head" }, icon(ico, "ico lg"),
        el("div", { class: "grow" }, el("b", { text: label }), el("small", { text: description }))),
      el("div", { class: "status" }, el("span", { class: `dot${on ? " on" : cur.channel_id ? " bad" : ""}` }), `現在: ${now}`),
      el("label", { class: "field" }, el("span", { text: "投稿するチャンネル" }), channel),
      el("label", { class: "field" }, el("span", { text: "一緒にメンションするロール" }), role),
      el("div", { class: "actions" }, buttons));
  });
  return el("div", { class: "wide-card" }, card("megaphone", "VCT の自動お知らせ",
    "VCT FAN のニュース・試合開始・試合結果を、決めたチャンネルに自動で投稿します。",
    el("div", { class: "vct-rows" }, rows)));
}

// 「BOTが使うチャンネル・ロール」の設定。ページごとに切り替えて、選んだらすぐ保存する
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
  let extra = null;
  const rankGame = { "ランクロール": ["valorant", "アイアン〜レディアント"], "Apexランクロール": ["apex", "ルーキー〜プレデター"] }[conf.pages[page].title];
  if (rankGame) {
    const [game, range] = rankGame;
    const make = el("button", { class: "btn cut" }, icon("plus"), `${conf.pages[page].title}をまとめて作る`);
    make.onclick = () => busy(make, async () => {
      const res = await api(`/api/guilds/${state.guildId}/rank-roles`, { method: "POST", json: { game } });
      await loadGuild();
      return res;
    });
    const note = game === "apex" ? "Apex アカウントを連携した人に、ランクに合わせて自動で付けます。" : "";
    extra = el("div", { class: "actions" }, make,
      el("span", { class: "muted", text: `${range}をランクの色で作ります。設定済みのロールはそのまま、同じ名前のロールがあればそれを使います。${note}` }));
  }
  return el("div", { class: "wide-card" }, card("gear", "BOTの設定", "BOTが使うチャンネル・ロール・カテゴリ・担当者。未設定の機能は動きません。",
    el("div", { class: "field" }, segment),
    extra,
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
    return el("div", { class: "list-row" }, icon({ intro_panel: "intro", wallet_panel: "points", level_panel: "levelup", achievement_panel: "trophy", apex_panel: "crosshair", apex_board: "server" }[p.kind] || "command"),
      el("div", { class: "grow" }, el("b", { text: p.label }), el("small", { text: channelName(p.channel_id) })), remove);
  });
  return card("list", "ピン止め中のパネル", "新しいメッセージが来るたびに一番下へ送り直しているパネルです。",
    el("div", { class: "list" }, rows.length ? rows : el("div", { class: "empty", text: "ピン止め中のパネルはありません。" })));
}

// ==========================================
// Twitch の配信通知（economy/twitch_notify.py）。画面で変えた内容は「保存」を押すまで反映しない
// ==========================================
async function twitchPage() {
  const d = await api(`/api/guilds/${state.guildId}/twitch`);
  const page = () => document.getElementById("page");
  const rerender = (res) => { if (page() && state.tab === "twitch") present(page(), twitchView(res)); };

  function twitchView(data) {
    const draft = structuredClone(data.settings);
    const enabled = el("input", { type: "checkbox", checked: draft.enabled, "aria-label": "Twitch 通知を使う" });
    const status = el("div", { class: "status" });
    const paint = () => status.replaceChildren(el("span", { class: `dot${draft.enabled ? " on" : ""}` }),
      draft.enabled ? `有効: ${data.poll_minutes}分ごとに配信中かを調べて、始まったら通知します` : "無効: 通知しません（設定は保存できます）");
    enabled.onchange = () => { draft.enabled = enabled.checked; paint(); };
    paint();

    const channel = channelSelect(draft.channel, { textOnly: true });
    if (draft.channel && !state.data.channels.some((c) => c.id === draft.channel)) {
      channel.append(el("option", { value: draft.channel, selected: true, text: "（見つかりません）" }));
    }
    channel.onchange = () => { draft.channel = channel.value || null; };
    const role = el("select", { class: "input" }, el("option", { value: "", text: "メンションしない" }),
      state.data.bot_settings.roles.map((r) => el("option", { value: r.id, selected: r.id === draft.role, text: `@${r.name}` })));
    role.onchange = () => { draft.role = role.value || null; };
    const message = el("input", { class: "input", value: draft.message, maxlength: 200, placeholder: data.default_message });
    message.oninput = () => { draft.message = message.value; };
    const names = el("textarea", { class: "input", rows: 6, placeholder: "例:\nexample_streamer\nhttps://www.twitch.tv/example" },
      draft.streamers.join("\n"));

    const saveTop = el("button", { class: "btn primary cut" }, icon("check"), "保存");
    const save = (button) => busy(button, async () => {
      const res = await api(`/api/guilds/${state.guildId}/twitch`, { method: "PUT",
        json: { settings: { ...draft, streamers: names.value.split("\n") } } });
      rerender(res);
      return res;
    });
    saveTop.onclick = () => save(saveTop);
    const saveBottom = el("button", { class: "btn primary cut" }, icon("check"), "保存");
    saveBottom.onclick = () => save(saveBottom);
    const test = el("button", { class: "btn ghost cut", title: "保存してある内容で、1人目の配信者の通知の見本を送ります（ロールのメンションは鳴らしません）" },
      icon("megaphone"), "試しに送る");
    test.onclick = () => busy(test, () => api(`/api/guilds/${state.guildId}/twitch/test`, { method: "POST" }));

    const rows = data.streamers.map((s) => el("div", { class: "list-row" },
      s.icon ? el("img", { class: "ico lg cut", src: s.icon, alt: "" }) : icon("stream", "ico lg"),
      el("div", { class: "grow" }, el("b", { text: s.name }),
        el("small", { text: s.live ? `配信中${s.title ? `: ${s.title}` : ""}` : `twitch.tv/${s.login}` })),
      el("span", { class: "status" }, el("span", { class: `dot${s.live ? " on" : ""}` }), s.live ? "配信中" : "オフライン")));

    // キーは BOT のコードのフォルダの .env から読む（Portainer の「Environment variables」に入れても BOT には届かない）
    const keyCard = data.api.secret ? null : el("div", { class: "wide-card" }, el("section", { class: "card cut guard-warn" },
      el("div", { class: "card-head" }, icon("alert", "ico lg"),
        el("div", {}, el("h2", { text: "TWITCH_CLIENT_SECRET が読み込まれていません" }),
          el("p", { text: "配信中かを調べるのに、Twitch のアプリの「クライアントの秘密」が要ります。BOT は .env のファイルからキーを読むので、Portainer の画面の「Environment variables」に入れても届きません。" }))),
      el("ol", { class: "guard-steps" },
        el("li", { text: "dev.twitch.tv/console →「アプリケーション」→ BOT のアプリの「管理」で、「クライアントID」と「新しい秘密」で出る「クライアントの秘密」を控える" }),
        el("li", { text: "サーバーの BOT のコードのフォルダにある .env を開き、TWITCH_CLIENT_SECRET=（クライアントの秘密）の 1 行を足して保存する（TWITCH_CLIENT_ID も同じアプリのものにする）" }),
        el("li", { text: "Portainer の Stacks → BOT のスタック → Editor →「Update the stack」を押す（Restart だけでは .env は読み直されません）" }),
        el("li", { text: "キーはチャットなどに貼らない" }))));

    return [
      ...pageHead("TWITCH // 配信通知", "Twitch通知",
        el("div", { class: "muted", text: "登録した配信者が配信を始めたら、チャンネルにお知らせします" }), saveTop),
      keyCard,
      data.api.error ? el("div", { class: "notice" }, icon("alert"), el("p", { text: `最後に調べたときのエラー: ${data.api.error}` })) : null,
      el("div", { class: "wide-card" }, card("stream", "Twitch 通知を使う",
        "配信が始まると、配信のタイトル・ゲーム・画面の画像つきで通知します。配信が終わると、その通知を「配信終了」（配信時間つき）に書き換えます。",
        el("div", { class: "guard-main" }, el("label", { class: "switch" }, enabled, el("b", { text: "Twitch 通知を使う" })), status),
        el("div", { class: "grid-2" },
          field("通知を送るチャンネル", channel, "配信が始まったら、ここに通知を送ります"),
          field("メンションするロール", role, "通知のときに、このロールの人に知らせます")),
        field("通知の文", message, "{name} が配信者の名前になります。空にすると、文なしで埋め込みだけを送ります。"),
        el("div", { class: "actions" }, test))),
      broadcasterCard(data),
      el("div", { class: "wide-card" }, card("users", "配信者",
        `Twitch のユーザー名か、チャンネルの URL を 1 行に 1 人ずつ書きます（最大 ${data.max} 人）。`,
        names,
        el("div", { class: "list" }, rows.length ? rows : el("div", { class: "empty", text: "まだ配信者が登録されていません。" })),
        el("div", { class: "actions" }, saveBottom))),
    ];
  }
  // 配信情報の編集パネル（cogs/twitch.py）で使う、配信者本人の Twitch の連携
  function broadcasterCard(data) {
    const b = data.broadcaster;
    const connect = el("a", { class: `btn ${b ? "ghost" : "primary"} cut`, href: `/twitch/connect?guild=${state.guildId}` },
      icon("link"), b ? "連携し直す" : "Twitch と連携");
    const unlink = b ? el("button", { class: "btn ghost cut" }, icon("trash"), "解除") : null;
    if (unlink) unlink.onclick = () => {
      if (!confirm(`${b.name} の連携を解除しますか？配信情報の編集パネルが使えなくなります。`)) return;
      busy(unlink, async () => { const res = await api(`/api/guilds/${state.guildId}/twitch/broadcaster`, { method: "DELETE" }); rerender(res); return res; });
    };
    const copy = el("button", { class: "btn ghost cut sm" }, icon("list"), "コピー");
    copy.onclick = async () => { try { await navigator.clipboard.writeText(data.redirect_url); toast("コピーしました。", "check"); } catch { toast("コピーできませんでした。手で選んでコピーしてください。", "alert"); } };
    return el("div", { class: "wide-card" }, card("edit", "配信情報の編集パネル",
      "Discord のパネルから、配信のタイトルとカテゴリーを変えられるようにします。配信者本人の Twitch で 1 回だけ連携すれば、あとは BOT が自動で更新し続けます。",
      el("div", { class: "list-row" }, icon("stream", "ico lg"),
        el("div", { class: "grow" }, el("b", { text: b ? b.name : "連携していません" }),
          el("small", { text: b ? `twitch.tv/${b.login}` : "配信者本人が、下のボタンから Twitch にログインして許可してください" })),
        el("span", { class: "status" }, el("span", { class: `dot${b ? " on" : ""}` }), b ? "連携中" : "未連携")),
      field("Twitch のアプリに登録する「OAuth のリダイレクト URL」",
        el("div", { class: "actions" }, el("input", { class: "input", value: data.redirect_url, readonly: true, onclick: (e) => e.target.select() }), copy),
        "連携する前に、dev.twitch.tv/console のアプリの「管理」で、この URL を「OAuth のリダイレクト URL」に追加して保存してください。"),
      el("p", { class: "hint", text: "パネルを使えるロールは「BOT設定」→ ロール →「Twitch配信情報の編集パネルを使えるロール」。パネルの設置は、置きたいチャンネルで /setup_twitch_panel（管理者）。" }),
      el("div", { class: "actions" }, connect, unlink)));
  }

  return twitchView(d);
}

// 荒らし対策（economy/antispam.py）。画面で変えた内容は「保存」を押すまで反映しない
// ==========================================
const GUARD_DURATIONS = [[1, "1分"], [5, "5分"], [10, "10分"], [30, "30分"], [60, "1時間"], [180, "3時間"], [360, "6時間"],
  [720, "12時間"], [1440, "1日"], [4320, "3日"], [10080, "1週間"], [40320, "28日（最長）"]];

async function guardPage() {
  const d = await api(`/api/guilds/${state.guildId}/antispam`);
  const draft = structuredClone(d.settings);
  const page = () => document.getElementById("page");
  let dirty = false;
  const bar = el("div", { class: "guard-bar cut hidden" });
  const touch = () => { dirty = true; bar.classList.remove("hidden"); };
  const rerender = (res) => { if (page() && state.tab === "guard") present(page(), guardView(res)); };

  const save = (button) => busy(button, async () => {
    const res = await api(`/api/guilds/${state.guildId}/antispam`, { method: "PUT", json: { settings: draft } });
    dirty = false;
    rerender(res);
    return res;
  });

  // data = 保存してある内容（サーバーから）。override = 画面に出す下書き（「おすすめの設定にする」のとき）
  function guardView(data, override = null) {
    Object.assign(d, data);
    Object.keys(draft).forEach((k) => delete draft[k]);
    Object.assign(draft, structuredClone(override || data.settings));
    dirty = false;
    bar.classList.add("hidden");
    const saveTop = el("button", { class: "btn primary cut" }, icon("check"), "保存");
    saveTop.onclick = () => save(saveTop);
    const saveBar = el("button", { class: "btn primary cut sm" }, icon("check"), "保存する");
    saveBar.onclick = () => save(saveBar);
    const undo = el("button", { class: "btn ghost cut sm", onclick: () => rerender(d) }, "取り消す");
    bar.replaceChildren(icon("alert"), el("span", { class: "grow", text: "未保存の変更があります" }), undo, saveBar);
    const rules = d.meta.rules;
    return [
      ...pageHead("GUARD // 荒らし対策", "荒らし対策",
        el("div", { class: "muted", text: "スパム・荒らしを見つけて自動で対処します" }), saveTop),
      guardMainCard(),
      guardPermCard(),
      el("h2", { class: "section-title", text: "メッセージのルール" }),
      el("div", { class: "guard-rules" }, rules.filter((r) => r.kind === "message").map(ruleCard)),
      el("h2", { class: "section-title", text: "参加のルール" }),
      el("div", { class: "guard-rules" }, rules.filter((r) => r.kind === "join").map(ruleCard)),
      el("div", { class: "grid wide-card" }, escalationCard(), exemptCard()),
      eventsCard(),
      bar,
    ];
  }

  function toggle(obj, key, label) {
    const input = el("input", { type: "checkbox", checked: !!obj[key], "aria-label": label });
    input.onchange = () => { obj[key] = input.checked; touch(); };
    return input;
  }

  function durationSelect(obj, key) {
    const list = GUARD_DURATIONS.some(([v]) => v === obj[key]) ? GUARD_DURATIONS : [[obj[key], `${obj[key]}分`], ...GUARD_DURATIONS];
    const select = el("select", { class: "input" }, list.map(([v, t]) => el("option", { value: v, selected: v === obj[key], text: t })));
    select.onchange = () => { obj[key] = Number(select.value); touch(); };
    return select;
  }

  function actionFields(obj, actions) {
    const select = el("select", { class: "input" }, Object.entries(actions).map(([k, t]) => el("option", { value: k, selected: k === obj.action, text: t })));
    const minutes = el("label", { class: "field" }, el("span", { text: "タイムアウトの長さ" }), durationSelect(obj, "minutes"));
    const paint = () => minutes.classList.toggle("hidden", obj.action !== "timeout");
    select.onchange = () => { obj.action = select.value; touch(); paint(); };
    paint();
    return [el("label", { class: "field" }, el("span", { text: "対処" }), select), minutes];
  }

  function guardMainCard() {
    const enabled = el("input", { type: "checkbox", checked: draft.enabled, "aria-label": "荒らし対策を使う" });
    const status = el("div", { class: "status" });
    const paint = () => {
      status.replaceChildren(el("span", { class: `dot${draft.enabled ? " on" : ""}` }),
        draft.enabled ? "有効: ルールに当てはまるメッセージ・参加に自動で対処します" : "無効: 何もしません（設定は保存できます）");
    };
    enabled.onchange = () => { draft.enabled = enabled.checked; touch(); paint(); };
    paint();
    const log = channelSelect(draft.log_channel, { textOnly: true });
    log.firstChild.textContent = "送らない";
    if (draft.log_channel && !state.data.channels.some((c) => c.id === draft.log_channel)) {
      log.append(el("option", { value: draft.log_channel, selected: true, text: "（見つかりません）" }));
    }
    log.onchange = () => { draft.log_channel = log.value || null; touch(); };
    const test = el("button", { class: "btn ghost cut", title: "保存してあるログのチャンネルに、試しのお知らせを1件送ります" }, icon("megaphone"), "試しに送る");
    test.onclick = () => busy(test, () => api(`/api/guilds/${state.guildId}/antispam/test`, { method: "POST" }));
    const reset = el("button", { class: "btn ghost cut" }, icon("reset"), "おすすめの設定にする");
    reset.onclick = () => {
      if (!confirm("ルールの数値・対処をおすすめの設定に戻しますか？（ログのチャンネル・対象外・NGワード・許可するサイトはそのまま。保存するまで反映しません）")) return;
      const keep = { enabled: draft.enabled, log_channel: draft.log_channel, dm_notice: draft.dm_notice,
        exempt_roles: draft.exempt_roles, exempt_channels: draft.exempt_channels };
      const words = draft.rules.words.words, allow = draft.rules.links.allow;
      const next = { ...structuredClone(d.meta.defaults), ...keep };
      next.rules.words.words = words;
      next.rules.links.allow = allow;
      present(page(), guardView(d, next));
      touch();
    };
    return el("div", { class: "wide-card" }, card("lock", "荒らし対策を使う",
      "ルールごとに「何を荒らしとみなすか」と「どう対処するか」を決めます。サーバー管理・メッセージ管理の権限を持つ人と BOT は対象になりません。",
      el("div", { class: "guard-main" },
        el("label", { class: "switch" }, enabled, el("b", { text: "荒らし対策を使う" })),
        status),
      el("div", { class: "grid-2" },
        field("検知したことを送るチャンネル（運営用）", log, "見つけた荒らしと、した対処を送ります。運営だけが見られるチャンネルがおすすめです。"),
        el("div", { class: "field" }, el("span", { text: "本人へのお知らせ" }),
          el("label", { class: "switch small" }, toggle(draft, "dm_notice", "本人にDMで知らせる"), "タイムアウト・キック・BAN のとき、本人に DM で理由を伝える"))),
      el("div", { class: "actions" }, test, reset)));
  }

  function guardPermCard() {
    const missing = d.perms.filter((p) => p.needed && !p.ok);
    if (!missing.length) return null;
    return el("div", { class: "wide-card" }, el("section", { class: "card cut guard-warn" },
      el("div", { class: "card-head" }, icon("alert", "ico lg"),
        el("div", {}, el("h2", { text: "BOT の権限が足りません" }),
          el("p", { text: `この設定だと「${missing.map((p) => p.for).join("・")}」をするのに、BOT に「${missing.map((p) => p.label).join("」「")}」の権限が要ります。` }))),
      el("ol", { class: "guard-steps" },
        el("li", { text: "Discord でサーバー名 →「サーバー設定」→「ロール」を開く" }),
        el("li", { text: `BOT のロール${d.bot_role ? `（${d.bot_role}）` : ""}を選び、「権限」で上の権限を ON にして保存` }),
        el("li", { text: "ロールの一覧で BOT のロールを、対処したい人のロールより上にドラッグする（下にあると、その人には対処できません）" }))));
  }

  function ruleCard(rule) {
    const conf = draft.rules[rule.key];
    const on = el("input", { type: "checkbox", checked: conf.on, "aria-label": `${rule.label}を見る` });
    const body = el("div", { class: "guard-rule-body" });
    const box = el("section", { class: `guard-rule cut${conf.on ? "" : " off"}` },
      el("div", { class: "guard-rule-head" }, icon(rule.icon, "ico lg"),
        el("div", { class: "grow" }, el("b", { text: rule.label }), el("small", { text: rule.desc })),
        el("label", { class: "switch" }, on)),
      body);
    on.onchange = () => { conf.on = on.checked; box.classList.toggle("off", !on.checked); touch(); };
    const params = rule.params.map((p) => {
      if (p.kind === "bool") {
        return el("label", { class: "switch small guard-wide" }, toggle(conf, p.key, p.label), p.label);
      }
      if (p.kind === "list") {
        const area = el("textarea", { class: "input", rows: 5, placeholder: p.key === "words" ? "例:\nNGワード1\nNGワード2" : "例:\nyoutube.com" });
        area.value = (conf[p.key] || []).join("\n");
        area.oninput = () => { conf[p.key] = area.value.split("\n").map((x) => x.trim()).filter(Boolean); touch(); };
        return el("label", { class: "field guard-wide" }, el("span", { text: `${p.label}（${(conf[p.key] || []).length}件）` }), area,
          p.hint ? el("small", { class: "hint", text: p.hint }) : null);
      }
      const input = el("input", { class: "input", type: "number", min: p.min, max: p.max, value: conf[p.key] });
      input.onchange = () => {
        const n = Math.max(p.min, Math.min(p.max, Math.round(Number(input.value) || p.min)));
        input.value = n;
        conf[p.key] = n;
        touch();
      };
      return el("label", { class: "field" }, el("span", { text: `${p.label}（${p.min}〜${p.max}${p.unit}）` }),
        el("div", { class: "guard-num" }, input, el("span", { class: "muted", text: p.unit })));
    });
    const actions = rule.kind === "message" ? d.meta.message_actions : d.meta.join_actions;
    body.append(el("div", { class: "guard-grid" },
      ...params,
      ...actionFields(conf, actions),
      rule.kind === "message"
        ? el("label", { class: "switch small guard-wide" }, toggle(conf, "delete", "メッセージを消す"), "当てはまったメッセージを消す")
        : null));
    return box;
  }

  function escalationCard() {
    const conf = draft.escalation;
    const num = (key, min, max, unit) => {
      const input = el("input", { class: "input", type: "number", min, max, value: conf[key] });
      input.onchange = () => { conf[key] = Math.max(min, Math.min(max, Math.round(Number(input.value) || min))); input.value = conf[key]; touch(); };
      return el("div", { class: "guard-num" }, input, el("span", { class: "muted", text: unit }));
    };
    return card("flame", "くり返す人への対処", "決めた時間のあいだに何度も違反した人には、ルールの対処より重い対処をします。",
      el("label", { class: "switch small" }, toggle(conf, "on", "くり返す人への対処を使う"), "使う"),
      el("div", { class: "grid-2" },
        field("この時間のあいだに（1〜72）", num("hours", 1, 72, "時間")),
        field("違反がこの回数になったら（2〜20）", num("count", 2, 20, "回"))),
      ...actionFields(conf, d.meta.escalation_actions));
  }

  // 対象外のロール・チャンネル（選んだものを並べ、× で外す）
  function picker(list, options, placeholder) {
    const chips = el("div", { class: "chips" });
    const select = el("select", { class: "input" });
    const paint = () => {
      chips.replaceChildren(...list.map((id) => {
        const o = options.find((x) => x.id === id);
        const chip = el("button", { type: "button", class: "chip cut", title: "外す" }, o ? o.name : "（見つかりません）", icon("cross"));
        chip.onclick = () => { list.splice(list.indexOf(id), 1); touch(); paint(); };
        return chip;
      }));
      if (!list.length) chips.append(el("span", { class: "muted", text: "なし" }));
      select.replaceChildren(el("option", { value: "", text: placeholder }),
        ...options.filter((o) => !list.includes(o.id)).map((o) => el("option", { value: o.id, text: o.name })));
    };
    select.onchange = () => { if (select.value) { list.push(select.value); touch(); paint(); } };
    paint();
    return [chips, select];
  }

  function exemptCard() {
    const roles = state.data.bot_settings.roles.map((r) => ({ id: r.id, name: `@${r.name}` }));
    const channels = [
      ...state.data.bot_settings.categories.map((c) => ({ id: c.id, name: `▾ ${c.name}（カテゴリー全体）` })),
      ...state.data.channels.map((c) => ({ id: c.id, name: `# ${c.name}` })),
    ];
    return card("shield", "対象外", "ここで選んだロールを持つ人・チャンネルでは、荒らし対策をしません（例: 信頼できるメンバー、BOT 用のチャンネル）。",
      el("div", { class: "field" }, el("span", { text: "対象外のロール" }), ...picker(draft.exempt_roles, roles, "ロールを追加…")),
      el("div", { class: "field" }, el("span", { text: "対象外のチャンネル・カテゴリー" }), ...picker(draft.exempt_channels, channels, "チャンネルを追加…")));
  }

  function eventsCard() {
    const rows = d.events.map((e) => el("div", { class: "log-row" },
      el("div", { class: "log-time", text: fmtTime(e.at) }),
      el("div", { class: "log-who" }, e.avatar ? avatar(e.avatar, "avatar sm") : icon("users"),
        e.user_id && e.avatar ? el("button", { class: "link", onclick: () => openMember(e.user_id), text: e.user || e.user_id })
          : el("span", { text: e.user || (e.user_id ? e.user_id : "サーバー全体") })),
      el("span", { class: "tag", text: e.label }),
      el("div", { class: "log-detail" }, el("span", { text: e.detail }),
        el("span", { class: "sub", text: ` → ${e.action}${e.channel ? `（${e.channel}）` : ""}` }))));
    return el("div", { class: "wide-card" }, card("list", "最近の検知", "荒らし対策が見つけて対処した記録です（新しい50件）。",
      el("div", { class: "logs" }, rows.length ? rows : el("div", { class: "empty", text: "まだ検知はありません。" }))));
  }

  return guardView(d);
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
  else if (item.missing_file) box.append(el("span", { class: "hex", text: "画像ファイルが見つかりません" }));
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
    el("div", {}, el("div", { class: "tile-label", text: label }), el("div", { class: "tile-value" }, value),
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
function memberList(people, value, empty) {
  return el("div", { class: "list" }, people.length ? people.map((p, i) =>
    el("button", { class: "list-row clickable", onclick: () => openMember(p.id) }, medal(i + 1), avatar(p.avatar, "avatar sm"),
      el("div", { class: "grow" }, el("b", { text: p.name }), value.sub ? value.sub(p) : null),
      el("span", { class: "lv", text: value.main(p) }))) : el("div", { class: "empty", text: empty }));
}

// 設定がどこまで済んでいるか（BOT設定・ショップから集める）
function setupItems() {
  const d = state.data;
  const conf = d.bot_settings.pages.flatMap((p) => p.items);
  const confDone = conf.filter((it) => it.value && it.found !== false).length;
  const onSale = state.items.filter((i) => i.active).length;
  const notifyText = (n) => (n.mode === "off" ? "通知しない" : n.mode === "channel" ? channelName(n.channel_id) : "達成した場所");
  return [
    { done: confDone === conf.length, label: "BOTが使うチャンネル・ロール", text: `${confDone} / ${conf.length} 設定済み`, tab: "settings" },
    { done: !!d.intro.channel_id, label: "自己紹介チャンネル", text: d.intro.channel_id ? channelName(d.intro.channel_id) : "未設定", tab: "settings" },
    { done: d.notify.levelup.mode !== "off", label: "レベルアップ通知", text: notifyText(d.notify.levelup), tab: "settings" },
    { done: d.notify.achievement.mode !== "off", label: "実績解除の通知", text: notifyText(d.notify.achievement), tab: "settings" },
    { done: d.panels.length > 0, label: "ピン止めパネル", text: d.panels.length ? `${d.panels.length}個 設置中` : "未設置", tab: "settings" },
    { done: onSale > 0, label: "ショップの商品", text: onSale ? `${onSale}個 販売中` : "販売中の商品なし", tab: "shop" },
  ];
}

async function homePage() {
  const d = await api(`/api/guilds/${state.guildId}/overview`);
  const s = d.stats, g = d.guild;
  const guild = state.me.guilds.find((x) => x.id === state.guildId);
  const maxLevel = Math.max(1, ...d.levels.map((l) => l.count));
  const setup = setupItems();
  const setupDone = setup.filter((x) => x.done).length;
  const quick = [["compose", "megaphone", "投稿を作る"], ["members", "users", "メンバー"], ["settings", "gear", "BOT設定"], ["discord", "shield", "サーバー設定"]];

  const hero = el("section", { class: "hero cut" },
    el("div", { class: "hero-stripes", "aria-hidden": "true" }, el("i"), el("i"), el("i")),
    el("div", { class: "hero-main" },
      guild?.icon ? el("img", { class: "hero-icon cut", src: guild.icon, alt: "" }) : el("div", { class: "hero-icon cut ph", text: (state.data.guild.name || "?").slice(0, 1) }),
      el("div", { class: "grow" },
        el("div", { class: "eyebrow", text: "OVERVIEW // ホーム" }),
        el("h1", { text: state.data.guild.name }),
        el("div", { class: "hero-meta" },
          el("span", {}, icon("users"), `${fmt(s.members)}人`),
          g.created_at ? el("span", {}, icon("calendar"), `${fmtDate(g.created_at)} 作成`) : null,
          el("span", {}, icon("bolt"), `ブースト Lv.${g.boost_tier}（${fmt(g.boosts)}）`),
          el("span", {}, icon("chat"), `チャンネル ${fmt(g.channels)}`),
          el("span", {}, icon("tag"), `ロール ${fmt(g.roles)}`)))),
    el("div", { class: "hero-actions" }, quick.map(([key, ico, label]) =>
      el("a", { class: "quick cut", href: `#/${state.guildId}/${key}` }, icon(ico), el("span", { text: label }), el("span", { class: "nav-arrow" })))));

  const activeRate = s.members ? s.active / s.members : 0;
  const tiles = el("div", { class: "tiles home-tiles" },
    tile("users", "メンバー", countNum(s.members), `活動あり ${fmt(s.active)}人（${pct(activeRate)}）`),
    tile("points", "FPの流通量", countNum(s.dp_total, " FP"), `1人平均 ${fmt(Math.round(s.dp_total / Math.max(1, s.members)))} FP`),
    tile("chat", "メッセージ", countNum(s.messages), `1人平均 ${fmt(Math.round(s.messages / Math.max(1, s.active)))}件`),
    tile("speaker", "VCの合計", countNum(s.vc_hours, "時間")),
    tile("trophy", "実績の解除", countNum(s.achievements)),
    tile("cart", "販売中の商品", countNum(s.items)));

  const setupPanel = el("section", { class: "card cut span-2" },
    el("div", { class: "card-head compact" }, icon("check"), el("h2", { text: "セットアップ" }),
      el("span", { class: "muted", text: `${setupDone} / ${setup.length}` })),
    bar(setupDone / setup.length),
    el("div", { class: "setup-list" }, setup.map((x) =>
      el("a", { class: "setup-row", href: `#/${state.guildId}/${x.tab}` },
        el("span", { class: `dot${x.done ? " on" : " bad"}` }),
        el("span", { class: "grow" }, el("b", { text: x.label }), el("small", { text: x.text })),
        el("span", { class: "nav-arrow" })))));

  return [
    hero,
    tiles,
    el("div", { class: "home-grid" },
      panel("levelup", "レベル TOP5", memberList(d.top, { main: (p) => `Lv.${p.level}`, sub: (p) => bar(p.progress) }, "まだ活動の記録がありません。")),
      panel("points", "FP TOP5", memberList(d.rich, { main: (p) => `${fmt(p.dp)} FP` }, "まだFPを持っている人がいません。")),
      panel("user_add", "最近参加したメンバー", el("div", { class: "list" }, d.newest.length ? d.newest.map((p) =>
        el("button", { class: "list-row clickable", onclick: () => openMember(p.id) }, avatar(p.avatar, "avatar sm"),
          el("div", { class: "grow" }, el("b", { text: p.name }), el("small", { text: `@${p.username}` })),
          el("span", { class: "muted small", text: fmtDate(p.joined_at) }))) : el("div", { class: "empty", text: "まだいません。" }))),
      panel("chart", "レベルの分布",
        el("div", { class: "hist" }, d.levels.map((l) =>
          el("div", { class: "hist-row" }, el("span", { class: "muted", text: l.label }), bar(l.count / maxLevel), el("b", { text: `${fmt(l.count)}人` }))))),
      setupPanel),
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
      ...(pages > 1 ? [pager] : []));
  }

  let timer = null;
  const search = el("input", { class: "input search", type: "search", placeholder: "名前・ユーザー名・IDで検索", value: state.memberQuery,
    oninput: (e) => { clearTimeout(timer); timer = setTimeout(() => { state.memberQuery = e.target.value; state.memberPage = 0; load().catch((err) => toast(err.message, "cross")); }, 250); } });
  const sort = el("select", { class: "input", onchange: (e) => { state.memberSort = e.target.value; state.memberPage = 0; load().catch((err) => toast(err.message, "cross")); } },
    SORTS.map(([k, label]) => el("option", { value: k, selected: k === state.memberSort, text: label })));
  await load();
  const admin = isAdmin() ? [
    el("button", { class: "btn ghost cut", onclick: () => openPointsSheet() }, icon("points"), "FP・XPをまとめて操作"),
    el("button", { class: "btn ghost cut", onclick: () => openResetSheet() }, icon("reset"), "全員のデータをリセット"),
  ] : [];
  return [
    ...pageHead("MEMBERS // メンバー", "メンバー", counter, csv, ...admin),
    el("div", { class: "toolbar" }, el("div", { class: "search-wrap" }, icon("users"), search), el("div", { class: "sort-wrap" }, sort)),
    listBox,
  ];
}

// FP・XP の付与・没収・設定。target: { kind: "member", id, name } を渡すと、その人だけに固定する
function pointsForm(fixed) {
  const kind = el("select", { class: "input" }, el("option", { value: "fp", text: "FP" }), el("option", { value: "xp", text: "XP" }));
  const mode = el("select", { class: "input" });
  const paintModes = () => {
    const keep = mode.value;
    const modes = [["add", "付与する（増やす）"], ["remove", "没収する（減らす）"]];
    if (kind.value === "fp") modes.push(["set", "この値にする（上書き）"]);
    mode.replaceChildren(...modes.map(([k, label]) => el("option", { value: k, selected: k === keep, text: label })));
  };
  kind.onchange = paintModes;
  paintModes();
  const amount = el("input", { class: "input", type: "number", min: 0, placeholder: "例: 500" });
  let target = null, role = null, roleField = null;
  if (!fixed) {
    role = el("select", { class: "input" }, el("option", { value: "", text: "ロールを選ぶ" }),
      state.data.bot_settings.roles.map((r) => el("option", { value: r.id, text: `@${r.name}` })));
    roleField = field("ロール", role);
    target = el("select", { class: "input" }, el("option", { value: "role", text: "ロールを持っている人" }), el("option", { value: "all", text: "サーバーの全員（BOTを除く）" }));
    target.onchange = () => roleField.classList.toggle("hidden", target.value !== "role");
  }
  const body = () => {
    const t = fixed ? "member" : target.value;
    if (t === "role" && !role.value) throw new Error("ロールを選んでください。");
    if (amount.value === "") throw new Error("数を入力してください。");
    return { kind: kind.value, mode: mode.value, amount: amount.value, target: t, target_id: fixed ? fixed.id : role.value || null };
  };
  const describe = (b) => {
    const who = fixed ? fixed.name : b.target === "all" ? "サーバーの全員" : `@${state.data.bot_settings.roles.find((r) => r.id === b.target_id)?.name} の人`;
    const verb = { add: "付与", remove: "没収", set: "に設定" }[b.mode];
    return `${who}の ${b.kind.toUpperCase()} を ${fmt(b.amount)} ${verb}します。よろしいですか？`;
  };
  const send = (button, after) => busy(button, async () => {
    const b = body();
    if (!confirm(describe(b))) return null;
    const res = await api(`/api/guilds/${state.guildId}/points`, { method: "POST", json: b });
    if (after) await after();
    return res;
  });
  const nodes = [
    ...(fixed ? [] : [field("対象", target), roleField]),
    field("種類", kind), field("操作", mode), field("数", amount, "XP を増やしてレベルが上がると、レベルアップ報酬の FP も入ります。"),
  ];
  return { nodes, send };
}

function openPointsSheet() {
  const form = pointsForm(null);
  const run = el("button", { class: "btn primary cut" }, icon("check"), "実行");
  const close = sheet("drawer", "points", "FP・XPをまとめて操作", form.nodes,
    [el("button", { class: "btn ghost cut", onclick: () => close() }, "閉じる"), run]);
  run.onclick = () => form.send(run, async () => { close(); await renderPage(); });
}

function openResetSheet() {
  const part = el("select", { class: "input" }, state.data.resets.map((r) => el("option", { value: r.key, text: r.label })));
  const confirmText = el("input", { class: "input", placeholder: "リセット" });
  const run = el("button", { class: "btn danger cut" }, icon("reset"), "リセットする");
  const close = sheet("drawer", "reset", "サーバー全員のデータをリセット", [
    el("div", { class: "notice" }, icon("alert"), el("p", { text: "サーバーの全員のデータを、選んだ項目だけ消します。元に戻せません。" })),
    field("リセットする項目", part, "実績をリセットしても、受け取り済みの報酬（FP・XP・称号）はそのまま残ります。"),
    field("確認のため「リセット」と入力", confirmText),
  ], [el("button", { class: "btn ghost cut", onclick: () => close() }, "閉じる"), run]);
  run.onclick = () => busy(run, async () => {
    const label = state.data.resets.find((r) => r.key === part.value).label;
    if (confirmText.value.trim() !== "リセット") throw new Error("確認のため「リセット」と入力してください。");
    if (!confirm(`サーバー全員の「${label}」をリセットします。本当によろしいですか？`)) return null;
    const res = await api(`/api/guilds/${state.guildId}/reset-server`, { method: "POST", json: { part: part.value, confirm: confirmText.value } });
    close();
    await renderPage();
    return res;
  });
}

function memberRow(m, rank) {
  return el("button", { class: "mrow", onclick: () => openMember(m.id) },
    el("span", { class: "rank-cell" }, state.memberSort === "joined" ? el("span", { class: "rank", text: `#${rank}` }) : medal(rank)),
    el("span", { class: "who" }, avatar(m.avatar), el("span", { class: "who-text" }, el("b", { text: m.name }), el("small", { text: `@${m.username}` }))),
    el("span", { class: "lv-cell" }, el("span", { class: "lv", text: `Lv.${m.level}` }), bar(m.progress)),
    el("span", { class: "num", text: fmt(m.dp) }),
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
      el("div", { class: "roles" }, m.roles.map((r) => el("span", { class: "role" }, el("i", { style: `background:${r.color || "#8C94A2"}` }), r.name)))));

  const statsBox = el("div", { class: "tiles small" },
    el("div", { class: "tile cut wide" }, icon("levelup"),
      el("div", { class: "grow" }, el("div", { class: "tile-label", text: "レベル" }),
        el("div", { class: "tile-value", text: `Lv.${s.level}` }), bar(s.progress),
        el("div", { class: "tile-sub", text: `${fmt(s.xp_in_level)} / ${fmt(s.xp_needed)} XP（累計 ${fmt(s.xp)} XP）` }))),
    tile("points", "FP", fmt(s.dp)),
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
    const view = { timeline: timelineView, achievements: achievementsView, items: itemsView, intro: introView, edit: editView }[key]();
    if (body.isConnected) swap(body, view);  // 最初の表示はページ全体の動きにまかせる
    else body.replaceChildren(...clean(view));
  }
  for (const [key, ico, label] of tabs) {
    subTabs.append(el("button", { "data-key": key, onclick: () => { if (key === "achievements" && state.memberTab === key) state.memberAchCat = null; show(key); } }, icon(ico), label));
  }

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
    const groups = d.categories.map((c) => {
      const list = d.achievements.filter((a) => a.category === c.key);
      const got = list.filter((a) => a.unlocked_at).length;
      return { ...c, list, ratio: list.length ? got / list.length : 0, main: `${got}`, mainSub: `/ ${list.length}`,
        foot: got === list.length && list.length ? "コンプリート" : `あと ${list.length - got}個` };
    }).filter((c) => c.list.length);
    const row = (a, c) => {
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
      return el("div", { class: `ach-row${a.unlocked_at ? " done" : ""}`, style: `--cat:${c.color}` },
        el("span", { class: "ach-mark", "aria-hidden": "true" }),
        el("div", { class: "grow" },
          el("div", {}, el("b", { text: hidden ? "？？？（シークレット）" : a.name })),
          el("small", { class: "muted", text: hidden ? "条件は非公開です" : a.desc }),
          bar(a.ratio, c.color)),
        el("div", { class: "ach-state" },
          el("small", { class: a.unlocked_at ? "ok-text" : "muted", text: a.unlocked_at ? `${fmtDate(a.unlocked_at)} 達成` : a.label || "" }),
          el("small", { class: "muted", text: `サーバー達成率 ${pct(a.rate)}` })),
        btn);
    };
    const all = d.achievements.length;
    const recent = d.achievements.filter((a) => a.unlocked_at).sort((x, y) => y.unlocked_at.localeCompare(x.unlocked_at)).slice(0, 3);
    const catOf = new Map(d.categories.map((c) => [c.key, c]));
    const summary = el("div", { class: "ach-summary cut" },
      el("div", { class: "ach-total" }, el("div", { class: "tile-label", text: "実績の達成" }),
        el("div", { class: "tile-value" }, `${done}`, el("small", { text: ` / ${all}` })), bar(all ? done / all : 0)),
      el("div", { class: "ach-recent" }, el("div", { class: "tile-label", text: "最近の解除" }),
        recent.length ? recent.map((a) => el("div", { class: "recent-row" }, icon(`cat_${a.category}`),
          el("span", { class: "grow", text: a.name }), el("small", { class: "muted", text: fmtDate(a.unlocked_at) })))
          : el("div", { class: "empty", text: "まだ解除した実績はありません。" })));
    return achBrowser({
      groups, current: state.memberAchCat, summary,
      onOpen: (key) => { state.memberAchCat = key; swap(body, achievementsView()); },
      rows: (c) => c.list.map((a) => row(a, catOf.get(a.category) || c)),
    });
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
    const points = pointsForm({ id: m.id, name: m.name });
    const give = el("button", { class: "btn primary cut" }, icon("points"), "実行");
    give.onclick = () => points.send(give, reload);
    let apexPanel = null;
    if (d.apex) {
      const unlink = el("button", { class: "btn danger cut" }, icon("trash"), "連携を解除");
      unlink.onclick = () => {
        if (!confirm(`${m.name} の Apex の連携（${d.apex.player}）を解除しますか？ランクロールも外れます。`)) return;
        act(unlink, "/apex", { method: "DELETE" });
      };
      apexPanel = panel("crosshair", "Apex の連携",
        el("div", { class: "list-row" }, el("div", { class: "grow" }, el("b", { text: `${d.apex.player}（${d.apex.platform}）` }),
          el("small", { text: `${d.apex.rank} ・ ${fmt(d.apex.rp)} RP ・ Lv.${fmt(d.apex.level)} ・ ${d.apex.status}（${d.apex.updated}の情報）` }))),
        el("p", { class: "hint", text: "ほかの人の名前で登録されているときなどに解除できます。" }),
        el("div", { class: "actions" }, unlink));
    }
    return [el("div", { class: "grid" },
      panel("points", "FP・XPを増やす・減らす", ...points.nodes, el("div", { class: "actions" }, give)),
      apexPanel,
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
  const groups = d.categories.filter((c) => c.achievements.length).map((c) => {
    const avg = c.achievements.reduce((t, a) => t + a.rate, 0) / c.achievements.length;
    const reached = c.achievements.filter((a) => a.count > 0).length;
    return { ...c, list: c.achievements, ratio: avg, main: pct(avg), mainSub: "平均達成率",
      foot: `${c.achievements.length}個 ・ 誰かが達成 ${reached}個` };
  });
  const all = d.categories.flatMap((c) => c.achievements);
  const unlocks = all.reduce((t, a) => t + a.count, 0);
  const avg = all.length ? all.reduce((t, a) => t + a.rate, 0) / all.length : 0;
  const row = (a, c) => el("div", { class: "ach-row", style: `--cat:${c.color}` },
    el("span", { class: "ach-mark", "aria-hidden": "true" }),
    el("div", { class: "grow" },
      el("div", {}, el("b", { text: a.name }), a.secret ? el("span", { class: "tag", text: "シークレット" }) : null,
        !a.auto ? el("span", { class: "tag", text: "運営承認・イベント" }) : null),
      el("small", { class: "muted", text: a.desc }),
      bar(a.rate, c.color)),
    el("div", { class: "ach-state" },
      el("b", { text: pct(a.rate) }), el("small", { class: "muted", text: `${fmt(a.count)}人が達成` }),
      el("small", { class: "muted", text: `+${fmt(a.reward_dp)} FP / +${a.reward_xp} XP${a.reward_title ? ` ・ 称号「${a.reward_title}」` : ""}` })));
  const box = el("div");
  const draw = () => achBrowser({
    groups, current: state.achCat,
    summary: el("div", { class: "tiles" },
      tile("trophy", "実績の数", countNum(all.length), `${groups.length}カテゴリー`),
      tile("users", "記録のあるメンバー", countNum(d.total)),
      tile("check", "解除された回数", countNum(unlocks)),
      tile("chart", "平均達成率", pct(avg))),
    onOpen: (key) => { state.achCat = key; swap(box, draw()); window.scrollTo({ top: 0, behavior: reduceMotion() ? "auto" : "smooth" }); },
    rows: (c) => c.list.map((a) => row(a, c)),
  });
  box.append(...draw());
  return [
    ...pageHead("ACHIEVEMENTS // 実績", "実績の達成状況", el("div", { class: "muted", text: `記録のあるメンバー ${fmt(d.total)}人` })),
    box,
  ];
}

// 実績をカテゴリーごとに見る: 一覧（カード）→ 開くとそのカテゴリーの実績。上のチップで他のカテゴリーへ移れる
function achBrowser({ groups, current, summary, onOpen, rows }) {
  const open = groups.find((c) => c.key === current);
  if (!open) {
    return [summary,
      el("div", { class: "cat-grid" }, groups.map((c) =>
        el("button", { class: "cat-card cut", type: "button", style: `--cat:${c.color}`, onclick: () => onOpen(c.key), "aria-label": `${c.name}の実績を開く` },
          el("div", { class: "cat-top" }, icon(`cat_${c.key}`, "ico lg"),
            el("span", { class: "cat-count" }, el("b", { text: c.main }), el("small", { text: c.mainSub }))),
          el("div", { class: "cat-name", text: c.name }),
          bar(c.ratio, c.color),
          el("div", { class: "cat-foot" }, el("span", { text: c.foot }), el("span", { class: "cat-open" }, "開く", el("span", { class: "nav-arrow" }))))))];
  }
  const chips = el("div", { class: "cat-chips", role: "tablist", "aria-label": "カテゴリー" }, groups.map((c) =>
    el("button", { class: `chip cut${c.key === open.key ? " active" : ""}`, type: "button", role: "tab", "aria-selected": c.key === open.key ? "true" : "false",
      style: `--cat:${c.color}`, onclick: () => onOpen(c.key) }, icon(`cat_${c.key}`), c.name)));
  return [
    el("div", { class: "cat-nav" },
      el("button", { class: "back", type: "button", onclick: () => onOpen(null) }, icon("prev"), "カテゴリー一覧"), chips),
    el("section", { class: "card cut cat-detail", style: `--cat:${open.color}` },
      el("div", { class: "card-head compact" }, icon(`cat_${open.key}`, "ico lg"),
        el("div", { class: "grow" }, el("h2", { text: open.name }), el("p", { text: open.foot })),
        el("span", { class: "cat-count" }, el("b", { text: open.main }), el("small", { text: open.mainSub }))),
      bar(open.ratio, open.color),
      el("div", { class: "list ach-list" }, rows(open))),
  ];
}

// ==========================================
// サーバー設定（Discordサーバーそのものの設定。BOTが代わりに変更する）
// ==========================================
async function discordPage() {
  const d = await api(`/api/guilds/${state.guildId}/discord`);
  return discordView(d);
}

// 名前・アイコンを変えたら、ヘッダーのサーバー選択にも反映する
function syncGuild(g) {
  const entry = state.me.guilds.find((x) => x.id === g.id);
  if (entry) Object.assign(entry, { name: g.name, icon: g.icon });
  if (state.data?.guild.id === g.id) state.data.guild.name = g.name;
  document.querySelectorAll(`select option[value="${g.id}"]`).forEach((o) => { o.textContent = g.name; });
}

function discordView(d) {
  const v = d.values, o = d.options;
  const locked = !d.bot_can_manage;
  const url = `/api/guilds/${state.guildId}/discord`;
  const redraw = (res) => {
    syncGuild(res.guild);
    const page = document.getElementById("page");
    if (page && state.tab === "discord") present(page, discordView(res));
  };
  const saveButton = (collect) => {
    const btn = el("button", { class: "btn primary cut", disabled: locked }, icon("check"), "保存");
    btn.onclick = () => busy(btn, async () => {
      const res = await api(url, { method: "PATCH", json: collect() });
      redraw(res);
      return res;
    });
    return btn;
  };
  const chanSelect = (list, selected, noneLabel) => {
    const select = el("select", { class: "input", disabled: locked }, noneLabel ? el("option", { value: "", text: noneLabel }) : null);
    const groups = new Map();
    for (const ch of list) {
      if (!groups.has(ch.category)) groups.set(ch.category, []);
      groups.get(ch.category).push(ch);
    }
    for (const [category, channels] of groups) {
      select.append(el("optgroup", { label: category || "カテゴリーなし" },
        channels.map((ch) => el("option", { value: ch.id, selected: ch.id === selected, text: `${ch.name}` }))));
    }
    if (!noneLabel && !selected) select.prepend(el("option", { value: "", selected: true, text: "選んでください" }));
    return select;
  };
  const choices = (name, list, selected, disabledFn = () => false) => {
    const box = el("div", { class: "choices", role: "radiogroup" }, list.map((c) =>
      el("label", { class: `choice${disabledFn(c.value) ? " off" : ""}` },
        el("input", { type: "radio", name, value: c.value, checked: c.value === selected, disabled: locked || disabledFn(c.value) }),
        el("span", { class: "choice-text" }, el("b", { text: c.label }), c.desc ? el("small", { text: c.desc }) : null))));
    return { node: box, value: () => box.querySelector("input:checked")?.value };
  };
  const toggle = (checked, label) => {
    const input = el("input", { type: "checkbox", checked, disabled: locked });
    return { node: el("label", { class: "switch" }, input, label), input };
  };

  // --- アイコン・バナー ---
  const imageControl = (kind, current, label, hint) => {
    const file = el("input", { type: "file", accept: "image/png,image/jpeg,image/gif", class: "hidden" });
    const change = el("button", { class: "btn ghost cut sm", type: "button", disabled: locked }, icon("image"), current ? "変更" : "画像を選ぶ");
    const remove = current ? el("button", { class: "btn ghost cut sm", type: "button", disabled: locked }, icon("trash"), "外す") : null;
    const send = (form, btn) => busy(btn, async () => {
      form.append("kind", kind);
      const res = await api(`${url}/image`, { method: "POST", body: form });
      redraw(res);
      return res;
    });
    change.onclick = () => file.click();
    file.onchange = () => {
      if (!file.files[0]) return;
      const form = new FormData();
      form.append("file", file.files[0]);
      send(form, change);
      file.value = "";
    };
    if (remove) remove.onclick = () => {
      if (!confirm(`${label}を外しますか？`)) return;
      const form = new FormData();
      form.append("remove", "1");
      send(form, remove);
    };
    const preview = kind === "icon"
      ? (current ? el("img", { class: "g-icon cut", src: current, alt: label }) : el("div", { class: "g-icon cut ph", text: (v.name || "?").slice(0, 1) }))
      : (current ? el("img", { class: "g-banner cut", src: current, alt: label }) : el("div", { class: "g-banner cut ph" }, icon("image", "ico lg")));
    return el("div", { class: `img-control ${kind}` }, preview,
      el("div", { class: "grow" }, el("b", { text: label }), el("small", { class: "muted", text: hint }),
        el("div", { class: "row-btns" }, change, remove)), file);
  };

  const name = el("input", { class: "input", value: v.name, maxlength: 100, minlength: 2, disabled: locked });
  const desc = d.community ? el("textarea", { class: "input", maxlength: 120, rows: 3, disabled: locked, placeholder: "サーバー招待やサーバー一覧に出る説明" }, v.description) : null;
  const profile = card("globe", "プロフィール", "サーバー名・アイコン・バナー。Discordのサーバー一覧や招待に表示されます。",
    el("div", { class: "img-controls" },
      imageControl("icon", d.guild.icon, "サーバーアイコン", `PNG・JPEG${d.animated_icon ? "・GIF" : ""}（10MBまで）。512×512以上の正方形がおすすめ`),
      d.banner_allowed
        ? imageControl("banner", d.guild.banner, "サーバーバナー", `PNG・JPEG${d.animated_banner ? "・GIF" : ""}（10MBまで）。16:9 がおすすめ`)
        : el("div", { class: "img-control banner locked" }, el("div", { class: "g-banner cut ph" }, icon("lock", "ico lg")),
          el("div", { class: "grow" }, el("b", { text: "サーバーバナー" }), el("small", { class: "muted", text: "サーバーブーストのレベル2以上で使えます。" })))),
    field("サーバー名（2〜100文字）", name),
    desc ? field("サーバーの説明（120文字まで）", desc) : el("p", { class: "hint", text: "サーバーの説明は、コミュニティを有効にしたサーバーで設定できます。" }),
    el("div", { class: "actions" }, saveButton(() => (desc ? { name: name.value, description: desc.value } : { name: name.value }))));

  const sysChannel = chanSelect(o.text, v.system_channel, "なし（送らない）");
  const flagInputs = o.system_flags.map((f) => [f.key, toggle(v.system_flags[f.key], f.label)]);
  const system = card("megaphone", "システムメッセージ", "参加・ブーストなど、Discordが自動で送るお知らせの送り先と種類。",
    field("送るチャンネル", sysChannel),
    el("div", { class: "toggles" }, flagInputs.map(([, t]) => t.node)),
    el("div", { class: "actions" }, saveButton(() => ({
      system_channel: sysChannel.value || null,
      system_flags: Object.fromEntries(flagInputs.map(([k, t]) => [k, t.input.checked])),
    }))));

  let community = null;
  if (d.community) {
    const rules = chanSelect(o.text, v.rules_channel, null);
    const updates = chanSelect(o.text, v.public_updates_channel, null);
    community = card("flag", "コミュニティ", "コミュニティサーバーに必要なチャンネル。空にはできません。",
      field("ルールやガイドラインのチャンネル", rules),
      field("Discordからのお知らせを受け取るチャンネル", updates, "コミュニティ運営者向けの更新が届きます"),
      el("div", { class: "actions" }, saveButton(() => ({ rules_channel: rules.value, public_updates_channel: updates.value }))));
  }

  const afkChannel = chanSelect(o.voice, v.afk_channel, "なし");
  const afkTimeout = el("select", { class: "input", disabled: locked },
    o.afk_timeouts.map((t) => el("option", { value: t.value, selected: t.value === v.afk_timeout, text: t.label })));
  const afk = card("clock", "AFK（放置）", "しばらく話していない人を、自動でAFKチャンネルへ移します。",
    field("AFKチャンネル", afkChannel),
    field("AFKになるまでの時間", afkTimeout),
    el("div", { class: "actions" }, saveButton(() => ({ afk_channel: afkChannel.value || null, afk_timeout: Number(afkTimeout.value) }))));

  const verification = choices("verification", o.verification, v.verification_level, (x) => d.community && x === "none");
  const filter = choices("content_filter", o.content_filter, v.explicit_content_filter, (x) => d.community && x !== "all_members");
  const notifications = choices("notifications", o.notifications, v.default_notifications);
  const progress = toggle(v.premium_progress_bar, "ブーストの進捗バーをチャンネル一覧に表示する");
  const safety = card("shield", "安全・通知", "参加したばかりのアカウントの発言制限、画像・動画の自動チェック、新しく参加した人の通知の初期設定。",
    el("div", { class: "choice-cols" },
      el("div", { class: "field" }, el("span", { text: "認証レベル" }), verification.node),
      el("div", { class: "field" }, el("span", { text: "不適切なメディアのフィルター" }), filter.node),
      el("div", { class: "field" }, el("span", { text: "通知のデフォルト" }), notifications.node,
        el("div", { class: "toggles boost" }, progress.node))),
    d.community ? el("p", { class: "hint", text: "コミュニティサーバーでは、認証レベル「なし」と、すべてのメンバー以外のフィルターは選べません。" }) : null,
    el("div", { class: "actions" }, saveButton(() => ({
      verification_level: verification.value(), explicit_content_filter: filter.value(),
      default_notifications: notifications.value(), premium_progress_bar: progress.input.checked,
    }))));

  const warn = locked ? el("section", { class: "card cut warn-card", role: "alert" },
    el("div", { class: "card-head" }, icon("alert", "ico lg"),
      el("div", {}, el("h2", { text: "BOTに「サーバー管理」の権限がありません" }),
        el("p", { text: "Discordの「サーバー設定 → ロール」で、BOTのロールに「サーバー管理」を付けると、ここから変更できるようになります。今は表示だけです。" })))) : null;

  return [
    ...pageHead("DISCORD // サーバー設定", "サーバー設定", el("div", { class: "muted", text: "Discordサーバーそのものの設定をBOTが変更します" })),
    warn,
    el("div", { class: "grid discord-grid" }, profile, system, community, afk, safety),
    el("p", { class: "muted small foot-note", text: "変更はDiscordの監査ログ（「Webダッシュボードから変更」）と、このダッシュボードの操作ログに残ります。" }),
  ];
}

// ==========================================
// 投票
// ==========================================
const DEADLINES = [["", "締め切らない（あとで手動で締め切る）"], ["3600", "1時間後"], ["10800", "3時間後"], ["21600", "6時間後"],
  ["43200", "12時間後"], ["86400", "1日後"], ["259200", "3日後"], ["604800", "1週間後"], ["custom", "日時を指定…"]];

async function pollsPage() {
  const d = await api(`/api/guilds/${state.guildId}/polls`);
  const open = d.polls.filter((p) => p.status === "open"), closed = d.polls.filter((p) => p.status !== "open");
  const create = el("button", { class: "btn primary cut", onclick: () => openPollForm() }, icon("plus"), "新しい投票");
  const section = (title, list, empty) => [
    el("h2", { class: "section-title", text: `${title}（${list.length}）` }),
    list.length ? el("div", { class: "poll-grid" }, list.map(pollCard)) : el("div", { class: "empty", text: empty }),
  ];
  return [
    ...pageHead("POLLS // 投票", "投票", el("div", { class: "muted", text: "リストから選んで投票するパネルを、チャンネルに投稿します" }), create),
    ...section("受付中", open, "受付中の投票はありません。「新しい投票」から作れます。"),
    ...section("締め切った投票", closed, "まだありません。"),
  ];
}

function pollCard(p) {
  const isOpen = p.status === "open";
  const when = isOpen ? (p.closes_at ? `締め切り ${fmtTime(new Date(p.closes_at * 1000).toISOString())}` : "手動で締め切り")
    : `締め切り済み ${fmtTime(p.closed_at)}`;
  const rows = p.results.map((r, i) => el("div", { class: `poll-opt${r.leader && p.total ? " lead" : ""}` },
    el("div", { class: "poll-opt-head" }, el("b", { text: `${i + 1}. ${r.label}` }),
      el("span", { class: "muted", text: `${Math.round(r.ratio * 100)}% ・ ${fmt(r.count)}票` })),
    bar(r.ratio, r.leader && p.total ? "linear-gradient(90deg, #35D3F2, #4C9DFF)" : "#4C5566")));
  const actions = [];
  if (p.url) actions.push(el("a", { class: "btn ghost cut sm", href: p.url, target: "_blank", rel: "noopener" }, icon("link"), "Discordで見る"));
  if (isOpen) {
    const close = el("button", { class: "btn ghost cut sm" }, icon("lock"), "締め切る");
    close.onclick = () => {
      if (!confirm(`「${p.title}」を締め切りますか？`)) return;
      busy(close, async () => { const res = await api(`/api/guilds/${state.guildId}/polls/${p.id}/close`, { method: "POST" }); await renderPage(); return res; });
    };
    actions.push(close);
  }
  const del = el("button", { class: "btn ghost cut sm" }, icon("trash"), "削除");
  del.onclick = () => {
    if (!confirm(`「${p.title}」を削除しますか？Discordのパネルも消えて、元に戻せません。`)) return;
    busy(del, async () => { const res = await api(`/api/guilds/${state.guildId}/polls/${p.id}`, { method: "DELETE" }); await renderPage(); return res; });
  };
  actions.push(del);
  const tags = [el("span", { class: `tag${isOpen ? " ok" : ""}`, text: isOpen ? "受付中" : "締め切り" })];
  if (p.hide_results) tags.push(el("span", { class: "tag", text: "結果は締め切り後に公開" }));
  if (p.max_choices > 1) tags.push(el("span", { class: "tag", text: `${p.max_choices}つまで選べる` }));
  return el("section", { class: "card cut poll-card" },
    el("div", { class: "card-head" }, icon("chart", "ico lg"),
      el("div", { class: "grow" }, el("h2", {}, p.title, ...tags),
        el("p", { text: `${p.channel || "（チャンネルが見つかりません）"} ・ ${when} ・ ${fmt(p.voters)}人が投票` }))),
    p.description ? el("p", { class: "poll-desc", text: p.description }) : null,
    el("div", { class: "poll-opts" }, rows),
    el("div", { class: "actions" }, actions));
}

function openPollForm() {
  const channel = channelSelect(null, { textOnly: true });
  const title = el("input", { class: "input", maxlength: 150, placeholder: "例: 次のイベントで遊ぶゲームは？" });
  const desc = el("textarea", { class: "input", maxlength: 1000, rows: 3, placeholder: "補足があれば（任意）" });
  const optBox = el("div", { class: "poll-inputs" });
  const addBtn = el("button", { class: "btn ghost cut sm", type: "button" }, icon("plus"), "選択肢を追加");
  const maxSel = el("select", { class: "input" });
  const paintMax = () => {
    const n = Math.max(2, optBox.children.length), keep = Number(maxSel.value || 1);
    maxSel.replaceChildren(...Array.from({ length: n }, (_, i) => el("option", { value: i + 1, selected: i + 1 === Math.min(keep, n), text: i === 0 ? "1つだけ" : `${i + 1}つまで` })));
  };
  const addOption = (value = "") => {
    const input = el("input", { class: "input", maxlength: 80, value, placeholder: `選択肢 ${optBox.children.length + 1}` });
    const remove = el("button", { class: "btn ghost cut sm", type: "button", title: "この選択肢を消す" }, icon("cross"));
    const row = el("div", { class: "poll-input" }, input, remove);
    remove.onclick = () => { if (optBox.children.length > 2) { row.remove(); refresh(); } };
    optBox.append(row);
    refresh();
  };
  const refresh = () => {
    addBtn.disabled = optBox.children.length >= 10;
    [...optBox.children].forEach((row, i) => { row.querySelector("input").placeholder = `選択肢 ${i + 1}`; });
    paintMax();
  };
  addBtn.onclick = () => addOption();
  addOption(); addOption();

  const deadline = el("select", { class: "input" }, DEADLINES.map(([v, label]) => el("option", { value: v, text: label })));
  const custom = el("input", { class: "input hidden", type: "datetime-local" });
  deadline.onchange = () => custom.classList.toggle("hidden", deadline.value !== "custom");
  const hide = el("input", { type: "checkbox" });

  const post = el("button", { class: "btn primary cut" }, icon("megaphone"), "投稿する");
  const close = sheet("drawer", "chart", "新しい投票", [
    field("投稿するチャンネル", channel),
    field("タイトル", title),
    field("説明（任意）", desc),
    el("div", { class: "field" }, el("span", { text: "選択肢（2〜10個）" }), optBox, el("div", {}, addBtn)),
    field("1人が選べる数", maxSel),
    field("締め切り", el("div", { class: "grid-2" }, deadline, custom), "締め切りの時刻になると自動で締め切り、パネルが最終結果になります。"),
    el("label", { class: "switch" }, hide, "締め切りまで結果を隠す（票数を出さない）"),
  ], [el("button", { class: "btn ghost cut", onclick: () => close() }, "閉じる"), post]);

  post.onclick = () => busy(post, async () => {
    if (!channel.value) throw new Error("投稿するチャンネルを選んでください。");
    let closesAt = null;
    if (deadline.value === "custom") {
      if (!custom.value) throw new Error("締め切りの日時を選んでください。");
      closesAt = Math.floor(new Date(custom.value).getTime() / 1000);
    } else if (deadline.value) {
      closesAt = Math.floor(Date.now() / 1000) + Number(deadline.value);
    }
    const options = [...optBox.querySelectorAll("input")].map((i) => i.value.trim()).filter(Boolean);
    const res = await api(`/api/guilds/${state.guildId}/polls`, { method: "POST", json: {
      channel_id: channel.value, title: title.value, description: desc.value, options,
      max_choices: Number(maxSel.value), closes_at: closesAt, hide_results: hide.checked,
    } });
    close();
    await renderPage();
    return res;
  });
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
  const twitch = { ok: ["配信者の Twitch と連携しました。", "check"], cancel: ["Twitch の連携をやめました。", "alert"],
    error: ["Twitch と連携できませんでした。Twitch のアプリに「OAuth のリダイレクト URL」を足したか確認して、もう一度お試しください。", "cross"],
    nokey: ["先に TWITCH_CLIENT_ID と TWITCH_CLIENT_SECRET を .env に入れてください。", "cross"] }[params.get("twitch")];
  if (twitch) {
    history.replaceState(null, "", "/" + location.hash);
    setTimeout(() => toast(...twitch), 0);
  }
  try {
    state.me = await api("/api/me");
    iconVersion = state.me.icon_version || "";
  } catch {
    return;  // ログイン画面を表示済み
  }
  if (!state.me.guilds.length) {
    app.replaceChildren(el("div", { class: "notice" }, icon("lock"), el("h2", { text: "表示できるサーバーがありません" }),
      el("p", { text: "BOTが参加しているサーバーのメンバーだけが使えます。サーバーに参加してから、もう一度ログインしてください。" }),
      el("a", { class: "btn ghost cut", href: "/logout" }, "ログアウト")));
    return;
  }
  window.addEventListener("hashchange", () => route());
  await route();
}

start();
