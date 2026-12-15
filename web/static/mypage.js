// マイページ（サーバー管理の権限が無いメンバーがログインしたときの画面）
// データは /api/my/...（中身は VCT FAN サイトのマイページと同じ。web/member_api.py）
// 利用者が入力した文字（商品名・一言など）は必ず textContent で入れて、HTMLとして扱わない。

// [キー, アイコン, 名前, メニューに出す説明, 必要な機能]
export const MY_TABS = [
  ["home", "board", "マイページ", "レベル・FP・プロフィール", null],
  ["achievements", "trophy", "実績", "クエストの達成状況", "achievements"],
  ["items", "bag", "着せ替え", "持っているアイテムを着ける", "shop"],
  ["shop", "cart", "ショップ", "FPでアイテムを買う", "shop"],
  ["blackjack", "gamepad", "ブラックジャック", "FPを賭けて遊ぶ", "blackjack"],
  ["history", "chart", "履歴", "FPの記録・できごと", "economy"],
];

// このサーバーで使えるタブ（機能が OFF のものは出さない。レベル・FP が OFF ならマイページだけ）
export function myTabs(guild) {
  const on = (key) => !guild?.features || guild.features[key] !== false;
  return MY_TABS.filter(([, , , , feature]) => !feature || (on("economy") && on(feature)));
}

const KIND_ICON = { background: "image", font: "font", title: "tag", color: "palette" };
const KIND_ORDER = ["background", "font", "title", "color"];
const SUIT = { s: "♠", h: "♥", d: "♦", c: "♣" };
const RANK = { 1: "A", 11: "J", 12: "Q", 13: "K" };
const RESULT = { win: "勝ち", lose: "負け", push: "引き分け", blackjack: "ブラックジャック！" };

export function createMyPage(h) {
  const { el, icon, api, busy, toast, state, pageHead, bar, fmt, sheet, field, fmtTime, fmtDate, renderPage } = h;
  const gid = () => state.guildId;
  const guild = () => state.me.guilds.find((g) => g.id === gid());
  const on = (key) => guild()?.features?.[key] !== false;
  const q = (path) => `/api/my${path}${path.includes("?") ? "&" : "?"}guild_id=${gid()}`;
  const get = (path) => api(q(path));
  const post = (path, json = {}) => api(`/api/my${path}`, { method: "POST", json: { guild_id: gid(), ...json } });
  const cardUrl = (extra = "") => `${q("/me/card.png")}${extra}&t=${Date.now()}`;
  const vcText = (sec) => `${fmt(Math.floor(sec / 3600))}時間${Math.floor((sec % 3600) / 60)}分`;

  async function load() {
    state.my = await get("/me");
    return state.my;
  }

  async function reload() {
    await load();
    await renderPage();
  }

  // ---------- マイページ（ホーム） ----------
  async function homePage() {
    const d = state.my || await load();
    const m = d.member;
    if (!on("economy")) {
      return [hero(d, []), el("div", { class: "notice" }, icon("lock"), el("h2", { text: "このサーバーではレベル・FPを使っていません" }),
        el("p", { text: "ほかのサーバーのマイページは、右上のサーバーの切り替えから開けます。" }))];
    }
    const history = await get("/me/history?days=30").catch(() => null);
    const done = d.achievements.filter((a) => a.unlocked).length;

    const daily = el("button", { class: `btn ${m.daily_claimed_today ? "ghost" : "primary"} cut`, disabled: m.daily_claimed_today },
      icon("calendar"), m.daily_claimed_today ? "デイリー受け取り済み" : "デイリー報酬を受け取る");
    daily.onclick = () => busy(daily, async () => { const res = await post("/me/daily"); await reload(); return res; });
    const editBio = el("button", { class: "btn ghost cut", onclick: () => openBio(m.bio) }, icon("edit"), "一言を編集");

    const ratio = m.xp_needed ? m.xp_in_level / m.xp_needed : 0;
    const tiles = el("div", { class: "tiles my-tiles" },
      tileBox("levelup", "レベル", `Lv.${m.level}`, bar(ratio), `次のレベルまで あと ${fmt(m.xp_needed - m.xp_in_level)} XP`),
      tileBox("points", "FP", `${fmt(m.dp)} FP`),
      tileBox("chat", "メッセージ", fmt(m.messages), null, `リアクション ${fmt(m.reactions)}`),
      tileBox("speaker", "VCの時間", vcText(m.vc_seconds)),
      on("achievements") ? tileBox("trophy", "実績", `${done} / ${d.achievements.length}`, bar(done / Math.max(1, d.achievements.length))) : null,
      tileBox("calendar", "デイリー", `${fmt(m.daily_streak)}日連続`, null,
        m.daily_claimed_today && m.daily_next_at ? `次は ${fmtTime(m.daily_next_at)} から` : "今日はまだ受け取っていません"));

    const cardImg = el("img", { class: "my-card", src: cardUrl(), alt: "プロフィールカード" });
    const panels = [
      h.panel("intro", "プロフィールカード", cardImg,
        el("p", { class: "muted small", text: "カードの背景・フォント・称号・色は「着せ替え」で変えられます。" })),
      history ? h.panel("chart", "最近30日の活動（XP）", activityChart(history.daily)) : null,
      on("predict") && d.predictions ? h.panel("predict", "試合予想", predictBox(d)) : null,
      history ? h.panel("list", "最近のできごと", el("div", { class: "list" }, history.events.length
        ? history.events.slice(0, 8).map((ev) => el("div", { class: "list-row" }, icon({ achievement: "trophy", item: "bag", level: "levelup" }[ev.type] || "check"),
          el("div", { class: "grow" }, el("b", { text: ev.label }), el("small", { text: fmtTime(ev.at) }))))
        : el("div", { class: "empty", text: "まだありません。" }))) : null,
    ];
    return [hero(d, [daily, editBio]), tiles, el("div", { class: "home-grid my-grid" }, panels.filter(Boolean))];
  }

  function hero(d, actions) {
    const m = d.member;
    return el("section", { class: "hero cut" },
      el("div", { class: "hero-stripes", "aria-hidden": "true" }, el("i"), el("i"), el("i")),
      el("div", { class: "hero-main" },
        el("img", { class: "hero-icon cut", src: m.avatar, alt: "" }),
        el("div", { class: "grow" },
          el("div", { class: "eyebrow", text: `MY PAGE // ${d.guild.name}` }),
          el("h1", {}, m.name, m.title ? el("span", { class: "tag my-title", text: m.title }) : null),
          m.bio ? el("p", { class: "my-bio", text: m.bio }) : null,
          el("div", { class: "hero-meta" },
            on("economy") ? el("span", {}, icon("levelup"), `Lv.${m.level}`) : null,
            on("economy") ? el("span", {}, icon("points"), `${fmt(m.dp)} FP`) : null,
            m.joined_at ? el("span", {}, icon("calendar"), `${fmtDate(m.joined_at)} 参加`) : null))),
      actions.length ? el("div", { class: "my-actions" }, actions) : null);
  }

  function tileBox(iconKey, label, value, barNode, sub) {
    return el("div", { class: "tile cut" }, icon(iconKey),
      el("div", { class: "grow" }, el("div", { class: "tile-label", text: label }), el("div", { class: "tile-value", text: value }),
        barNode, sub ? el("div", { class: "tile-sub", text: sub }) : null));
  }

  function activityChart(days) {
    const max = Math.max(1, ...days.map((x) => x.xp));
    return el("div", { class: "my-chart", role: "img", "aria-label": "最近30日のXP" },
      days.map((x) => el("div", { class: "my-col", title: `${x.date}：${fmt(x.xp)} XP・メッセージ ${fmt(x.messages)}` },
        el("i", { style: `height:${Math.max(2, (x.xp / max) * 100)}%` }))));
  }

  function predictBox(d) {
    const p = d.predictions;
    const rate = p.total ? Math.round((p.correct / p.total) * 100) : 0;
    return [
      el("div", { class: "my-stats" },
        el("div", {}, el("small", { text: "的中率" }), el("b", { text: p.total ? `${rate}%` : "—" })),
        el("div", {}, el("small", { text: "予想した数" }), el("b", { text: fmt(p.total) })),
        el("div", {}, el("small", { text: "連続的中" }), el("b", { text: `${fmt(p.current_streak)}（最高 ${fmt(p.best_streak)}）` })),
        el("div", {}, el("small", { text: "FP収支" }), el("b", { text: `${p.profit > 0 ? "+" : ""}${fmt(p.profit)} FP` }))),
      d.active_picks.length ? el("div", { class: "list" }, d.active_picks.map((x) => el("div", { class: "list-row" }, icon("predict"),
        el("div", { class: "grow" }, el("b", { text: x.title }), el("small", { text: `予想: ${x.choice_name}${x.bet ? ` ・ ${fmt(x.bet)} FP` : ""}` })))))
        : el("p", { class: "muted small", text: "結果待ちの予想はありません。Discord の予想のパネルから参加できます。" }),
    ];
  }

  function openBio(current) {
    const input = el("input", { class: "input", value: current || "", maxlength: 60, placeholder: "例: Jett 使いです！" });
    const save = el("button", { class: "btn primary cut" }, icon("check"), "保存");
    const close = sheet("modal", "edit", "プロフィールの一言", [field("一言（60文字まで・空にすると消えます）", input)],
      [el("button", { class: "btn ghost cut", onclick: () => close() }, "閉じる"), save]);
    save.onclick = () => busy(save, async () => {
      await post("/me/bio", { bio: input.value.trim() || null });
      close();
      await reload();
      return { message: "一言を保存しました。" };
    });
  }

  // ---------- 実績 ----------
  async function achievementsPage() {
    const d = state.my || await load();
    const cats = d.categories;
    const cur = state.myAchCat || "all";
    const list = d.achievements.filter((a) => cur === "all" || (cur === "done" ? a.unlocked : a.category === cur));
    const done = d.achievements.filter((a) => a.unlocked).length;
    const chip = (key, label, count) => el("button", { class: `chip cut${cur === key ? " active" : ""}`, type: "button",
      onclick: () => { state.myAchCat = key; renderPage(); } }, label, el("span", { class: "count", text: count }));
    const rows = list.map((a) => {
      const cat = cats.find((c) => c.key === a.category);
      const ratio = a.goal ? Math.min(1, a.progress / a.goal) : 0;
      return el("div", { class: `my-ach${a.unlocked ? " done" : ""}`, style: `--cat:${cat?.color || "#888"}` },
        el("div", { class: "my-ach-head" },
          el("b", { text: a.name }),
          a.unlocked ? el("span", { class: "tag ok", text: `解除 ${fmtDate(a.unlocked_at)}` }) : el("span", { class: "tag", text: cat?.name || "" })),
        el("p", { text: a.description || "" }),
        a.unlocked ? null : el("div", { class: "my-ach-progress" }, bar(ratio, cat?.color), el("small", { class: "muted", text: `${fmt(a.progress)} / ${fmt(a.goal)}` })),
        el("small", { class: "muted", text: `報酬 +${fmt(a.reward_dp)} FP ・ +${fmt(a.reward_xp)} XP${a.reward_title ? ` ・ 称号「${a.reward_title}」` : ""}` }));
    });
    return [
      ...pageHead("ACHIEVEMENTS // 実績", "実績", el("div", { class: "muted", text: `${done} / ${d.achievements.length} 解除` })),
      bar(done / Math.max(1, d.achievements.length)),
      el("div", { class: "chips my-chips" }, chip("all", "すべて", d.achievements.length), chip("done", "解除済み", done),
        cats.map((c) => chip(c.key, c.name, d.achievements.filter((a) => a.category === c.key).length))),
      el("div", { class: "my-ach-grid" }, rows.length ? rows : el("div", { class: "empty", text: "ありません。" })),
    ];
  }

  // ---------- 着せ替え・ショップ（試着できるカード） ----------
  function previewBox() {
    const img = el("img", { class: "my-card", src: cardUrl(), alt: "プロフィールカード" });
    const label = el("div", { class: "muted small", text: "いまのカード" });
    const show = (kind, item) => {
      img.src = cardUrl(`&try_kind=${kind}&try_item=${item ? item.id : "none"}`);
      label.textContent = item ? `試着中: ${item.name}` : `試着中: ${kindName(kind)}をデフォルトに`;
    };
    const reset = () => { img.src = cardUrl(); label.textContent = "いまのカード"; };
    return { node: el("section", { class: "card cut my-preview" }, img, label), show, reset };
  }
  const kindName = (kind) => state.me.kinds?.[kind] || kind;

  function itemVisual(item) {
    if (item.kind === "color") return el("div", { class: "my-swatch", style: `background:${/^#[0-9a-fA-F]{6}$/.test(item.value || "") ? item.value : "#888"}` });
    if (item.kind === "title") return el("div", { class: "my-swatch title", text: item.value || item.name });
    if (item.has_thumb) return el("img", { class: "my-thumb", src: q(`/shop/items/${item.id}/thumb.png`), alt: "", loading: "lazy" });
    return el("div", { class: "my-swatch" }, icon(KIND_ICON[item.kind]));
  }

  async function itemsPage() {
    const inv = await get("/me/inventory");
    const pv = previewBox();
    const sections = KIND_ORDER.map((kind) => {
      const items = inv.items.filter((i) => i.kind === kind);
      const equippedId = inv.equipped[kind];
      const def = el("button", { class: `btn ${equippedId ? "ghost" : "primary"} cut sm`, disabled: !equippedId }, equippedId ? "デフォルトに戻す" : "デフォルトを使用中");
      def.onclick = () => busy(def, async () => { await post("/me/equip", { kind, item_id: null }); await renderPage(); return { message: "デフォルトに戻しました。" }; });
      const rows = items.map((it) => {
        const equip = el("button", { class: `btn ${it.equipped ? "ghost" : "primary"} cut sm`, disabled: it.equipped }, it.equipped ? "着用中" : "着ける");
        equip.onclick = () => busy(equip, async () => { await post("/me/equip", { kind, item_id: it.id }); await renderPage(); return { message: `「${it.name}」を着けました。` }; });
        const tryBtn = el("button", { class: "btn ghost cut sm", onclick: () => pv.show(kind, it) }, icon("eye"), "試着");
        return el("div", { class: `my-item${it.equipped ? " on" : ""}` }, itemVisual(it),
          el("div", { class: "grow" }, el("b", { text: it.name }), el("small", { class: "muted", text: it.description || `${fmtDate(it.acquired_at)} 入手` })),
          el("div", { class: "row-btns" }, tryBtn, equip));
      });
      return el("section", { class: "card cut" },
        el("div", { class: "card-head compact" }, icon(KIND_ICON[kind]), el("h2", { text: kindName(kind) }), el("span", { class: "spacer" }), def),
        el("div", { class: "list" }, rows.length ? rows : el("div", { class: "empty", text: "持っていません。ショップで買えます。" })));
    });
    return [
      ...pageHead("ITEMS // 着せ替え", "着せ替え", el("div", { class: "muted", text: `${fmt(inv.items.length)}個 持っています` })),
      el("div", { class: "my-split" }, pv.node, el("div", { class: "my-sections" }, sections)),
    ];
  }

  async function shopPage() {
    const shop = await get("/shop");
    const pv = previewBox();
    const kind = state.myShopKind || "all";
    const chip = (key, label) => el("button", { class: `chip cut${kind === key ? " active" : ""}`, type: "button",
      onclick: () => { state.myShopKind = key; renderPage(); } }, key === "all" ? null : icon(KIND_ICON[key]), label,
      el("span", { class: "count", text: shop.items.filter((i) => key === "all" || i.kind === key).length }));
    const items = shop.items.filter((i) => kind === "all" || i.kind === kind);
    const cards = items.map((it) => {
      const buy = el("button", { class: "btn primary cut sm", disabled: it.owned || shop.dp < it.price },
        it.owned ? "持っています" : shop.dp < it.price ? "FPが足りません" : `${fmt(it.price)} FPで買う`);
      buy.onclick = () => {
        if (!confirm(`「${it.name}」を ${fmt(it.price)} FP で買いますか？`)) return;
        busy(buy, async () => { const res = await post("/shop/buy", { item_id: it.id }); await load(); await renderPage(); return res; });
      };
      return el("div", { class: "my-shop-item cut" }, itemVisual(it),
        el("div", { class: "my-shop-body" },
          el("div", { class: "muted small my-kind" }, icon(KIND_ICON[it.kind]), kindName(it.kind)),
          el("b", { text: it.name }),
          it.description ? el("small", { class: "muted", text: it.description }) : null,
          el("div", { class: "row-btns" }, el("button", { class: "btn ghost cut sm", onclick: () => pv.show(it.kind, it) }, icon("eye"), "試着"), buy)));
    });
    return [
      ...pageHead("SHOP // ショップ", "ショップ", el("div", { class: "my-balance" }, icon("points"), `${fmt(shop.dp)} FP`)),
      el("div", { class: "chips my-chips" }, chip("all", "すべて"), KIND_ORDER.map((k) => chip(k, kindName(k)))),
      el("div", { class: "my-split" }, pv.node, el("div", { class: "my-shop-grid" }, cards.length ? cards : el("div", { class: "empty", text: "販売中の商品はありません。" }))),
      el("p", { class: "muted small", text: "FPはサーバー内だけのポイントです。お金では買えず、お金や景品とも交換できません。" }),
    ];
  }

  // ---------- ブラックジャック ----------
  const cardImg = (c) => el("img", { class: "bj-card", src: `/cards/${c || "back"}.png`, alt: c ? `${RANK[+c.slice(1)] || c.slice(1)}${SUIT[c[0]]}` : "伏せたカード" });

  async function blackjackPage() {
    const d = await get("/games/blackjack");
    const box = el("div");
    const draw = (data, note) => {
      const g = data.game, s = data.summary;
      const parts = [];
      if (!g || g.status === "finished") parts.push(betForm(data));
      if (g) parts.push(table(g, note));
      parts.push(el("div", { class: "my-stats bj-stats" },
        el("div", {}, el("small", { text: "手元" }), el("b", { text: `${fmt(data.balance)} FP` })),
        el("div", {}, el("small", { text: "遊んだ回数" }), el("b", { text: fmt(s.games) })),
        el("div", {}, el("small", { text: "勝った回数" }), el("b", { text: fmt(s.wins) })),
        el("div", {}, el("small", { text: "通算" }), el("b", { text: `${s.net > 0 ? "+" : ""}${fmt(s.net)} FP` }))));
      box.replaceChildren(...parts);
    };
    const act = (button, path, json) => busy(button, async () => {
      const res = await post(path, json);
      draw(res);
      return null;
    });
    function betForm(data) {
      const input = el("input", { class: "input", type: "number", min: data.limits.min, max: data.limits.max, value: data.game?.bet || 100 });
      const start = el("button", { class: "btn primary cut" }, icon("gamepad"), data.game ? "もう一度" : "ゲームを始める");
      start.onclick = () => act(start, "/games/blackjack/start", { bet: Number(input.value) });
      const presets = [10, 50, 100, 500, 1000].filter((v) => v >= data.limits.min && v <= data.limits.max)
        .map((v) => el("button", { class: "chip cut", type: "button", onclick: () => { input.value = v; } }, `${fmt(v)} FP`));
      return el("section", { class: "card cut bj-bet" },
        el("div", { class: "card-head compact" }, icon("points"), el("h2", { text: "ベット" }), el("span", { class: "muted small", text: `${fmt(data.limits.min)}〜${fmt(data.limits.max)} FP` })),
        el("div", { class: "chips" }, presets), el("div", { class: "row-btns" }, input, start));
    }
    function table(g, note) {
      const finished = g.status === "finished";
      const dScore = finished ? `${g.dealer.score}${g.dealer.blackjack ? "（ブラックジャック）" : ""}` : `${g.dealer.score} + ?`;
      const hands = g.hands.map((hd, i) => el("div", { class: `bj-hand${g.active === i && g.hands.length > 1 ? " active" : ""}` },
        el("div", { class: "bj-label" }, el("b", { text: g.hands.length > 1 ? `ハンド${i + 1}` : "あなた" }),
          el("span", { text: hd.status === "bust" ? "バースト" : hd.status === "blackjack" ? "ブラックジャック" : String(hd.score) }),
          el("small", { class: "muted", text: `BET ${fmt(hd.bet)} FP${hd.doubled ? "（ダブル）" : ""}${finished && hd.result && g.hands.length > 1 ? ` ・ ${RESULT[hd.result]}` : ""}` })),
        el("div", { class: "bj-cards" }, hd.cards.map(cardImg))));
      const buttons = [["hit", "ヒット", "primary"], ["stand", "スタンド", "primary"], ["double", "ダブルダウン", "ghost"], ["split", "スプリット", "ghost"]]
        .filter(([a]) => g.actions.includes(a)).map(([a, label, kind]) => {
          const b = el("button", { class: `btn ${kind} cut` }, label);
          b.onclick = () => act(b, "/games/blackjack/action", { game_id: g.id, action: a });
          return b;
        });
      let result = null;
      if (finished) {
        const net = g.result.net;
        const word = g.hands.length === 1 && g.hands[0].result === "blackjack" ? "ブラックジャック！" : net > 0 ? "勝ち" : net < 0 ? "負け" : "引き分け";
        result = el("div", { class: `bj-result ${net > 0 ? "win" : net < 0 ? "lose" : "push"}` }, el("b", { text: word }),
          el("span", { text: `${net > 0 ? "+" : ""}${fmt(net)} FP（払い戻し ${fmt(g.result.payout)} FP）` }));
      }
      return el("section", { class: "card cut bj-table" },
        note ? el("p", { class: "muted", text: note }) : null,
        el("div", { class: "bj-hand" }, el("div", { class: "bj-label" }, el("b", { text: "ディーラー" }), el("span", { text: dScore })),
          el("div", { class: "bj-cards" }, g.dealer.cards.map(cardImg))),
        ...hands, result, buttons.length ? el("div", { class: "row-btns bj-actions" }, buttons) : null);
    }
    draw(d, d.game && d.game.status === "playing" ? "進行中のゲームの続きです（Discord で始めたゲームも続きから遊べます）。" : "");
    return [
      ...pageHead("GAME // ブラックジャック", "ブラックジャック", el("div", { class: "muted", text: "合計を21に近づけて、ディーラーより大きければ勝ち" })),
      box,
    ];
  }

  // ---------- 履歴 ----------
  async function historyPage() {
    const d = await get("/me/history?days=30");
    return [
      ...pageHead("HISTORY // 履歴", "履歴", el("div", { class: "muted", text: "FPの記録と、これまでのできごと" })),
      el("div", { class: "grid" },
        h.panel("points", "FPの記録", el("div", { class: "list" }, d.ledger.length ? d.ledger.map((r) => el("div", { class: "list-row" },
          el("div", { class: "grow" }, el("b", { text: r.label }), el("small", { text: fmtTime(r.at) })),
          el("b", { class: r.amount >= 0 ? "my-plus" : "my-minus", text: `${r.amount >= 0 ? "+" : ""}${fmt(r.amount)} FP` })))
          : el("div", { class: "empty", text: "まだ記録がありません。" })),
          el("p", { class: "muted small", text: "チャット・リアクション・VCで少しずつ増えるFPは省いています。" })),
        h.panel("list", "できごと", el("div", { class: "list" }, d.events.length ? d.events.map((ev) => el("div", { class: "list-row" },
          icon({ achievement: "trophy", item: "bag", level: "levelup" }[ev.type] || "check"),
          el("div", { class: "grow" }, el("b", { text: ev.label }), el("small", { text: fmtTime(ev.at) }))))
          : el("div", { class: "empty", text: "まだありません。" })))),
    ];
  }

  const PAGES = { home: homePage, achievements: achievementsPage, items: itemsPage, shop: shopPage, blackjack: blackjackPage, history: historyPage };
  return {
    load,
    page: (tab) => (PAGES[tab] || homePage)(),
  };
}
