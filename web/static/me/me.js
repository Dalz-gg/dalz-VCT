// マイページ（ダッシュボードの /me。サーバー管理の権限が無い人がログインしたときの画面）
// VCT FAN サイトのマイページ（Dalz-gg/VCT の web/app/me と web/components/member）と同じ見た目・同じ動きになるように、
// 同じ HTML の形・同じクラス名で組み立てる（CSS はサイトのものをそのまま ./site/ に写している）。
// サーバーごとに見られる: URL は #/サーバーID/ページ（home / shop / customize / achievements / data / blackjack）。
// データは /api/my/...（web/member_api.py。サイト用APIと同じ処理で、本人はログインで決まる）。
// 利用者が入力した文字（名前・商品名・自己紹介など）は必ず textContent で入れて、HTMLとして扱わない。

const app = document.getElementById("app");
const PAGES = {
  home: ["My Page", "マイページ"],
  shop: ["Shop", "ショップ"],
  customize: ["Customize", "着せ替え"],
  achievements: ["Achievements", "実績"],
  data: ["My Data", "マイデータ"],
  blackjack: ["Blackjack", "ブラックジャック"],
};
const PAGE_FEATURE = { shop: "shop", customize: "shop", achievements: "achievements", blackjack: "blackjack", data: null, home: null };
const ITEM_KINDS = ["background", "font", "title", "color"];
const KIND_LABELS = { background: "背景", font: "フォント", title: "称号", color: "テーマカラー" };
const KIND_EN = { background: "Background", font: "Font", title: "Title", color: "Color" };
const BIO_MAX = 60;
const COIN = "/static/me/fp-coin.png";

const S = { me: null, gid: null, page: "home", my: null, cleanups: [], renderId: 0 };

// ==========================================
// 小さな部品
// ==========================================
function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "style") {
      if (typeof value === "string") node.style.cssText = value;
      else for (const [k, v] of Object.entries(value)) node.style.setProperty(k, v);
    } else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key === "ref") value(node);
    else if (value === true) node.setAttribute(key, "");
    else node.setAttribute(key, value);
  }
  append(node, children);
  return node;
}
// 中身を入れ替える（null・false は飛ばす。そのまま渡すと「null」という文字になる）
function fill(node, ...kids) {
  node.replaceChildren(...kids.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
  return node;
}
function append(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}
const NS = "http://www.w3.org/2000/svg";
function svg(paths, { size = 18, fill = false, width = 1.9 } = {}) {
  const s = document.createElementNS(NS, "svg");
  s.setAttribute("width", size);
  s.setAttribute("height", size);
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("aria-hidden", "true");
  if (!fill) {
    s.setAttribute("fill", "none");
    s.setAttribute("stroke", "currentColor");
    s.setAttribute("stroke-width", width);
    s.setAttribute("stroke-linecap", "round");
    s.setAttribute("stroke-linejoin", "round");
  }
  for (const d of paths) {
    const p = document.createElementNS(NS, "path");
    if (fill) p.setAttribute("fill", "currentColor");
    p.setAttribute("d", d);
    s.append(p);
  }
  return s;
}
const IconCheck = (size = 18) => svg(["M5 12.5 9.5 17 19 7"], { size, width: 2.2 });
const IconDiscord = (size = 18) => svg(["M19.6 5.3A17 17 0 0 0 15.4 4l-.5 1a15.7 15.7 0 0 0-5.8 0L8.6 4a17 17 0 0 0-4.2 1.3C1.7 9.3 1 13.2 1.3 17a17.2 17.2 0 0 0 5.2 2.6l1.1-1.8a11 11 0 0 1-1.7-.8l.4-.3a12.2 12.2 0 0 0 11.4 0l.4.3c-.5.3-1.1.6-1.7.8l1.1 1.8a17.1 17.1 0 0 0 5.2-2.6c.4-4.4-.7-8.3-3.1-11.7zM8.5 14.7c-1 0-1.9-1-1.9-2.1s.8-2.1 1.9-2.1 1.9 1 1.9 2.1-.8 2.1-1.9 2.1zm7 0c-1 0-1.9-1-1.9-2.1s.8-2.1 1.9-2.1 1.9 1 1.9 2.1-.8 2.1-1.9 2.1z"], { size, fill: true });

const n = (x) => Number(x || 0).toLocaleString("ja-JP");
const signedNum = (x) => (x > 0 ? `+${n(x)}` : n(x));
const pct = (x) => `${(Math.round(x * 1000) / 10).toFixed(1)}%`;
const reduced = () => !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const safeHex = (x) => (x && /^#[0-9a-fA-F]{6}$/.test(x) ? x : null);
const len = (s) => [...s].length;
const href = (page) => `#/${S.gid}/${page}`;
const guild = () => S.me.guilds.find((g) => g.id === S.gid);
const on = (feature) => !feature || guild()?.features?.[feature] !== false;
const kindLabel = (k) => S.me.kinds?.[k] || KIND_LABELS[k];

// 時刻は日本時間で表示する
const DOW = ["日", "月", "火", "水", "木", "金", "土"];
function jst(iso) {
  const t = Date.parse(iso || "");
  return Number.isFinite(t) ? new Date(t + 9 * 3600e3) : null;
}
function dayLabel(iso, withYear = false) {
  const d = jst(iso);
  if (!d) return "日程未定";
  return `${withYear ? `${d.getUTCFullYear()}年` : ""}${d.getUTCMonth() + 1}月${d.getUTCDate()}日(${DOW[d.getUTCDay()]})`;
}
function hm(iso) {
  const d = jst(iso);
  return d ? `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}` : "";
}
function formatDuration(sec) {
  const min = Math.floor(Math.max(0, sec) / 60);
  const hr = Math.floor(min / 60);
  const m = min % 60;
  if (!hr) return `${m}分`;
  return m ? `${n(hr)}時間${m}分` : `${n(hr)}時間`;
}

function onCleanup(fn) {
  S.cleanups.push(fn);
}

// ---------- 通信 ----------
class ApiError extends Error {
  constructor(status, data) {
    super(data.message || data.error || `エラーが発生しました（${status}）`);
    this.status = status;
    this.code = data.error || "error";
    this.data = data;
  }
}
async function api(path, options = {}) {
  const init = { credentials: "same-origin", ...options };
  if (options.json !== undefined) {
    init.body = JSON.stringify(options.json);
    init.headers = { "Content-Type": "application/json" };
    init.method = init.method || "POST";
  }
  let res;
  try {
    res = await fetch(path, init);
  } catch {
    throw new ApiError(0, { error: "network", message: "通信できませんでした。しばらくしてから試してください。" });
  }
  if (res.status === 401) {
    location.href = "/";
    throw new ApiError(401, { error: "unauthorized", message: "ログインしてください。" });
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, data);
  return data;
}
const myUrl = (path, gid = S.gid) => `/api/my${path}${path.includes("?") ? "&" : "?"}guild_id=${gid}`;
const get = (path) => api(myUrl(path));
const post = (path, json = {}) => api(`/api/my${path}`, { json: { guild_id: S.gid, ...json } });
const cardUrl = (extra = "") => myUrl(`/me/card.png${extra}`);

// ==========================================
// FP の残高（ページの中の部品で共有。変わると数字が数え上がる）
// ==========================================
const wallet = {
  dp: 0,
  rev: 0,
  subs: new Set(),
  init(value) { this.dp = value; },
  set(value) { this.dp = value; this.rev++; this.subs.forEach((f) => f()); },
  add(value) { this.set(this.dp + value); },
  on(fn) { this.subs.add(fn); onCleanup(() => this.subs.delete(fn)); },
};

function Coin() {
  return h("img", { class: "cm-fp", src: COIN, alt: "", width: 128, height: 128 });
}

function FpCounter() {
  const span = h("span", { class: "mb-fp-num", text: n(wallet.dp) });
  let cur = wallet.dp;
  let raf = 0;
  let t = 0;
  wallet.on(() => {
    const start = cur;
    const value = wallet.dp;
    if (start === value) return;
    cancelAnimationFrame(raf);
    clearTimeout(t);
    span.className = `mb-fp-num is-${value > start ? "up" : "down"}`;
    if (reduced()) {
      cur = value;
      span.textContent = n(value);
      t = setTimeout(() => { span.className = "mb-fp-num"; }, 900);
      return;
    }
    const t0 = performance.now();
    const D = 850;
    const step = (now) => {
      const p = Math.min(1, (now - t0) / D);
      cur = Math.round(start + (value - start) * (1 - Math.pow(1 - p, 3)));
      span.textContent = n(cur);
      if (p < 1) raf = requestAnimationFrame(step);
      else t = setTimeout(() => { span.className = "mb-fp-num"; }, 600);
    };
    raf = requestAnimationFrame(step);
  });
  return span;
}

const WalletChip = () => h("span", { class: "mb-chip" }, h("span", { class: "mb-chip-l", text: "FP 残高" }),
  h("span", { class: "mb-chip-v" }, Coin(), FpCounter(), h("small", { text: "FP" })));
const WalletStat = () => h("div", { class: "cm-stat" }, h("dt", { text: "FP 残高" }),
  h("dd", {}, h("b", { class: "mb-stat-fp" }, Coin(), FpCounter()), h("small", { text: "FP" })));
const WalletInline = () => h("span", { class: "mb-inline-fp" }, Coin(), FpCounter(), h("small", { text: "FP" }));

function Avatar(src, name, size = 32) {
  if (src && /^https:\/\//.test(src)) return h("img", { class: "avatar", src, alt: "", width: size, height: size, loading: "lazy", referrerpolicy: "no-referrer" });
  return h("span", { class: "avatar avatar--text", style: { width: `${size}px`, height: `${size}px`, "font-size": `${Math.round(size * 0.45)}px` }, "aria-hidden": "true",
    text: [...(name || "?").trim()][0] || "?" });
}

// ==========================================
// プロフィールカード（BOT が描いた画像。新しいカードは読み込めてから差し替える）
// 1回目: 赤い線が走って現れる / 2回目から: 短いクロスフェード / 読み込み中は細いバー
// ==========================================
function ProfileCard(src0, label0 = "プロフィールカード") {
  let src = src0;
  let label = label0;
  let url = null;
  let loads = 0;
  let busy = true;
  let failed = null;
  let ac = null;
  const frame = h("div", { class: "mb-card-frame" });
  const fig = h("figure", { class: "mb-card is-busy" }, frame);
  const urls = [];

  function draw(newImg) {
    fig.className = `mb-card${busy ? " is-busy" : ""}`;
    const first = loads <= 1;
    const keep = newImg ? [] : [...frame.querySelectorAll("img.mb-card-img, .mb-card-sweep")];
    const kids = [];
    if (url) {
      kids.push(newImg || keep.find((x) => x.tagName === "IMG"));
      if (first) kids.push(newImg ? h("span", { class: "mb-card-sweep", "aria-hidden": "true" }) : keep.find((x) => x.tagName === "SPAN"));
    }
    if (!url && !failed) kids.push(h("span", { class: "mb-card-skel", role: "status" }, h("span", { class: "en", "aria-hidden": "true", text: "Profile Card" }), h("span", { text: "カードを読み込み中" })));
    if (!url && failed) {
      kids.push(h("div", { class: "mb-card-err", role: "alert" },
        h("p", { text: failed === "offline" ? "BOT がオフラインのため、カードを表示できません。" : "カードを表示できませんでした。" }),
        h("button", { type: "button", class: "btn btn--sm", onclick: () => load() }, "もう一度読み込む")));
    }
    if (busy && url) kids.push(h("span", { class: "mb-card-bar", "aria-hidden": "true" }));
    fill(frame, ...kids.filter(Boolean));
    fig.querySelector(".mb-card-warn")?.remove();
    if (url && failed) fig.append(h("p", { class: "mb-card-warn", role: "status", text: "新しいカードを読み込めませんでした。前のカードを表示しています。" }));
  }

  function load() {
    ac?.abort();
    const ctl = new AbortController();
    ac = ctl;
    busy = true;
    failed = null;
    draw();
    const full = wallet.rev ? `${src}${src.includes("?") ? "&" : "?"}r=${wallet.rev}` : src;
    fetch(full, { signal: ctl.signal, cache: "no-store", credentials: "same-origin" })
      .then(async (r) => {
        if (!r.ok) throw Object.assign(new Error("card"), { status: r.status });
        const blob = await r.blob();
        if (ctl.signal.aborted) return;
        const u = URL.createObjectURL(blob);
        loads += 1;
        const old = url;
        url = u;
        urls.push(u);
        busy = false;
        draw(h("img", { class: `mb-card-img ${loads <= 1 ? "is-reveal" : "is-swap"}`, src: u, alt: label, width: 1200, height: 640 }));
        if (old) setTimeout(() => URL.revokeObjectURL(old), 2000);
      })
      .catch((e) => {
        if (ctl.signal.aborted || e?.name === "AbortError") return;
        failed = e?.status === 503 ? "offline" : "error";
        busy = false;
        draw();
      });
  }

  wallet.on(() => load());  // FP・レベルが変わったらカードも描き直す
  onCleanup(() => { ac?.abort(); urls.forEach((u) => URL.revokeObjectURL(u)); });
  load();
  return {
    node: fig,
    set(newSrc, newLabel) {
      if (newLabel) label = newLabel;
      if (newSrc === src) return;
      src = newSrc;
      load();
    },
  };
}

// ==========================================
// ページの枠（見出し・BOTが使えないときのお知らせ）
// ==========================================
function MeBack() {
  return h("a", { class: "mb-back", href: href("home") }, h("span", { class: "mb-back-ar", "aria-hidden": "true", text: "←" }), "マイページ");
}

function MeHero(en, jp, lead) {
  return h("section", { class: "mb-head" }, h("div", { class: "wrap" },
    MeBack(),
    h("div", { class: "mb-head-row" }, h("div", { class: "mb-head-t" },
      h("span", { class: "kicker ld", text: en }),
      h("h1", { class: "mb-head-h ld", style: { "--i": "1" }, text: jp }),
      lead ? h("p", { class: "mb-head-lead ld", style: { "--i": "2" }, text: lead }) : null))));
}

function Notice(kind, en, title, body, sub) {
  return h("div", { class: `mb-off mb-off--${kind}`, role: "status" },
    h("p", { class: "mb-off-en en", "aria-hidden": "true", text: en }),
    h("div", { class: "mb-off-t" }, h("h2", { text: title }), h("p", { text: body }), sub ? h("p", { class: "mb-off-sub", text: sub }) : null));
}

function errorNotice(err) {
  if (err?.code === "feature_off") return Notice("off", "Off", err.message, "ほかのサーバーのマイページは、ページ下の「サーバー」の一覧から開けます。");
  if (err?.code === "not_member") return Notice("not_member", "Join", "このサーバーのメンバーではありません", "サーバーに参加してから、開き直してください。");
  if (err?.status === 404 && err?.code === "not_found") return Notice("error", "Offline", "BOT がこのサーバーにいません", "ページ下の「サーバー」の一覧から、ほかのサーバーを選んでください。");
  if (err?.status === 503) return Notice("error", "Offline", "BOT が準備中です", "しばらくしてから開き直してください。");
  return Notice("error", "Offline", "BOT から読み込めませんでした", err?.message && err.status ? err.message : "しばらくしてから開き直してください。");
}

const darkSection = (...body) => h("section", { class: "sec sec--dark mb-sec" }, h("div", { class: "wrap" }, body));
const loading = () => h("div", { class: "dz-boot", style: { "min-height": "40vh" }, role: "status" }, h("span", { class: "en", text: "Loading" }));

// ==========================================
// ヘッダー（サイトと同じ形。アカウントとログアウト。サーバーの切り替えはページ下の「サーバー」の一覧から）
// ==========================================
function Header() {
  const g = guild();
  return h("header", { class: "site-head site-head--solid" }, h("div", { class: "wrap head-bar" },
    h("a", { class: "slot-logo dz-logo", href: href("home"), "aria-label": "マイページのトップへ" },
      h("span", { class: "logo-mark", "aria-hidden": "true" }),
      h("span", { class: "logo-text" }, "DASH", h("b", { text: "BOARD" }), h("small", { text: "MY PAGE" }))),
    h("p", { class: "head-loc", "aria-label": "現在地" },
      h("span", { class: "head-loc-sec", text: g?.name || "" }),
      h("span", { class: "head-loc-sep", "aria-hidden": "true", text: "›" }),
      h("span", { class: "head-loc-page", text: PAGES[S.page][1] })),
    h("div", { class: "dz-right" },
      h("div", { class: "dz-acct" },
        Avatar(S.me.user.avatar, S.me.user.name, 32),
        g?.manage ? h("a", { class: "dz-out", href: `/#/${S.gid}/home`, text: "管理画面" }) : null,
        h("a", { class: "dz-out", href: "/logout", text: "ログアウト" })))));
}

// ==========================================
// マイページ（トップ）
// ==========================================
function MeQuick(achCount) {
  const ach = achCount;
  const achP = ach && ach.total ? Math.max(0, Math.min(1, ach.done / ach.total)) : 0;
  const items = [
    on("shop") ? { p: "shop", en: "Shop", jp: "ショップ", d: "背景・称号などを試着して買う",
      extra: h("span", { class: "mb-nav-meta" }, h("span", { class: "mb-nav-ml", text: "残高" }), WalletInline()) } : null,
    on("shop") ? { p: "customize", en: "Customize", jp: "着せ替え", d: "カードの着せ替えと自己紹介" } : null,
    on("achievements") ? { p: "achievements", en: "Achievements", jp: "実績", d: "カテゴリーごとの実績と進み具合",
      extra: ach ? h("span", { class: "mb-nav-meta" }, h("span", { class: "mb-nav-ml", text: "解除" }), h("b", { text: n(ach.done) }),
        h("small", { text: `/ ${n(ach.total)}` }),
        ach.total ? h("span", { class: "mb-pbar mb-nav-bar", "aria-hidden": "true" }, h("i", { style: { width: `${(achP * 100).toFixed(1)}%` } })) : null) : null } : null,
    { p: "data", en: "My Data", jp: "マイデータ", d: "FP の履歴・活動グラフ・絵文字・試合予想" },
  ].filter(Boolean);
  return h("nav", { class: "mb-nav mb-nav--grid", "aria-label": "マイページのメニュー" }, items.map((x, i) =>
    h("a", { class: "mb-nav-a", href: href(x.p) },
      h("span", { class: "mb-nav-no", "aria-hidden": "true", text: String(i + 1).padStart(2, "0") }),
      h("span", { class: "mb-nav-en en", "aria-hidden": "true", text: x.en }),
      h("span", { class: "mb-nav-t" }, h("b", { text: x.jp }), h("span", { class: "mb-nav-d", text: x.d })),
      x.extra || null,
      h("span", { class: "go", "aria-hidden": "true", text: "→" }))));
}

function DecoCard(label, pip, red) {
  return h("span", { class: "bj-card", "aria-hidden": "true" }, h("span", { class: "bj-card-in" },
    h("span", { class: `bj-face bj-front${red ? " is-red" : ""}` },
      h("span", { class: "bj-ix" }, h("b", { text: label }), h("i", { text: pip })), h("span", { class: "bj-pip", text: pip }))));
}

function MeGames() {
  return h("a", { class: "mb-game", href: href("blackjack") },
    h("span", { class: "mb-game-cards" }, DecoCard("A", "♠"), DecoCard("K", "♥", true)),
    h("span", { class: "mb-game-t" }, h("span", { class: "kicker", text: "Game" }), h("b", { text: "ブラックジャック" }),
      h("span", { text: "FP を賭けてディーラーと勝負。Discord の /blackjack と同じゲームです。" })),
    h("span", { class: "mb-game-en en", "aria-hidden": "true", text: "Blackjack" }),
    h("span", { class: "go", "aria-hidden": "true", text: "→" }));
}

function Stat(label, value, unit, note) {
  return h("div", { class: "cm-stat" }, h("dt", { text: label }),
    h("dd", {}, h("b", {}, value), unit ? h("small", { text: unit }) : null, note ? h("span", { class: "cm-stat-note", text: note }) : null));
}

function XpBar(m) {
  const p = m.xp_needed > 0 ? Math.min(1, Math.max(0, m.xp_in_level / m.xp_needed)) : 0;
  return h("div", { class: "cm-xp" },
    h("div", { class: "cm-xp-head" },
      h("span", { class: "cm-lv" }, h("small", { text: "LV" }), h("b", { text: String(m.level) })),
      h("span", { class: "cm-xp-num", text: m.xp_needed > 0 ? `${n(m.xp_in_level)} / ${n(m.xp_needed)} XP` : `${n(m.xp)} XP` })),
    h("div", { class: "cm-xp-track", role: "progressbar", "aria-label": `レベル ${m.level + 1} まで`, "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(p * 100) },
      h("span", { class: "cm-xp-fill", style: { width: `${(p * 100).toFixed(1)}%` } })),
    h("p", { class: "cm-xp-foot" }, h("span", { text: `累計 ${n(m.xp)} XP` }),
      m.xp_needed > 0 ? h("span", { text: `次のレベルまで ${n(Math.max(0, m.xp_needed - m.xp_in_level))} XP` }) : null));
}

// デイリー報酬（Discord の /daily と同じ）。受け取ると報酬が出てきて、ページの FP が数え上がる
// デイリーは毎朝5時（日本時間）に新しい日（economy/config.py の DAILY_RESET_HOUR）
const DAILY_RESET_HOUR = 5;
const nextDailyReset = (now = Date.now()) => {
  const shift = (9 - DAILY_RESET_HOUR) * 3600_000;
  return new Date((Math.floor((now + shift) / 86400_000) + 1) * 86400_000 - shift).toISOString();
};
function DailyPanel(m) {
  const st = { claimed: m.daily_claimed_today, streak: m.daily_streak, nextAt: m.daily_next_at };
  let reward = null;
  let err = "";
  let pending = false;
  const box = h("div");
  const draw = () => {
    box.className = `mb-daily${st.claimed ? " is-claimed" : ""}${reward ? " is-rewarded" : ""}`;
    fill(box, 
      h("div", { class: "mb-daily-head" },
        h("p", { class: "mb-daily-t" }, h("span", { class: "en", text: "Daily" }), "デイリー報酬"),
        h("p", { class: "mb-daily-streak", "aria-label": `${st.streak}日連続` }, h("b", { text: String(st.streak) }), h("small", { text: "日連続" }))),
      reward ? h("div", { class: "mb-daily-reward", role: "status" },
        h("span", { class: "mb-daily-get" }, h("b", { text: `+${n(reward.xp)}` }), h("small", { text: "XP" })),
        reward.dp > 0 ? h("span", { class: "mb-daily-get mb-daily-get--fp" }, Coin(), h("b", { text: `+${n(reward.dp)}` }), h("small", { text: "FP" })) : null,
        reward.level_up ? h("span", { class: "mb-daily-lv", text: `レベル ${reward.level_up.level} に上がりました` }) : null) : null,
      st.claimed
        ? h("p", { class: "mb-daily-done" }, reward ? "受け取りました。" : "受け取り済みです。",
          st.nextAt ? `次は ${dayLabel(st.nextAt)} ${hm(st.nextAt)}から` : "毎朝5時に、また受け取れます。")
        : h("button", { type: "button", class: "btn btn--solid mb-daily-btn", disabled: pending, "aria-busy": pending ? "true" : "false", onclick: claim },
          pending ? "受け取り中…" : "今日の報酬を受け取る"),
      err ? h("p", { class: "cmt-err", role: "alert", text: err }) : null);
  };
  async function claim() {
    if (pending || st.claimed) return;
    err = "";
    pending = true;
    draw();
    try {
      const r = await post("/me/daily");
      reward = r;
      Object.assign(st, { claimed: true, streak: r.streak, nextAt: nextDailyReset() });
      wallet.add(r.dp);
    } catch (e) {
      err = e.message;
      if (e.code === "already_claimed") Object.assign(st, { claimed: true, nextAt: e.data?.next_at || st.nextAt });
    }
    pending = false;
    draw();
  }
  draw();
  return box;
}

function StatusBlock(m) {
  const vcMin = Math.floor(m.vc_seconds / 60) % 60;
  const voice = Stat("ボイス", n(Math.floor(m.vc_seconds / 3600)), `時間${vcMin ? ` ${vcMin}分` : ""}`, m.vc_seconds < 3600 ? formatDuration(m.vc_seconds) : null);
  return h("div", { class: "cm-block cm-block--status" },
    h("div", { class: "cm-block-head" }, h("h3", {}, h("span", { class: "en", text: "Status" }), "ステータス")),
    h("div", { class: "cm-dash cm-dash--live" },
      h("div", { class: "cm-card cm-card--level" }, XpBar(m)),
      h("div", { class: "cm-card cm-card--stats" },
        h("dl", { class: "cm-stats cm-stats--3" }, WalletStat(), Stat("メッセージ", n(m.messages), "件"), voice),
        DailyPanel(m))));
}

function Ranks(data) {
  const rows = [["level", "レベル"], ["dp", "FP"], ...(on("predict") ? [["accuracy", "予想的中率"], ["streak", "連続的中"]] : [])];
  return h("div", { class: "cm-block" },
    h("div", { class: "cm-block-head" }, h("h3", {}, h("span", { class: "en", text: "Rank" }), "順位")),
    h("ul", { class: "cm-ranks" }, rows.map(([key, label]) => {
      const r = data.ranks[key] || {};
      return h("li", { class: "cm-rk" }, h("span", { class: "cm-rk-l", text: label }),
        r.rank
          ? [h("b", { class: "cm-rk-n" }, h("small", { text: "#" }), String(r.rank)), h("span", { class: "cm-rk-of", text: `${n(r.of)}人中` })]
          : [h("b", { class: "cm-rk-n cm-rk-n--none", text: "–" }),
            h("span", { class: "cm-rk-of", text: key === "accuracy" ? `予想${data.min_picks}回から` : key === "streak" ? "的中すると対象" : "活動すると対象" })]);
    })),
    h("p", { class: "cm-note", text: `${guild()?.name || "このサーバー"} のメンバーの中での順位です。` }));
}

function PredictionsLive(p, picks) {
  const acc = p.total > 0 ? p.correct / p.total : 0;
  return h("div", { class: "mb-pred" },
    p.total > 0
      ? h("div", { class: "cm-pred" },
        h("div", { class: "cm-pred-main" }, h("span", { class: "cm-pred-l", text: "的中率" }), h("b", { text: pct(acc) }),
          h("span", { class: "cm-pred-sub", text: `${n(p.correct)} / ${n(p.total)} 的中${p.rank_accuracy ? ` · 的中率 ${p.rank_accuracy}位` : ""}` })),
        h("dl", { class: "cm-stats cm-stats--pred" },
          Stat("いまの連続的中", String(p.current_streak), "連続"), Stat("最高連続的中", String(p.best_streak), "連続"), Stat("予想の収支", signedNum(p.profit), "FP")))
      : h("p", { class: "cm-empty", text: "まだ予想の記録がありません。Discord サーバーの試合予想に参加すると、ここに成績が出ます。" }),
    picks ? [
      h("h4", { class: "mb-picks-h" }, "結果待ちの予想", h("span", { text: String(picks.length) })),
      picks.length
        ? h("ul", { class: "mb-picks" }, picks.map((x) => h("li", { class: "mb-pick" },
          h("span", { class: "mb-pick-t", text: x.title }),
          h("span", { class: "mb-pick-c" }, h("span", { class: "mb-pick-l", text: "予想" }), x.choice_name),
          h("span", { class: "mb-pick-b" }, Coin(), n(x.bet), h("small", { text: "FP" })),
          h("span", { class: "mb-pick-d", text: `締切 ${dayLabel(x.closes_at)} ${hm(x.closes_at)}` }))))
        : h("p", { class: "mb-slot-empty", text: "いまは結果待ちの予想はありません。" }),
    ] : null);
}

function PredictionsBlock(p) {
  return h("div", { class: "cm-block" },
    h("div", { class: "cm-block-head" }, h("h3", {}, h("span", { class: "en", text: "Predictions" }), "試合予想")),
    p.total > 0
      ? h("div", { class: "cm-pred" },
        h("div", { class: "cm-pred-main" }, h("span", { class: "cm-pred-l", text: "的中率" }), h("b", { text: pct(p.correct / p.total) }),
          h("span", { class: "cm-pred-sub", text: `${n(p.correct)} / ${n(p.total)} 的中` })),
        h("dl", { class: "cm-stats cm-stats--pred" },
          Stat("いまの連続的中", String(p.current_streak), "連続"), Stat("最高連続的中", String(p.best_streak), "連続"), Stat("予想の収支", signedNum(p.profit), "FP")))
      : h("p", { class: "cm-empty", text: "まだ予想の記録がありません。Discord サーバーの試合予想に参加すると、ここに成績が出ます。" }));
}

function MeHead(d) {
  const m = d?.member;
  const g = guild();
  return h("section", { class: "mb-head mb-head--me" }, h("div", { class: "wrap" }, h("div", { class: "me-id" },
    Avatar(m?.avatar || S.me.user.avatar, m?.name || S.me.user.name, 72),
    h("div", { class: "me-id-t" },
      h("span", { class: "kicker ld", text: "My Page" }),
      h("h1", { class: "me-name ld", style: { "--i": "1" }, text: m?.name || S.me.user.name }),
      h("p", { class: "me-sub" }, h("span", { class: "cmt-badge", text: "Discord" }),
        m?.title ? h("span", { class: "cm-title-tag", text: m.title }) : null,
        g?.manage ? h("span", { class: "acct-role", text: g.admin ? "ADMIN" : "STAFF" }) : null)),
    h("p", { class: "me-id-sync" },
      h("span", { class: "cm-guild", text: d?.guild?.name || g?.name || "" }),
      d ? h("span", { class: "cm-sync" }, h("span", { class: "cm-sync-l", text: "Live" }), "BOT から最新のデータ") : null))));
}

function Settings() {
  const g = guild();
  return h("section", { class: "sec sec--cream sec--tight", "aria-label": "設定" }, h("div", { class: "wrap" }, h("div", { class: "me-settings" },
    h("p", { class: "me-set-en en", "aria-hidden": "true", text: "Settings" }),
    h("h2", { class: "me-h", text: "サーバー" }),
    h("ul", { class: "me-likes dz-guilds" }, S.me.guilds.map((x) => h("li", { class: x.id === S.gid ? "is-cur" : null },
      h("a", { class: "me-like", href: `#/${x.id}/${x.id === S.gid ? "home" : S.page}` },
        x.icon ? h("img", { src: x.icon, alt: "" }) : h("span", { class: "dz-ph" }),
        h("span", { class: "me-like-t", text: x.name }),
        x.manage ? h("span", { class: "dz-tag", text: "管理できます" }) : h("span"),
        h("span", { class: "arrow", "aria-hidden": "true", text: "→" }))))),
    h("p", { class: "dz-note", text: "レベル・FP・実績・アイテムは、サーバーごとに別々です。FP はサーバーの中だけのポイントで、お金では買えず、お金や景品とも交換できません。" }),
    h("div", { class: "me-foot" },
      g?.manage ? h("a", { class: "link-arrow", href: `/#/${S.gid}/home` }, "管理画面 ", h("span", { class: "arrow", text: "→" })) : h("span"),
      h("a", { class: "btn btn--sm", href: "/logout", text: "ログアウト" })))));
}

async function homePage() {
  if (!on("economy")) {
    return [MeHead(null), darkSection(Notice("off", "Off", "このサーバーではレベル・FP を使っていません",
      "マイページのレベル・FP・ショップなどは、このサーバーではお休み中です。ほかのサーバーのマイページは、ページ下の「サーバー」の一覧から開けます。")), Settings()];
  }
  let d;
  try {
    d = await loadMy();
  } catch (err) {
    return [MeHead(null), darkSection(errorNotice(err)), Settings()];
  }
  const ranks = await get("/me/ranks").catch(() => null);
  const m = d.member;
  wallet.init(m.dp);
  const done = d.achievements.filter((a) => a.unlocked).length;
  const card = ProfileCard(cardUrl());
  const top = h("section", { class: "sec sec--dark mb-sec me-top", "aria-label": "コミュニティの成績" }, h("div", { class: "wrap" },
    h("div", { class: "mb-top" }, h("div", { class: "mb-stage-card" }, card.node), MeQuick({ done, total: d.achievements.length })),
    on("blackjack") ? MeGames() : null,
    StatusBlock(m),
    ranks ? Ranks(ranks) : null,
    on("predict") ? PredictionsBlock(d.predictions) : null));
  return [MeHead(d), top, Settings()];
}

async function loadMy() {
  S.my = await get("/me");
  return S.my;
}

// ==========================================
// ショップ
// ==========================================
function ItemArt(item) {
  if (item.has_thumb) return h("img", { class: "mb-art-img", src: myUrl(`/shop/items/${encodeURIComponent(item.id)}/thumb.png`), alt: "", width: 480, height: 256, loading: "lazy" });
  if (item.kind === "color") {
    const c = safeHex(item.value) || "#8B978F";
    return h("span", { class: "mb-art mb-art--color", style: { "--sw": c } }, h("span", { class: "mb-art-hex", text: c.toUpperCase() }));
  }
  if (item.kind === "title") return h("span", { class: "mb-art mb-art--title" }, h("span", { class: "mb-art-tag", text: item.value || item.name }));
  return h("span", { class: "mb-art mb-art--none" }, h("span", { class: "en", text: KIND_EN[item.kind] }));
}

async function shopPage() {
  const shop = await get("/shop");
  wallet.init(shop.dp);
  let items = shop.items;
  const present = ITEM_KINDS.filter((k) => items.some((i) => i.kind === k));
  let kind = present[0] || "background";
  let sel = null;
  let confirm = false;
  let msg = null;
  let pending = false;
  const same = (a, b) => String(a) === String(b);
  const current = () => (sel === null ? null : items.find((i) => same(i.id, sel)) || null);

  const chip = WalletChip();
  const tabs = h("div", { class: "mb-kinds", role: "tablist", "aria-label": "アイテムの種類" });
  const own = h("p", { class: "mb-shop-own" });
  const list = h("ul", { class: "mb-items", role: "tabpanel" });
  const empty = h("p", { class: "cm-empty", text: "いまはこの種類の商品はありません。" });
  const card = ProfileCard(cardUrl(), "いまのプロフィールカード");
  const head = h("div", { class: "mb-prev-head" });
  const bodySlot = h("div", { style: { display: "contents" } });
  const inner = h("div", { class: "mb-prev-in" }, head, card.node, bodySlot);
  const scrim = h("button", { type: "button", class: "mb-prev-scrim", "aria-label": "閉じる", tabindex: "-1", onclick: () => close() });
  const aside = h("aside", { class: "mb-prev", "aria-label": "試着とくわしい情報" }, inner);
  const lis = new Map();
  let bodyEl = null;

  function drawTabs() {
    fill(tabs, ...present.map((k) => h("button", { type: "button", role: "tab", "aria-selected": k === kind ? "true" : "false", class: "mb-kind",
      onclick: () => { kind = k; drawTabs(); drawList(); } },
    h("span", { class: "en", text: KIND_EN[k] }),
    h("span", { class: "mb-kind-l" }, kindLabel(k), h("span", { class: "mb-kind-n", text: String(items.filter((i) => i.kind === k).length) })))));
    fill(own, h("span", { text: "所持" }), h("span", { class: "mb-shop-own-v" }, h("b", { text: String(items.filter((i) => i.owned).length) }), ` / ${items.length}`));
  }

  function itemBody(i) {
    return h("span", { class: "mb-item-b" },
      h("span", { class: "mb-item-name", title: i.name, text: i.name }),
      i.equipped ? h("span", { class: "mb-tag mb-tag--on", text: "装備中" })
        : i.owned ? h("span", { class: "mb-tag", text: "所持" })
          : h("span", { class: `mb-price${i.price > wallet.dp ? " is-short" : ""}` }, Coin(), n(i.price), h("small", { text: "FP" })));
  }

  // 種類を変えたときだけ一覧を作り直す（並んで出てくる動き）。選ぶ・買うときは中身だけ書き換える
  function drawList() {
    lis.clear();
    const rows = items.filter((i) => i.kind === kind);
    list.setAttribute("aria-label", kindLabel(kind));
    fill(list, ...rows.map((i, idx) => {
      const btn = h("button", { type: "button", class: "mb-item", onclick: () => pick(i.id) }, h("span", { class: "mb-item-art" }, ItemArt(i)), itemBody(i));
      const li = h("li", { style: { "--i": String(idx) } }, btn);
      lis.set(String(i.id), btn);
      return li;
    }));
    empty.hidden = rows.length > 0;
    updateList();
  }
  function updateList() {
    for (const i of items) {
      const btn = lis.get(String(i.id));
      if (!btn) continue;
      btn.className = `mb-item${same(i.id, sel) ? " is-sel" : ""}${i.owned ? " is-owned" : ""}`;
      btn.setAttribute("aria-pressed", same(i.id, sel) ? "true" : "false");
      btn.lastChild.replaceWith(itemBody(i));
    }
  }

  function drawAside() {
    const item = current();
    aside.className = `mb-prev${item ? " is-open" : ""}`;
    card.set(item ? cardUrl(`?try_kind=${item.kind}&try_item=${encodeURIComponent(item.id)}`) : cardUrl(),
      item ? `${item.name} を試着したカード` : "いまのプロフィールカード");
    let buyBtn = null;
    const short = item ? Math.max(0, item.price - wallet.dp) : 0;
    let act = null;
    if (item) {
      if (item.owned) {
        act = item.equipped
          ? [h("span", { class: "mb-tag mb-tag--on mb-tag--lg", text: "装備中" }),
            h("a", { class: "link-arrow", href: href("customize") }, "着せ替えへ ", h("span", { class: "arrow", "aria-hidden": "true", text: "→" }))]
          : h("button", { type: "button", class: "btn btn--solid", disabled: pending, onclick: equip }, pending ? "着けています…" : "着ける");
      } else if (confirm) {
        act = h("div", { class: "mb-confirm", role: "group", "aria-label": "購入の確認" },
          h("p", {}, h("b", { text: item.name }), " を ", h("b", { text: `${n(item.price)} FP` }), " で買いますか?"),
          h("p", { class: "mb-confirm-sub", text: `買ったあとの残り ${n(wallet.dp - item.price)} FP` }),
          h("div", { class: "btns" },
            h("button", { type: "button", class: "btn btn--solid", disabled: pending, onclick: buy, ref: (x) => { buyBtn = x; } }, pending ? "購入中…" : "買う"),
            h("button", { type: "button", class: "btn", disabled: pending, onclick: () => { confirm = false; drawAside(); } }, "やめる")));
      } else if (short > 0) {
        act = h("button", { type: "button", class: "btn", disabled: true }, `FP が足りません(あと ${n(short)})`);
      } else {
        act = h("button", { type: "button", class: "btn btn--solid", onclick: () => { confirm = true; msg = null; drawAside(); } }, "購入する");
      }
    }
    // カード（card.node）は動かさない。動かすと出てくる動きがやり直しになる
    fill(head, 
      h("p", { class: "mb-prev-t" }, h("span", { class: "en", text: item ? "Try On" : "Preview" }), item ? "試着" : "いまのカード"),
      ...(item ? [h("button", { type: "button", class: "mb-x", "aria-label": "試着を閉じる", onclick: close }, "閉じる")] : []));
    if (!item) bodyEl = null;
    else if (!bodyEl) bodyEl = h("div", { class: "mb-prev-body" });  // 選んでいる間は同じ箱（出てくる動きは最初だけ）
    if (bodyEl) fill(bodyEl);
    fill(bodySlot, 
      item ? append(bodyEl,
        [h("p", { class: "mb-prev-kind", text: kindLabel(item.kind) }),
        h("h2", { class: "mb-prev-name", text: item.name }),
        item.description ? h("p", { class: "mb-prev-desc", text: item.description }) : null,
        !item.owned ? h("p", { class: "mb-prev-price" }, Coin(), h("b", { text: n(item.price) }), h("small", { text: "FP" })) : null,
        msg ? h("p", { class: msg.ok ? "form-ok mb-msg" : "cmt-err mb-msg", role: msg.ok ? "status" : "alert", text: msg.text }) : null,
        h("div", { class: "mb-prev-act" }, act)])
        : h("p", { class: "mb-prev-hint", text: "アイテムを選ぶと、そのアイテムを着けたカードを試着できます。試着は保存されません。" }));
    if (item && !scrim.isConnected) aside.insertBefore(scrim, inner);
    if (!item) scrim.remove();
    if (buyBtn) buyBtn.focus({ preventScroll: true });
  }

  function pick(id) {
    if (pending) return;
    sel = id;
    confirm = false;
    msg = null;
    updateList();
    drawAside();
  }
  function close() {
    sel = null;
    updateList();
    drawAside();
  }
  async function buy() {
    const item = current();
    if (!item || pending) return;
    pending = true;
    drawAside();
    try {
      const r = await post("/shop/buy", { item_id: item.id });
      items = items.map((x) => (same(x.id, item.id) ? { ...x, ...r.item, owned: true } : x));
      wallet.set(r.dp);
      msg = { ok: true, text: r.message || `${item.name} を買いました。` };
    } catch (e) {
      msg = { ok: false, text: e.message };
      if (e.code === "already_owned") items = items.map((x) => (same(x.id, item.id) ? { ...x, owned: true } : x));
    }
    confirm = false;
    pending = false;
    drawTabs();
    updateList();
    drawAside();
  }
  async function equip() {
    const item = current();
    if (!item || pending) return;
    pending = true;
    drawAside();
    try {
      const r = await post("/me/equip", { kind: item.kind, item_id: item.id });
      items = items.map((x) => (x.kind === item.kind ? { ...x, equipped: same(r.equipped[x.kind], x.id) } : x));
      msg = { ok: true, text: `${item.name} を着けました。` };
      wallet.set(wallet.dp);  // カードを描き直す
    } catch (e) {
      msg = { ok: false, text: e.message };
    }
    pending = false;
    updateList();
    drawAside();
  }
  wallet.on(() => updateList());
  const onKey = (e) => { if (e.key === "Escape" && current()) close(); };
  window.addEventListener("keydown", onKey);
  onCleanup(() => window.removeEventListener("keydown", onKey));

  drawTabs();
  drawList();
  drawAside();
  return h("div", { class: "mb-shop" },
    h("div", { class: "mb-shop-main" },
      h("div", { class: "mb-shop-bar" }, tabs, h("div", { class: "mb-shop-meta" }, chip, own)),
      list, empty),
    aside);
}

// ==========================================
// 着せ替え
// ==========================================
async function customizePage() {
  const [inv, d] = await Promise.all([get("/me/inventory"), loadMy()]);
  const items = inv.items;
  let equipped = { ...inv.equipped };
  let ver = 0;
  let busy = null;
  let pending = false;
  let msg = null;
  let bio = d.member.bio || "";
  let savedBio = bio;
  let bioMsg = null;
  let bioPending = false;
  const same = (a, b) => a !== null && a !== undefined && String(a) === String(b);
  const card = ProfileCard(cardUrl(`?v=${ver}`), "いまのプロフィールカード");
  const live = h("p", { class: "mb-cz-live", role: "status", "aria-live": "polite" });
  const side = h("div", { class: "mb-cz-side" });
  const slots = {};

  const drawLive = () => fill(live, msg ? h("span", { class: msg.ok ? "form-ok" : "cmt-err", text: msg.text }) : h("span", { text: "アイテムを選ぶと、すぐにカードに反映されます。" }));

  function drawSlot(k) {
    const own = items.filter((i) => i.kind === k);
    const cur = equipped[k];
    const slot = slots[k] || (slots[k] = h("section", { class: "mb-slot", "aria-labelledby": `slot-${k}` }));
    fill(slot, 
      h("h2", { class: "mb-slot-h", id: `slot-${k}` }, h("span", { class: "en", text: KIND_EN[k] }), KIND_LABELS[k],
        h("span", { class: "mb-slot-cur", text: cur ? own.find((i) => same(i.id, cur))?.name || "装備中" : "なし" })),
      own.length
        ? h("ul", { class: "mb-owned" },
          h("li", {}, h("button", { type: "button", class: `mb-own mb-own--none${!cur ? " is-on" : ""}`, disabled: pending, "aria-pressed": !cur ? "true" : "false", onclick: () => equip(k, null) },
            h("span", { class: "mb-own-art" }, h("span", { class: "mb-art mb-art--off", "aria-hidden": "true" }, h("span", { class: "en", text: "Off" }))),
            h("span", { class: "mb-own-name", text: busy === `${k}:` ? "外しています…" : "なし" }))),
          own.map((i) => {
            const isOn = same(cur, i.id);
            return h("li", {}, h("button", { type: "button", class: `mb-own${isOn ? " is-on" : ""}${busy === `${k}:${i.id}` ? " is-busy" : ""}`, disabled: pending,
              "aria-pressed": isOn ? "true" : "false", onclick: () => equip(k, i.id) },
            h("span", { class: "mb-own-art" }, ItemArt(i)),
            h("span", { class: "mb-own-name", title: i.name, text: i.name }),
            isOn ? h("span", { class: "mb-own-on", text: "装備中" }) : null));
          }))
        : h("p", { class: "mb-slot-empty" }, "まだ持っていません。", h("a", { href: href("shop") }, "ショップで探す ", h("span", { class: "arrow", "aria-hidden": "true", text: "→" }))));
    return slot;
  }
  const drawSlots = () => ITEM_KINDS.forEach(drawSlot);

  async function equip(kind, id) {
    if (pending || same(equipped[kind], id) || (id === null && !equipped[kind])) return;
    busy = `${kind}:${id ?? ""}`;
    pending = true;
    msg = null;
    drawSlots();
    drawLive();
    try {
      const r = await post("/me/equip", { kind, item_id: id });
      equipped = r.equipped;
      ver += 1;
      card.set(cardUrl(`?v=${ver}`));
      const name = id ? items.find((i) => same(i.id, id))?.name : null;
      msg = { ok: true, text: name ? `${name} を着けました。` : `${KIND_LABELS[kind]}を外しました。` };
    } catch (e) {
      msg = { ok: false, text: e.message };
    }
    busy = null;
    pending = false;
    drawSlots();
    drawLive();
  }

  // 自己紹介（1行・60文字まで）
  const input = h("input", { id: "bio-in", type: "text", value: bio, placeholder: "カードに出る、ひとことの自己紹介", autocomplete: "off", "aria-describedby": "bio-count" });
  const count = h("span", { id: "bio-count", class: "mb-bio-count" });
  const field = h("div", { class: "mb-bio-field" }, input, count);
  const actBox = h("div", { class: "mb-bio-act" });
  const msgBox = h("div");
  function drawBio() {
    const over = len(bio) > BIO_MAX;
    const changed = bio.trim() !== savedBio;
    field.className = `mb-bio-field${over ? " is-over" : ""}`;
    count.textContent = `${len(bio)} / ${BIO_MAX}`;
    input.disabled = bioPending;
    fill(actBox, 
      h("button", { type: "submit", class: "btn btn--sm btn--solid", disabled: bioPending || over || !changed }, bioPending ? "保存中…" : "保存する"),
      savedBio ? h("button", { type: "button", class: "btn btn--sm", disabled: bioPending, onclick: () => saveBio(null) }, "消す") : null);
    fill(msgBox, 
      over ? h("p", { class: "cmt-err", text: `${BIO_MAX}文字までです。` }) : null,
      bioMsg ? h("p", { class: bioMsg.ok ? "form-ok" : "cmt-err", role: bioMsg.ok ? "status" : "alert", text: bioMsg.text }) : null);
  }
  input.addEventListener("input", () => {
    const v = input.value.replace(/[\r\n]+/g, " ");
    if (v !== input.value) input.value = v;
    bio = v;
    drawBio();
  });
  async function saveBio(value) {
    if (bioPending) return;
    bioMsg = null;
    bioPending = true;
    drawBio();
    try {
      const r = await post("/me/bio", { bio: value });
      bio = r.bio || "";
      savedBio = bio;
      input.value = bio;
      ver += 1;
      card.set(cardUrl(`?v=${ver}`));
      bioMsg = { ok: true, text: bio ? "自己紹介を保存しました。" : "自己紹介を消しました。" };
    } catch (e) {
      bioMsg = { ok: false, text: e.message };
    }
    bioPending = false;
    drawBio();
  }
  const form = h("form", { onsubmit: (e) => { e.preventDefault(); if (len(bio) <= BIO_MAX && bio.trim() !== savedBio) saveBio(bio.trim() || null); } },
    h("label", { class: "sr-only", for: "bio-in", text: `自己紹介(1行・${BIO_MAX}文字まで)` }), field, actBox, msgBox);

  drawSlots();
  drawLive();
  drawBio();
  side.append(...ITEM_KINDS.map((k) => slots[k]),
    h("section", { class: "mb-slot mb-bio-edit", "aria-labelledby": "bio-h" }, h("h2", { class: "mb-slot-h", id: "bio-h" }, h("span", { class: "en", text: "Bio" }), "自己紹介"), form));
  return h("div", { class: "mb-cz" },
    h("div", { class: "mb-cz-card" }, card.node, live,
      on("shop") ? h("a", { class: "link-arrow mb-cz-more", href: href("shop") }, "ショップでアイテムを探す ", h("span", { class: "arrow", "aria-hidden": "true", text: "→" })) : null),
    side);
}

// ==========================================
// 実績（カテゴリーのタイルを選ぶと、その実績と進み具合が出る）
// ==========================================
function rewardsOf(a) {
  return [a.reward_dp ? `${n(a.reward_dp)} FP` : "", a.reward_xp ? `${n(a.reward_xp)} XP` : "", a.reward_title ? `称号「${a.reward_title}」` : ""].filter(Boolean);
}
function categoriesOf(list, cats) {
  const map = new Map();
  for (const a of list) {
    const c = cats.find((x) => x.key === a.category || x.name === a.category);
    const key = c ? c.key : a.category || "other";
    let g = map.get(key);
    if (!g) map.set(key, (g = { key, name: c ? c.name || c.key : a.category || "その他", color: safeHex(c?.color), items: [], done: 0, total: 0 }));
    g.items.push({
      id: a.id, name: a.name, description: (a.secret && !a.unlocked ? a.hint || a.description : a.description) || null, unlocked: !!a.unlocked,
      unlocked_at: a.unlocked_at || null, progress: a.unlocked ? a.goal : a.progress, goal: a.goal, rewards: rewardsOf(a), secret: !!a.secret,
    });
    if (a.unlocked) g.done++;
    g.total++;
  }
  const rank = (k) => { const i = cats.findIndex((c) => c.key === k); return i >= 0 ? i : k === "other" ? 10000 : 1000; };
  return [...map.values()].sort((a, b) => rank(a.key) - rank(b.key));
}
const ratio = (done, total) => (total ? Math.max(0, Math.min(1, done / total)) : 0);

function AchItem(a) {
  const hasProg = !a.unlocked && a.progress !== null && a.progress !== undefined && a.goal !== null && a.goal !== undefined;
  const p = hasProg ? Math.max(0, Math.min(1, a.progress / Math.max(1, a.goal))) : 0;
  return h("li", { class: `mb-a${a.unlocked ? " is-done" : ""}${a.secret && !a.unlocked ? " is-secret" : ""}` },
    h("span", { class: "mb-a-ic", "aria-hidden": "true" }, a.unlocked ? IconCheck(14) : null),
    h("span", { class: "mb-a-b" },
      h("span", { class: "mb-a-name" }, a.name, a.secret ? h("span", { class: "mb-a-sec", text: "シークレット" }) : null,
        h("span", { class: "sr-only", text: a.unlocked ? "(解除済み)" : "(未解除)" })),
      a.description ? h("span", { class: "mb-a-desc", text: a.description }) : null,
      a.unlocked
        ? h("span", { class: "mb-a-when", text: `${a.unlocked_at ? `${dayLabel(a.unlocked_at, true)} に解除` : "解除済み"}${a.rewards.length ? ` · 報酬 ${a.rewards.join(" / ")}` : ""}` })
        : hasProg
          ? h("span", { class: "mb-a-prog" },
            h("span", { class: "mb-pbar", role: "progressbar", "aria-label": `${a.name}の進み具合`, "aria-valuemin": 0, "aria-valuemax": a.goal, "aria-valuenow": a.progress },
              h("i", { style: { width: `${(p * 100).toFixed(1)}%` } })),
            h("span", { class: "mb-a-num", text: `${n(a.progress)} / ${n(a.goal)}` }),
            a.rewards.length ? h("span", { class: "mb-a-rw", text: `報酬 ${a.rewards.join(" / ")}` }) : null)
          : h("span", { class: "mb-a-when", text: "未解除" })));
}

async function achievementsPage() {
  const d = await loadMy();
  const cats = categoriesOf(d.achievements, d.categories);
  if (!cats.length) return h("p", { class: "cm-empty", text: "まだ実績はありません。" });
  const tot = { done: cats.reduce((a, c) => a + c.done, 0), total: cats.reduce((a, c) => a + c.total, 0) };
  const fromHash = () => {
    const key = decodeURIComponent(location.hash.split("/")[3] || "");
    const i = cats.findIndex((c) => c.key === key);
    return i >= 0 ? i : 0;
  };
  let sel = fromHash();
  const tiles = cats.map((c, i) => {
    const full = c.total > 0 && c.done >= c.total;
    return h("button", { type: "button", role: "tab", id: `ach-t${i}`, "aria-controls": "ach-p",
      class: `ach-tile${full ? " is-full" : ""}${c.done ? "" : " is-zero"}`, style: { "--cat": c.color || "var(--red)" },
      onclick: () => choose(i, { scroll: true }), onkeydown: (e) => onKey(e, i) },
    h("span", { class: "ach-tile-name", text: c.name }),
    h("span", { class: "ach-tile-n" }, h("b", { text: String(c.done) }), h("small", { text: `/ ${c.total}` })),
    c.total ? h("span", { class: "mb-pbar ach-tile-bar", "aria-hidden": "true" }, h("i", { style: { width: `${(ratio(c.done, c.total) * 100).toFixed(1)}%` } })) : null,
    full ? h("span", { class: "ach-tile-ok", text: "COMPLETE" }) : null);
  });
  const panel = h("section", { class: "ach-panel", role: "tabpanel", id: "ach-p", tabindex: "0" });

  function draw() {
    const cur = cats[sel];
    tiles.forEach((t, i) => {
      t.classList.toggle("is-on", i === sel);
      t.setAttribute("aria-selected", i === sel ? "true" : "false");
      t.tabIndex = i === sel ? 0 : -1;
    });
    panel.style.setProperty("--cat", cur.color || "var(--red)");
    panel.setAttribute("aria-labelledby", `ach-t${sel}`);
    const curP = ratio(cur.done, cur.total);
    fill(panel, 
      h("div", { class: "ach-panel-head" },
        h("h3", { class: "ach-panel-h" }, h("span", { class: "ach-panel-dot", "aria-hidden": "true" }), cur.name),
        h("span", { class: "ach-panel-n" }, h("b", { text: String(cur.done) }), h("small", { text: ` / ${cur.total} 解除` })),
        cur.total ? h("span", { class: "mb-pbar ach-panel-bar", "aria-hidden": "true" }, h("i", { style: { width: `${(curP * 100).toFixed(1)}%` } })) : null),
      h("ul", { class: "ach-list" }, cur.items.map(AchItem)));
  }
  function choose(i, opts = {}) {
    sel = i;
    try { history.replaceState(null, "", `#/${S.gid}/achievements/${encodeURIComponent(cats[i].key)}`); } catch {}
    draw();
    if (opts.focus) tiles[i].focus();
    if (opts.scroll) {
      const top = panel.getBoundingClientRect().top;
      if (top > window.innerHeight * 0.7 || top < 0) panel.scrollIntoView({ behavior: reduced() ? "auto" : "smooth", block: "start" });
    }
  }
  function onKey(e, i) {
    const last = cats.length - 1;
    const to = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: last }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    choose(to > last ? 0 : to < 0 ? last : to, { focus: true });
  }
  draw();
  const pTot = ratio(tot.done, tot.total);
  return h("div", { class: "ach-x" },
    h("div", { class: "ach-sum" },
      h("p", { class: "ach-sum-n" }, h("b", { text: n(tot.done) }), h("small", { text: ` / ${n(tot.total)}` }), h("span", { text: "解除" })),
      tot.total ? h("span", { class: "mb-pbar mb-pbar--lg ach-sum-bar", role: "progressbar", "aria-label": "実績の解除", "aria-valuemin": 0, "aria-valuemax": tot.total, "aria-valuenow": tot.done },
        h("i", { style: { width: `${(pTot * 100).toFixed(1)}%` } })) : null),
    h("div", { class: "ach-x-body" },
      h("div", { class: "ach-tiles", role: "tablist", "aria-label": "実績のカテゴリー", "aria-orientation": "horizontal" }, tiles),
      panel));
}

// ==========================================
// マイデータ（30日間の活動・FP の履歴・出来事・試合予想）
// ==========================================
const md = (iso) => { const d = jst(iso); return d ? `${d.getUTCMonth() + 1}/${d.getUTCDate()}` : ""; };

function Block(id, en, jp, ...children) {
  return h("section", { class: "cm-block mb-block", id, "aria-labelledby": `${id}-h` },
    h("div", { class: "cm-block-head" }, h("h2", { class: "mb-block-h", id: `${id}-h` }, h("span", { class: "en", text: en }), jp)),
    children);
}

function Summary30(hist) {
  const days = hist.daily.slice(-30);
  const sum = (f) => days.reduce((a, d) => a + (f(d) || 0), 0);
  const msgs = sum((d) => d.messages);
  const vc = sum((d) => d.vc_seconds);
  const xp = sum((d) => d.xp);
  const dp = sum((d) => d.dp);
  const tiles = [
    ["メッセージ", n(msgs), "件", `1日平均 ${n(Math.round(msgs / Math.max(1, days.length)))}件`],
    ["ボイス", vc >= 3600 ? n(Math.floor(vc / 3600)) : n(Math.floor(vc / 60)), vc >= 3600 ? "時間" : "分", formatDuration(vc)],
    ["獲得 XP", n(xp), "XP", ""],
    ["獲得 FP", [Coin(), n(dp)], "FP", "チャット・ボイスの分も含む"],
  ];
  return h("dl", { class: "mb-sum" }, tiles.map(([l, v, u, note]) => h("div", { class: "mb-sum-t" },
    h("dt", { text: l }), h("dd", {}, h("b", {}, v), h("small", { text: u })), note ? h("dd", { class: "mb-sum-note", text: note }) : null)));
}

const METRICS = [["messages", "メッセージ", "件"], ["vc", "ボイス", "分"], ["emojis", "絵文字", "回"], ["xp", "XP", "XP"], ["dp", "FP", "FP"]];
const val = (d, k) => (k === "vc" ? Math.round((d.vc_seconds || 0) / 60) : k === "messages" ? d.messages || 0 : k === "emojis" ? d.emojis || 0 : k === "xp" ? d.xp || 0 : d.dp || 0);
const mdDate = (date) => `${Number(date.slice(5, 7))}/${Number(date.slice(8, 10))}`;
const dowDate = (date) => DOW[new Date(`${date}T00:00:00Z`).getUTCDay()];
function niceMax(x) {
  if (x <= 4) return 4;
  const p = Math.pow(10, Math.floor(Math.log10(x)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= x) return m * p;
  return 10 * p;
}
const fmtVc = (min) => (min >= 60 ? `${Math.floor(min / 60)}時間${min % 60 ? `${min % 60}分` : ""}` : `${min}分`);
const fmtMetric = (v, k) => (k === "vc" ? fmtVc(v) : `${n(v)} ${METRICS.find((m) => m[0] === k)[2]}`);

/** 日ごとの棒グラフ（30日の活動・絵文字の推移で使う）。draw で中身を差し替える */
function DayBars(dates) {
  let hover = null;
  let vals = [];
  let format = String;
  let bars = [];
  let tip = null;
  const plot = h("div", { class: "mb-plot", onmouseleave: () => setHover(null) });
  const axis = h("div", { class: "mb-axis", "aria-hidden": "true" }, dates.map((d, i) => h("span", {
    style: { left: `${((i + 0.5) / dates.length) * 100}%` }, class: (dates.length - 1 - i) % 7 === 0 || (i === 0 && (dates.length - 1) % 7 >= 3) ? null : "is-hidden", text: mdDate(d) })));
  function setHover(i) {
    hover = i;
    bars.forEach((b, j) => b.classList.toggle("is-hover", j === i));
    tip?.remove();
    tip = null;
    if (i !== null && vals.some((v) => v > 0)) {
      tip = h("div", { class: "mb-tip", role: "status", style: { left: `clamp(44px, ${((i + 0.5) / dates.length) * 100}%, calc(100% - 44px))` } },
        h("span", { text: `${mdDate(dates[i])}(${dowDate(dates[i])})` }), h("b", { text: format(vals[i]) }));
      plot.append(tip);
    }
  }
  function draw(next, opt) {
    vals = next;
    format = opt.format;
    const max = niceMax(Math.max(...vals, 0));
    const empty = vals.every((v) => v <= 0);
    hover = null;
    bars = dates.map((d, i) => h("li", { class: "mb-bar-c", onmouseenter: () => setHover(i) },
      h("button", { type: "button", class: "mb-bar-hit", "aria-label": `${mdDate(d)}(${dowDate(d)}) ${format(vals[i])}`, onfocus: () => setHover(i), onblur: () => setHover(null) },
        h("span", { class: "mb-bar", style: { height: `${vals[i] > 0 ? Math.max(1.5, (vals[i] / max) * 100) : 0}%`, "--i": String(i) } }))));
    fill(plot,
      h("div", { class: "mb-grid", "aria-hidden": "true" }, [max, max / 2, 0].map((t) => h("span", { class: "mb-grid-l", style: { bottom: `${(t / max) * 100}%` } },
        h("i", { text: empty && t > 0 ? "" : opt.hours && t >= 60 ? `${Math.round((t / 60) * 10) / 10}h` : (Math.round(t * 10) / 10).toLocaleString("ja-JP") })))),
      h("ol", { class: "mb-bars", "aria-label": opt.label }, bars),
      empty ? h("p", { class: "mb-chart-empty" }, h("span", { text: opt.emptyText })) : null);
    tip = null;
  }
  return { nodes: [plot, axis], draw };
}

function ActivityChart(daily) {
  const days = daily.slice(-30);
  let k = "messages";
  const seg = h("div", { class: "mb-seg", role: "tablist", "aria-label": "グラフの項目" });
  const sumP = h("p", { class: "mb-chart-sum" });
  const chart = DayBars(days.map((d) => d.date));
  function draw() {
    const vals = days.map((d) => val(d, k));
    const total = vals.reduce((a, b) => a + b, 0);
    const active = vals.filter((v) => v > 0).length;
    fill(seg, ...METRICS.map(([key, label]) => h("button", { type: "button", role: "tab", "aria-selected": key === k ? "true" : "false", class: "mb-seg-b",
      onclick: () => { k = key; draw(); } }, label)));
    fill(sumP, "30日で ", h("b", { text: fmtMetric(total, k) }), h("span", { text: `活動した日 ${active}日` }));
    chart.draw(vals, { format: (v) => fmtMetric(v, k), label: `日別の${METRICS.find((m) => m[0] === k)[1]}`, hours: k === "vc",
      emptyText: "この期間の記録はまだありません。日別の記録は、BOT がこれから毎日貯めていきます。" });
  }
  draw();
  return h("div", { class: "mb-chart" },
    h("div", { class: "mb-chart-top" }, seg, sumP),
    chart.nodes,
    h("details", { class: "mb-table" }, h("summary", { text: "表で見る" }),
      h("div", { class: "mb-table-scroll" }, h("table", {},
        h("thead", {}, h("tr", {}, ["日付", "メッセージ", "ボイス", "絵文字", "XP", "FP"].map((x) => h("th", { scope: "col", text: x })))),
        h("tbody", {}, [...days].reverse().map((d) => h("tr", {},
          h("th", { scope: "row", text: `${mdDate(d.date)}(${dowDate(d.date)})` }),
          h("td", { text: n(d.messages) }), h("td", { text: fmtVc(Math.round((d.vc_seconds || 0) / 60)) }), h("td", { text: n(d.emojis || 0) }),
          h("td", { text: n(d.xp) }), h("td", { text: n(d.dp) }))))))));
}

// ---------- 絵文字の記録 ----------
const EMOJI_URL = /^https:\/\/cdn\.discordapp\.com\/emojis\/\d{1,25}\.(?:png|gif|webp)(?:\?size=\d{1,4})?$/;
const emojiLabel = (e) => (e.url ? `:${e.name}:` : e.char || "");
function EmojiGlyph(e, size = 28) {
  if (e.url && EMOJI_URL.test(e.url)) return h("img", { class: "mb-emo-img", src: e.url, alt: `:${e.name}:`, width: size, height: size, loading: "lazy", decoding: "async" });
  return h("span", { class: "mb-emo-ch", style: { "font-size": `${size * 0.9}px` }, role: "img", "aria-label": e.char || "", text: e.char || "" });
}

function EmojiBoard(summary, daily) {
  if (!summary.total) return h("p", { class: "cm-empty", text: "まだ絵文字の記録がありません。メッセージやリアクションで絵文字を使うと、ここに貯まります（記録はこの機能ができた日から）。" });
  const days = daily.slice(-30);
  const top = (summary.top || []).filter((e) => (e.url && EMOJI_URL.test(e.url)) || e.char);
  let pick = null;
  const now = h("div", { class: "mb-emo-now" });
  const sumP = h("p", { class: "mb-chart-sum" });
  const chart = DayBars(days.map((d) => d.date));
  const tiles = top.map((e, i) => {
    const peak = Math.max(1, ...e.trend);
    return h("button", { type: "button", class: "mb-emo-t", "aria-pressed": "false", onclick: () => { pick = pick === e.key ? null : e.key; draw(); } },
      h("span", { class: "mb-emo-rank", text: String(i + 1).padStart(2, "0") }),
      h("span", { class: "mb-emo-g" }, EmojiGlyph(e)),
      h("span", { class: "mb-emo-body" },
        h("span", { class: "mb-emo-name" }, h("span", { class: "mb-emo-nm", text: e.url ? emojiLabel(e) : "" }), h("b", { text: n(e.count) }), h("small", { text: "回" })),
        h("span", { class: "mb-emo-split" }, h("span", { text: `メッセージ ${n(e.messages)}` }), h("span", { text: `リアクション ${n(e.reactions)}` })),
        h("span", { class: "mb-emo-spark", "aria-hidden": "true" }, e.trend.slice(-30).map((v) => h("i", { style: { height: `${v > 0 ? Math.max(12, (v / peak) * 100) : 0}%` } })))));
  });
  function draw() {
    const picked = top.find((e) => e.key === pick) || null;
    const vals = picked ? picked.trend.slice(-days.length) : days.map((d) => d.emojis || 0);
    const total = vals.reduce((a, b) => a + b, 0);
    tiles.forEach((t, i) => t.setAttribute("aria-pressed", top[i].key === pick ? "true" : "false"));
    fill(now,
      picked ? EmojiGlyph(picked, 30) : null,
      h("span", {}, picked ? (picked.url ? emojiLabel(picked) : "") : "すべての絵文字", h("small", { text: "の推移" })),
      picked ? h("button", { type: "button", class: "mb-seg-b", onclick: () => { pick = null; draw(); } }, "すべてに戻す") : null);
    fill(sumP, "30日で ", h("b", { text: `${n(total)} 回` }), h("span", { text: `使った日 ${vals.filter((v) => v > 0).length}日` }));
    chart.draw(vals, { format: (v) => `${n(v)} 回`, label: picked ? `${emojiLabel(picked)} の日別の回数` : "絵文字の日別の回数", emptyText: "この期間の記録はまだありません。" });
  }
  draw();
  const sum = [["使った回数", summary.total, "回"], ["メッセージ", summary.messages, "回"], ["リアクション", summary.reactions, "回"], ["使った絵文字", summary.kinds, "種類"]];
  return h("div", { class: "mb-emo" },
    h("dl", { class: "mb-sum" }, sum.map(([l, v, u]) => h("div", { class: "mb-sum-t" }, h("dt", { text: l }), h("dd", {}, h("b", { text: n(v) }), h("small", { text: u }))))),
    h("div", { class: "mb-chart" }, h("div", { class: "mb-chart-top" }, now, sumP), chart.nodes),
    h("h3", { class: "mb-emo-h" }, "よく使う絵文字", h("small", { text: "選ぶと、その絵文字の推移をグラフに出します" })),
    h("ol", { class: "mb-emo-list" }, tiles.map((t) => h("li", {}, t))),
    h("p", { class: "mb-emo-note", text: "1つのメッセージの中で同じ絵文字を何個使っても 1 回と数えます。リアクションは付けた回数です。" }));
}

function Ledger(hist) {
  if (!hist.ledger.length) return h("p", { class: "cm-empty", text: "まだ FP の記録がありません。" });
  const row = (e) => h("li", { class: `mb-led${e.amount < 0 ? " is-minus" : ""}` },
    h("time", { datetime: e.at }, md(e.at), h("small", { text: hm(e.at) })),
    h("span", { class: "mb-led-l", text: e.label || e.reason }),
    h("b", { class: "mb-led-a" }, signedNum(e.amount), h("small", { text: "FP" })));
  const first = hist.ledger.slice(0, 12);
  const rest = hist.ledger.slice(12);
  return h("div", { class: "mb-ledger" },
    h("ol", {}, first.map(row)),
    rest.length ? h("details", { class: "mb-more" }, h("summary", { text: `さらに ${rest.length}件を見る` }), h("ol", {}, rest.map(row))) : null,
    h("p", { class: "cm-note", text: "チャット・ボイスでの細かい加算は含みません(最新100件まで)。" }));
}

const EV_LABEL = { achievement: "実績", item: "アイテム", level: "レベル" };
function Events(events) {
  if (!events.length) return h("p", { class: "cm-empty", text: "まだ出来事はありません。" });
  return h("ol", { class: "mb-events" }, events.slice(0, 20).map((e) => h("li", { class: `mb-ev mb-ev--${e.type}` },
    h("span", { class: "mb-ev-k", text: EV_LABEL[e.type] || e.type }), h("span", { class: "mb-ev-l", text: e.label }),
    h("time", { datetime: e.at, text: dayLabel(e.at) }))));
}

async function dataPage() {
  const [d, hist] = await Promise.all([loadMy(), get("/me/history?days=30").catch(() => null)]);
  return [
    hist ? [
      Block("activity", "Activity", "30日間の活動", Summary30(hist),
        hist.daily.length ? ActivityChart(hist.daily) : h("p", { class: "cm-empty", text: "日別の記録はこれから貯まります。" })),
      hist.emojis ? Block("emoji", "Emoji", "絵文字の記録", EmojiBoard(hist.emojis, hist.daily)) : null,
      h("div", { class: "mb-two" },
        Block("fp", "FP History", "FP の履歴", Ledger(hist)),
        Block("events", "Timeline", "最近の出来事", Events(hist.events))),
    ] : h("p", { class: "cm-empty", text: "活動の記録を読み込めませんでした。しばらくしてから開き直してください。" }),
    on("predict") ? Block("predictions", "Predictions", "試合予想", PredictionsLive(d.predictions, d.active_picks)) : null,
  ];
}

// ==========================================
// ブラックジャック（BOT が配って精算する。ここは返ってきた結果を動かして見せるだけ）
// カードが山から飛んできて、伏せたカードがめくれ、ディーラーが1枚ずつ引き、結果の帯と FP の数え上げ。
// キーボード: H ヒット / S スタンド / D ダブル / P スプリット / Enter 配る
// ==========================================
const BJ_CHIPS = [10, 50, 100, 500, 1000];
const BJ_RESULT_LABEL = { win: "勝ち", lose: "負け", push: "引き分け", blackjack: "ブラックジャック" };
const RESULT_EN = { win: "WIN", lose: "LOSE", push: "PUSH", blackjack: "BLACKJACK" };
const ACTION_UI = { hit: ["ヒット", "HIT", "H"], stand: ["スタンド", "STAND", "S"], double: ["ダブル", "DOUBLE", "D"], split: ["スプリット", "SPLIT", "P"] };
const KEY_ACTION = { h: "hit", s: "stand", d: "double", p: "split" };
const BJ_TIMING = { step: 170, fly: 420, flip: 460, dealerStep: 560 };
const BET_KEY = "vct-bj-bet";
const SUIT_CHAR = { s: "♠", h: "♥", d: "♦", c: "♣" };
const FACE = { 1: "A", 11: "J", 12: "Q", 13: "K" };
const bjSigned = (x) => `${x > 0 ? "+" : x < 0 ? "−" : "±"}${n(Math.abs(x))}`;
const pKey = (hd, i, card) => `p${hd}-${i}-${card}`;
const dKey = (i, card) => (i < 2 ? `d-${i}` : `d-${i}-${card}`);

function cardFace(card) {
  const suit = card[0];
  const r = Number(card.slice(1));
  const label = FACE[r] || String(r);
  const suitJp = { s: "スペード", h: "ハート", d: "ダイヤ", c: "クラブ" }[suit];
  return { label, pip: SUIT_CHAR[suit], red: suit === "h" || suit === "d", name: `${suitJp}の${label}` };
}

function planDeal(prev, next, t = BJ_TIMING) {
  const fresh = !prev || prev.id !== next.id;
  const delays = {};
  let end = 0;
  const seen = new Set();
  if (!fresh) {
    prev.hands.forEach((hd, hi) => hd.cards.forEach((c, i) => seen.add(pKey(hi, i, c))));
    prev.dealer.cards.forEach((c, i) => seen.add(dKey(i, c)));
  }
  if (fresh) {
    const first = [pKey(0, 0, next.hands[0].cards[0]), dKey(0, null), pKey(0, 1, next.hands[0].cards[1]), dKey(1, null)];
    first.forEach((k, i) => { delays[k] = i * t.step; });
    seen.add(dKey(0, null)).add(dKey(1, null));
    end = 3 * t.step + t.fly;
  }
  let k = 0;
  next.hands.forEach((hd, hi) => hd.cards.forEach((c, i) => {
    const key = pKey(hi, i, c);
    if (key in delays || seen.has(key)) return;
    delays[key] = (fresh ? end : 0) + k++ * t.step;
  }));
  if (k) end = Math.max(end, Math.max(...Object.values(delays)) + t.fly);
  let flipAt = null;
  const hole = next.dealer.cards[1];
  if (hole && (fresh || !prev.dealer.cards[1])) {
    flipAt = end + 120;
    end = flipAt + t.flip;
  }
  let j = 0;
  next.dealer.cards.forEach((c, i) => {
    const key = dKey(i, c);
    if (i < 2 || seen.has(key)) return;
    delays[key] = end + 80 + j++ * t.dealerStep;
  });
  if (j) end = end + 80 + (j - 1) * t.dealerStep + t.fly;
  return { delays, flipAt, settleAt: end + (next.status === "finished" ? 160 : 0) };
}
const EMPTY_PLAN = { delays: {}, flipAt: null, settleAt: 0 };

// 1枚のカード。すでに場にあるカードは作り直さない（動きがやり直しにならないように）
function cardSpec(code, delay, flipAt) {
  return { code, delay, flipAt };
}
function makeCard(spec) {
  const node = h("span", { role: "img" }, h("span", {}));
  updateCard(node, spec);
  return node;
}
function updateCard(node, { code, delay, flipAt }) {
  node.className = `bj-card${delay !== undefined ? " is-deal" : ""}`;
  node.style.setProperty("--d", `${delay ?? 0}ms`);
  node.style.setProperty("--fd", `${flipAt ?? 0}ms`);
  const face = code ? cardFace(code) : null;
  node.setAttribute("aria-label", face ? face.name : "伏せたカード");
  const inner = node.firstChild;
  inner.className = `bj-card-in${!code ? " is-down" : flipAt !== undefined && flipAt !== null ? " is-flip" : ""}`;
  if (node._code !== code || !inner.firstChild) {
    node._code = code;
    fill(inner, 
      h("span", { class: `bj-face bj-front${face?.red ? " is-red" : ""}`, "aria-hidden": "true" },
        face ? [h("span", { class: "bj-ix" }, h("b", { text: face.label }), h("i", { text: face.pip })), h("span", { class: "bj-pip", text: face.pip }),
          h("span", { class: "bj-ix bj-ix--r" }, h("b", { text: face.label }), h("i", { text: face.pip }))] : null),
      h("span", { class: "bj-face bj-back", "aria-hidden": "true" }, h("span", { class: "bj-back-mark" })));
  }
}
// 箱の中身をキー付きでそろえる（残るものは動かさない）
function syncKeyed(box, list, make, update) {
  const old = box._keyed || new Map();
  const next = new Map();
  const nodes = list.map(([key, spec]) => {
    let node = old.get(key);
    if (node) update(node, spec);
    else node = make(spec);
    next.set(key, node);
    return node;
  });
  for (const [key, node] of old) if (!next.has(key)) node.remove();
  [...box.childNodes].forEach((c) => { if (!nodes.includes(c)) c.remove(); });
  nodes.forEach((node, i) => { if (box.childNodes[i] !== node) box.insertBefore(node, box.childNodes[i] || null); });
  box._keyed = next;
}
// 中身の印（sig）が変わったときだけ作り直す（出てくるときの動きを何度もやり直さない）
function patch(box, sig, build) {
  if (box._sig === sig) return;
  box._sig = sig;
  fill(box, ...[build()].flat(Infinity).filter(Boolean));
}
const chipTone = (v) => (v >= 1000 ? "1000" : v >= 500 ? "500" : v >= 100 ? "100" : v >= 50 ? "50" : "10");
function overallOf(g) {
  const rs = g.hands.map((x) => x.result);
  if (rs.length === 1) return rs[0] || "lose";
  const net = g.result?.net ?? 0;
  return net > 0 ? "win" : net < 0 ? "lose" : "push";
}

function Banner(game) {
  const r = overallOf(game);
  const net = game.result?.net ?? 0;
  const num = document.createTextNode(bjSigned(reduced() ? net : 0));
  const node = h("div", { class: `bj-banner is-${r}`, role: "status", "aria-live": "polite" },
    h("span", { class: "bj-banner-en en", "aria-hidden": "true", text: RESULT_EN[r] }),
    h("span", { class: "bj-banner-t" },
      h("b", { text: BJ_RESULT_LABEL[r] }),
      h("span", { class: "bj-banner-fp" }, Coin(), num, h("small", { text: "FP" })),
      game.result ? h("span", { class: "bj-banner-sub", text: `ベット ${n(game.result.bet_total)} FP・払い戻し ${n(game.result.payout)} FP` }) : null),
    net > 0 && !reduced() ? h("span", { class: "bj-burst", "aria-hidden": "true" },
      Array.from({ length: 12 }, (_, i) => h("i", { style: { "--a": `${i * 30 + 8}deg`, "--r": `${90 + (i % 3) * 34}px` } }))) : null);
  if (!reduced()) {
    const t0 = performance.now();
    const step = (now) => {
      const p = Math.min(1, (now - t0) / 900);
      num.textContent = bjSigned(Math.round(net * (1 - Math.pow(1 - p, 3))));
      if (p < 1 && node.isConnected !== false) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  return node;
}

function Rules(lim) {
  const items = [
    ["目的", "カードの合計をディーラーより 21 に近づけます。21 を超えたらバースト（負け）。"],
    ["数え方", "2〜10 はそのまま、J・Q・K は 10、A は 1 か 11 の都合のいいほう。"],
    ["ヒット / スタンド", "ヒットで 1 枚引く。スタンドでそのハンドを終わりにします。"],
    ["ダブル", "最初の 2 枚のときだけ。ベットを 2 倍にして 1 枚だけ引いて終わり。"],
    ["スプリット", "同じ数字の 2 枚を 2 つのハンドに分けます（1 回まで・同額を追加）。A を分けたときは 1 枚ずつで終わり。"],
    ["ディーラー", "17 以上になるまで引きます。"],
    ["払い戻し", "勝ちは 2 倍、最初の 2 枚で 21（ブラックジャック）は 2.5 倍、引き分けはベットが戻ります。"],
    ["ベット", `${n(lim.min)}〜${n(lim.max)} FP。30 分操作しないゲームは自動でスタンドして精算します。Discord の /blackjack と同じゲームです。`],
  ];
  return h("div", { class: "bj-rules", id: "bj-rules" },
    h("dl", {}, items.map(([k, v]) => h("div", {}, h("dt", { text: k }), h("dd", { text: v })))),
    h("p", { class: "bj-rules-keys" }, "キーボード：", h("kbd", { text: "H" }), " ヒット ", h("kbd", { text: "S" }), " スタンド ", h("kbd", { text: "D" }), " ダブル ",
      h("kbd", { text: "P" }), " スプリット ", h("kbd", { text: "Enter" }), " 配る"));
}

async function blackjackPage() {
  const initial = await get("/games/blackjack");
  wallet.init(initial.balance);
  const lim = initial.limits;
  let view = { table: initial, plan: EMPTY_PLAN };
  let shown = initial;
  let current = initial;
  let busy = false;
  let err = null;
  let rules = false;
  let bet = initial.game?.bet || 100;
  let timer = null;
  if (!initial.game) {
    try {
      const v = Number(localStorage.getItem(BET_KEY));
      if (Number.isInteger(v) && v >= lim.min && v <= lim.max) bet = v;
    } catch { /* 保存できない設定のブラウザ */ }
  }
  onCleanup(() => clearTimeout(timer));

  const derived = () => {
    const settled = shown === view.table;
    const game = view.table.game;
    const sgame = shown.game && game && shown.game.id === game.id ? shown.game : null;
    const playing = !!game && game.status === "playing";
    return { settled, game, sgame, playing };
  };

  // ---------- 変わらない骨組み ----------
  const stats = h("dl", { class: "bj-stats" });
  const rulesBtn = h("button", { type: "button", class: "bj-rules-btn", "aria-expanded": "false", "aria-controls": "bj-rules", onclick: () => { rules = !rules; render(); } }, "ルール");
  const rulesSlot = h("div", { style: { display: "contents" } });
  const dealerHead = h("div", { class: "bj-hand-head" });
  const dealerCards = h("div", { class: "bj-cards" });
  const mid = h("div", { class: "bj-mid" });
  const youRow = h("div", { class: "bj-row bj-row--you" });
  const felt = h("div", { class: "bj-felt" },
    h("div", { class: "bj-shoe", "aria-hidden": "true" }, h("i"), h("i"), h("i")),
    h("p", { class: "bj-felt-rule en", "aria-hidden": "true", text: "BLACKJACK PAYS 3 TO 2 · DEALER STANDS ON 17" }),
    h("div", { class: "bj-row bj-row--dealer" }, h("div", { class: "bj-hand bj-hand--dealer" }, dealerHead, dealerCards)),
    mid, youRow);
  const errSlot = h("div", { style: { display: "contents" } });
  const ctl = h("div", { class: "bj-ctl" });
  const recent = h("div", { style: { display: "contents" } });
  const root = h("div", { class: "bj" },
    h("div", { class: "bj-top" },
      h("span", { class: "bj-wallet" }, h("span", { class: "bj-wallet-l", text: "FP 残高" }), h("span", { class: "bj-wallet-v" }, Coin(), FpCounter(), h("small", { text: "FP" }))),
      stats, rulesBtn),
    rulesSlot, felt, errSlot, ctl, recent);

  // ---------- 1つのハンド ----------
  function makeHand() {
    const head = h("div", { class: "bj-hand-head" });
    const cards = h("div", { class: "bj-cards" });
    const betLine = h("div", { class: "bj-bet" });
    const node = h("div", { class: "bj-hand" }, head, cards, betLine);
    node._parts = { head, cards, betLine };
    return node;
  }
  function updateHand(node, { hand, idx, count, gameId, plan, shownHand, active }) {
    const st = shownHand?.status;
    const res = shownHand?.result;
    const tag = res ? BJ_RESULT_LABEL[res] : st === "bust" ? "バースト" : st === "blackjack" ? "ブラックジャック" : null;
    const tone = res === "win" || res === "blackjack" || st === "blackjack" ? "win" : res === "lose" || st === "bust" ? "lose" : res === "push" ? "push" : "";
    node.className = `bj-hand${active ? " is-active" : ""}${tone ? ` is-${tone}` : ""}${st === "bust" ? " is-bust" : ""}`;
    const { head, cards, betLine } = node._parts;
    const score = shownHand ? (shownHand.soft && (st === "playing" || st === "waiting") ? `${shownHand.score - 10} / ${shownHand.score}` : String(shownHand.score)) : "–";
    patch(head, JSON.stringify([count, idx, score, tag, tone, active]), () => [
      h("span", { class: "bj-hand-no", text: count > 1 ? `HAND ${idx + 1}` : "YOU" }),
      h("span", { class: "bj-score", "aria-label": `合計 ${shownHand?.score ?? "?"}`, text: score }),
      tag ? h("span", { class: `bj-tag is-${tone || "push"}`, text: tag }) : null,
      active ? h("span", { class: "bj-turn", text: "プレイ中" }) : null]);
    cards.style.setProperty("--n", String(hand.cards.length));
    syncKeyed(cards, hand.cards.map((c, i) => { const key = pKey(idx, i, c); return [`${gameId}-${key}`, cardSpec(c, plan.delays[key])]; }), makeCard, updateCard);
    patch(betLine, JSON.stringify([hand.bet, hand.doubled, shownHand?.payout || 0]), () => [
      h("span", { class: "bj-chip bj-chip--sm", "data-v": chipTone(hand.bet), "aria-hidden": "true" }),
      h("span", {}, "BET ", h("b", { text: n(hand.bet) }), " FP"),
      hand.doubled ? h("span", { class: "bj-x2", text: "×2" }) : null,
      shownHand?.payout ? h("span", { class: "bj-pay", text: `+${n(shownHand.payout)}` }) : null]);
  }

  // ---------- 操作の欄 ----------
  let ctlMode = null;
  let parts = {};
  function buildCtl(playing) {
    parts = {};
    if (playing) {
      parts.acts = Object.keys(ACTION_UI).map((a) => {
        const [label, en, key] = ACTION_UI[a];
        const cost = h("small");
        const b = h("button", { type: "button", class: `bj-act bj-act--${a}`, "aria-keyshortcuts": key, onclick: () => act(a) },
          h("span", { class: "bj-act-en en", "aria-hidden": "true", text: en }), h("b", { text: label }),
          a === "double" || a === "split" ? cost : null, h("kbd", { "aria-hidden": "true", text: key }));
        b._cost = cost;
        b._a = a;
        return b;
      });
      fill(ctl, h("div", { class: "bj-acts" }, parts.acts));
      return;
    }
    parts.chips = BJ_CHIPS.map((v) => h("button", { type: "button", class: "bj-chip", "data-v": String(v), "aria-label": `${v} FP 足す`,
      onclick: () => { bet = Math.min(lim.max, Math.max(0, (bet || 0) + v)); render(); } }, h("span", { text: v >= 1000 ? "1K" : String(v) })));
    parts.input = h("input", { class: "bj-bet-in", type: "number", inputmode: "numeric", min: lim.min, max: lim.max, step: 10 });
    parts.input.addEventListener("input", () => { bet = Math.max(0, Math.min(lim.max * 10, Math.floor(Number(parts.input.value) || 0))); render(); });
    parts.quick = [
      ["クリア", () => 0],
      ["½", (b) => Math.max(lim.min, Math.floor(b / 2))],
      ["×2", (b) => Math.min(lim.max, Math.max(lim.min, b * 2))],
      ["MAX", () => Math.max(lim.min, Math.min(lim.max, Math.floor(wallet.dp / 10) * 10))],
    ].map(([label, f]) => h("button", { type: "button", onclick: () => { bet = f(bet); render(); } }, label));
    parts.dealLabel = h("b");
    parts.deal = h("button", { type: "button", class: "bj-deal", "aria-keyshortcuts": "Enter", onclick: () => deal() },
      h("span", { class: "bj-act-en en", "aria-hidden": "true", text: "DEAL" }), parts.dealLabel, h("kbd", { "aria-hidden": "true", text: "Enter" }));
    parts.note = h("p", { class: "bj-betnote" });
    fill(ctl, h("div", { class: "bj-betbar" },
      h("div", { class: "bj-chips", role: "group", "aria-label": "チップを足す" }, parts.chips),
      h("div", { class: "bj-betline" },
        h("label", { class: "bj-bet-field" }, h("span", { text: "ベット" }), parts.input, h("small", { text: "FP" })),
        h("div", { class: "bj-quick" }, parts.quick),
        parts.deal),
      parts.note));
  }

  const betProblem = () => (bet < lim.min ? `ベットは ${n(lim.min)} FP から` : bet > lim.max ? `ベットは ${n(lim.max)} FP まで` : bet > wallet.dp ? "FP が足りません" : null);
  const canDeal = () => { const { playing, settled } = derived(); return !playing && settled && !busy && !betProblem(); };

  // ---------- 描く ----------
  function render() {
    const { settled, game, sgame, playing } = derived();
    root.className = `bj${playing ? " is-playing" : ""}${busy ? " is-busy" : ""}`;

    const sum = shown.summary;
    const rate = sum.games ? Math.round((sum.wins / sum.games) * 100) : null;
    patch(stats, JSON.stringify(sum), () => [
      h("div", {}, h("dt", { text: "プレイ" }), h("dd", { text: n(sum.games) })),
      h("div", {}, h("dt", { text: "勝率" }), h("dd", { text: rate === null ? "–" : `${rate}%` })),
      h("div", {}, h("dt", { text: "通算" }), h("dd", { class: sum.net > 0 ? "is-up" : sum.net < 0 ? "is-down" : null, text: bjSigned(sum.net) })),
      h("div", {}, h("dt", { text: "最高" }), h("dd", { text: sum.best > 0 ? `+${n(sum.best)}` : "–" }))]);
    rulesBtn.setAttribute("aria-expanded", rules ? "true" : "false");
    patch(rulesSlot, String(rules), () => (rules ? Rules(lim) : null));

    // ディーラー
    const ds = sgame?.dealer ?? null;
    patch(dealerHead, JSON.stringify([ds && ds.cards.some((c) => !c) ? `${ds.score} + ?` : ds ? ds.score : "–", sgame?.status, sgame?.dealer.blackjack, sgame?.dealer.score]), () => [
      h("span", { class: "bj-hand-no", text: "DEALER" }),
      h("span", { class: "bj-score", text: ds ? (ds.cards.some((c) => !c) ? `${ds.score} + ?` : String(ds.score)) : "–" }),
      sgame?.status === "finished" && sgame.dealer.blackjack ? h("span", { class: "bj-tag is-lose", text: "ブラックジャック" }) : null,
      sgame?.status === "finished" && sgame.dealer.score > 21 ? h("span", { class: "bj-tag is-win", text: "バースト" }) : null]);
    dealerCards.style.setProperty("--n", String(game?.dealer.cards.length || 2));
    if (game) {
      if (dealerCards._slots) { fill(dealerCards); dealerCards._slots = false; }
      syncKeyed(dealerCards, game.dealer.cards.map((c, i) => {
        const key = dKey(i, c);
        return [`${game.id}-${key}`, cardSpec(c, view.plan.delays[key], i === 1 ? view.plan.flipAt : undefined)];
      }), makeCard, updateCard);
    } else if (!dealerCards._slots) {
      dealerCards._keyed = new Map();
      fill(dealerCards, h("span", { class: "bj-slot" }), h("span", { class: "bj-slot" }));
      dealerCards._slots = true;
    }

    // 結果の帯
    const showBanner = settled && shown.game?.status === "finished";
    patch(mid, showBanner ? `b-${shown.game.id}` : !game ? "hello" : "", () =>
      showBanner ? Banner(shown.game) : !game ? h("p", { class: "bj-hello" }, "チップを選んで ", h("b", { text: "配る" }), " を押すとゲームが始まります") : null);

    // あなたのハンド
    youRow.className = `bj-row bj-row--you${game && game.hands.length > 1 ? " is-split" : ""}`;
    if (game) {
      if (youRow._empty) { fill(youRow); youRow._empty = false; }
      syncKeyed(youRow, game.hands.map((hand, i) => [`${game.id}-h${i}`, {
        hand, idx: i, count: game.hands.length, gameId: game.id, plan: view.plan,
        shownHand: sgame ? sgame.hands[i] ?? null : null, active: playing && settled && game.active === i && game.hands.length > 1,
      }]), (spec) => { const node = makeHand(); updateHand(node, spec); return node; }, updateHand);
    } else if (!youRow._empty) {
      youRow._keyed = new Map();
      fill(youRow, h("div", { class: "bj-hand" }, h("div", { class: "bj-hand-head" }, h("span", { class: "bj-hand-no", text: "YOU" })),
        h("div", { class: "bj-cards" }, h("span", { class: "bj-slot" }), h("span", { class: "bj-slot" }))));
      youRow._empty = true;
    }

    patch(errSlot, err || "", () => (err ? h("p", { class: "bj-err", role: "alert", text: err }) : null));

    // 操作
    const mode = playing ? "acts" : "bet";
    if (mode !== ctlMode) { ctlMode = mode; buildCtl(playing); }
    if (playing) {
      const cost = game.active !== null ? game.hands[game.active].bet : 0;
      parts.acts.forEach((b) => {
        b.disabled = !(settled && !busy && game.actions.includes(b._a));
        b._cost.textContent = `+${n(cost)} FP`;
      });
    } else {
      parts.chips.forEach((b) => { b.disabled = busy; });
      parts.quick.forEach((b) => { b.disabled = busy; });
      const want = bet ? String(bet) : "";
      if (parts.input.value !== want && !(document.activeElement === parts.input && Number(parts.input.value || 0) === bet)) parts.input.value = want;
      parts.dealLabel.textContent = shown.game?.status === "finished" ? "もう一度" : "配る";
      parts.deal.disabled = !canDeal();
      const problem = betProblem();
      parts.note.textContent = problem && bet > 0 ? problem : `${n(lim.min)}〜${n(lim.max)} FP。チップを押すと足されます。`;
    }

    patch(recent, JSON.stringify(sum.recent.map((r) => r.id)), () => (sum.recent.length ? h("div", { class: "bj-recent" },
      h("span", { class: "bj-recent-l", text: "直近の結果" }),
      h("ol", {}, sum.recent.map((r) => h("li", { class: `is-${r.net > 0 ? "win" : r.net < 0 ? "lose" : "push"}`, title: `${BJ_RESULT_LABEL[r.result]}（${bjSigned(r.net)} FP）` },
        h("b", { text: r.result === "blackjack" ? "BJ" : r.result === "win" ? "W" : r.result === "lose" ? "L" : "P" }), h("small", { text: bjSigned(r.net) }))))) : null));
  }

  // ---------- 動き ----------
  function show(next) {
    const plan = next.game ? planDeal(current.game, next.game) : EMPTY_PLAN;
    const wait = reduced() ? Math.min(plan.settleAt, 250) : plan.settleAt;
    current = next;
    view = { table: next, plan };
    clearTimeout(timer);
    if (next.game?.status !== "finished") wallet.set(next.balance);  // ベットはすぐ減り、勝ち分は結果の帯と一緒に入る
    const finish = () => { shown = next; wallet.set(next.balance); render(); };
    if (wait > 0) { render(); timer = setTimeout(finish, wait); } else finish();
  }

  async function run(promise) {
    busy = true;
    err = null;
    render();
    try {
      show(await promise);
    } catch (e) {
      err = e.message;
      if (["no_game", "game_in_progress", "bad_action"].includes(e.code)) {
        try {
          const again = await get("/games/blackjack");
          current = again;
          view = { table: again, plan: EMPTY_PLAN };
          shown = again;
          wallet.set(again.balance);
        } catch { /* そのまま */ }
      }
    }
    busy = false;
    render();
  }

  function deal() {
    if (!canDeal()) return;
    try { localStorage.setItem(BET_KEY, String(bet)); } catch { /* 保存できない設定のブラウザ */ }
    if (window.innerWidth < 768) {  // スマホ: カードとボタンが一緒に見えるように、台を画面の上に
      const r = felt.getBoundingClientRect();
      if (r.top < 0 || r.bottom + 96 > window.innerHeight) felt.scrollIntoView({ block: "start", behavior: "instant" });
    }
    run(post("/games/blackjack/start", { bet }));
  }
  function act(a) {
    const { game, playing, settled } = derived();
    if (!game || !playing || !settled || busy || !game.actions.includes(a)) return;
    run(post("/games/blackjack/action", { game_id: game.id, action: a }));
  }

  const onKey = (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey || e.repeat) return;
    const t = e.target;
    const { playing } = derived();
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) {
      if (e.key === "Enter" && t.tagName === "INPUT" && t.classList.contains("bj-bet-in")) { e.preventDefault(); deal(); }
      return;
    }
    const a = KEY_ACTION[e.key.toLowerCase()];
    if (a && playing) { e.preventDefault(); act(a); }
    else if (e.key === "Enter" && !playing) {
      const onButton = t && (t.tagName === "BUTTON" || t.tagName === "A" || t.tagName === "SUMMARY");
      if (onButton && !t.closest(".bj-chips, .bj-quick")) return;
      e.preventDefault();
      deal();
    }
  };
  window.addEventListener("keydown", onKey);
  onCleanup(() => window.removeEventListener("keydown", onKey));
  wallet.on(() => { if (ctlMode === "bet") render(); });

  render();
  return root;
}

// ==========================================
// 画面の切り替え（#/サーバーID/ページ）
// ==========================================
const SUB = {
  shop: [shopPage, "FAN Point(FP)でプロフィールカードのアイテムを買えます。選ぶと試着できます。"],
  customize: [customizePage, "持っているアイテムを選ぶと、すぐにプロフィールカードに反映されます。"],
  achievements: [achievementsPage, "カテゴリーを選ぶと、その実績と進み具合を見られます。"],
  data: [dataPage, "Discord サーバーでの活動を、グラフと記録で振り返れます。"],
  blackjack: [blackjackPage, "FAN Point(FP)を賭けてディーラーと勝負。Discord の /blackjack と同じゲームです。"],
};

function go(hash) {
  if (location.hash === hash) route();
  else location.hash = hash;
}

let lastKey = "";
async function route() {
  const [, hashGuild, hashPage] = location.hash.split("/");
  const ids = S.me.guilds.map((g) => g.id);
  let saved = null;
  try { saved = localStorage.getItem("dz-guild"); } catch {}
  const gid = ids.includes(hashGuild) ? hashGuild : ids.includes(saved) ? saved : ids[0];
  const page = PAGES[hashPage] ? hashPage : "home";
  // 実績のカテゴリーを選んだだけ（URLの4つ目）のときは作り直さない
  const key = `${gid}/${page}`;
  if (key === lastKey && page === "achievements" && document.querySelector(".ach-x")) return;
  lastKey = key;
  if (gid !== hashGuild || page !== hashPage) history.replaceState(null, "", `#/${gid}/${page}`);
  S.gid = gid;
  S.page = page;
  try { localStorage.setItem("dz-guild", gid); } catch {}
  S.cleanups.splice(0).forEach((f) => f());
  const id = ++S.renderId;
  document.title = `${PAGES[page][1]}｜${S.me.brand || "VCT FAN JP"}`;
  window.scrollTo(0, 0);

  const main = h("main", { id: "main", tabindex: "-1" });
  fill(app, Header(), main);
  let nodes;
  if (page === "home") {
    main.append(MeHead(null), darkSection(loading()));
    nodes = await homePage();
  } else {
    const [build, lead] = SUB[page];
    const body = h("div", { class: "wrap" }, loading());
    main.append(MeHero(PAGES[page][0], PAGES[page][1], lead), h("section", { class: `sec sec--dark mb-sec${page === "blackjack" ? " bj-sec" : ""}` }, body));
    let content;
    const feature = PAGE_FEATURE[page];
    if (!on("economy") || !on(feature)) {
      content = Notice("off", "Off", "このサーバーでは使えません", "この機能は、このサーバーではお休み中です。ほかのサーバーのマイページは、ページ下の「サーバー」の一覧から開けます。");
    } else {
      try {
        content = await build();
      } catch (err) {
        content = errorNotice(err);
      }
    }
    if (id !== S.renderId) return;
    fill(body, ...[content].flat(Infinity).filter(Boolean));
    return;
  }
  if (id !== S.renderId) return;
  fill(main, ...nodes.flat(Infinity).filter(Boolean));
}

async function start() {
  try {
    S.me = await api("/api/me");
  } catch {
    return;
  }
  if (!S.me.guilds.length) {
    fill(app, h("main", {}, h("section", { class: "mb-head" }, h("div", { class: "wrap" }, h("div", { class: "mb-head-t" },
      h("span", { class: "kicker", text: "My Page" }), h("h1", { class: "mb-head-h", text: "表示できるサーバーがありません" })))),
    darkSection(Notice("not_member", "Join", "BOT がいるサーバーに参加しよう", "BOT が参加しているサーバーのメンバーだけが使えます。サーバーに参加してから、もう一度ログインしてください。"),
      h("div", { class: "btns", style: { "margin-top": "24px" } }, h("a", { class: "btn btn--sm", href: "/logout", text: "ログアウト" })))));
    return;
  }
  window.addEventListener("hashchange", () => route());
  await route();
}

start();
