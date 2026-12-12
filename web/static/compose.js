// メッセージ作成（埋め込み / コンポーネントV2）
// 左で組み立てて、右でDiscordに近い見た目を確認し、チャンネルを選んで送る。送ったものは保存され、あとから書き換えられる。
// 利用者が入力した文字は必ず textContent で入れ、HTMLとして扱わない。

let ctx = null;  // app.js から受け取る部品（el, icon, api, busy, toast, state, channelSelect, pageHead）
const cs = { posts: [], post: null, name: "", doc: null, channelId: "", asUser: false, dirty: false };

const LIMITS = { components: 40, text: 4000, embedTotal: 6000 };
const BLOCKS = [
  ["text", "chat", "テキスト"], ["section", "image", "横並び（文字＋画像/ボタン）"], ["gallery", "image", "画像"],
  ["separator", "list", "区切り線・余白"], ["buttons", "link", "ボタン列"], ["select", "list", "メニュー"], ["container", "folder", "ボックス"],
];
const BLOCK_LABEL = Object.fromEntries(BLOCKS.map(([k, , l]) => [k, l]));
const STYLES = [["primary", "青"], ["secondary", "グレー"], ["success", "緑"], ["danger", "赤"]];

const uid = () => Math.random().toString(36).slice(2, 10).padEnd(8, "0");
const newButton = () => ({ id: uid(), label: "ボタン", action: "link", url: "https://", style: "primary", reply: "", role_id: "" });
const newEmbed = () => ({ color: "#FF4655", author: { name: "", url: "", icon: "" }, title: "", url: "", description: "", fields: [],
  image: "", thumbnail: "", footer: { text: "", icon: "" }, timestamp: false });
function newBlock(type) {
  const id = uid();
  switch (type) {
    case "text": return { type, id, content: "" };
    case "section": return { type, id, texts: [""], accessory: { kind: "image", url: "", description: "", spoiler: false } };
    case "gallery": return { type, id, items: [{ url: "", description: "", spoiler: false }] };
    case "separator": return { type, id, divider: true, spacing: "small" };
    case "buttons": return { type, id, buttons: [newButton()] };
    case "select": return { type, id, placeholder: "選んでください", options: [{ id: uid(), label: "選択肢1", description: "", action: "reply", reply: "", role_id: "" }] };
    default: return { type: "container", id, accent: "#FF4655", spoiler: false, blocks: [{ type: "text", id: uid(), content: "" }] };
  }
}
const newDoc = (mode) => mode === "embed"
  ? { mode, content: "", embeds: [newEmbed()], buttons: [] }
  : { mode, blocks: [{ type: "text", id: uid(), content: "" }] };

// ==========================================
// ページ
// ==========================================
export async function composePage(context) {
  ctx = context;
  const { el, api, state, pageHead } = ctx;
  const data = await api(`/api/guilds/${state.guildId}/posts`);
  cs.posts = data.posts;
  if (!cs.doc || cs.guildId !== state.guildId) {
    Object.assign(cs, { guildId: state.guildId, post: null, name: "", doc: newDoc("v2"), channelId: "", asUser: false, dirty: false });
  }
  const root = el("div", { class: "compose" });
  cs.root = root;
  paint();
  return [...pageHead("COMPOSE // メッセージ作成", state.data.guild.name), root];
}

// プレビューは常に見えるようにする: 広い画面では右側に貼り付いてスクロールしてもついてくる。
// 狭い画面では右下の「プレビュー」ボタンで、下から出るシートに表示する
function paint() {
  const { el, icon } = ctx;
  cs.preview = el("div", { class: "dc-preview" });
  cs.meter = el("div", { class: "meter" });
  const side = el("div", { class: "compose-side", id: "compose-preview" });
  const fab = el("button", { class: "preview-fab cut", type: "button", "aria-controls": "compose-preview", "aria-expanded": "false" },
    icon("eye"), "プレビュー");
  const closeBtn = el("button", { class: "close preview-close", type: "button", "aria-label": "プレビューを閉じる" }, icon("cross"));
  const setOpen = (open) => {
    side.classList.toggle("open", open);
    fab.setAttribute("aria-expanded", String(open));
    if (open) closeBtn.focus({ preventScroll: true });
    else if (document.activeElement && side.contains(document.activeElement)) fab.focus({ preventScroll: true });
  };
  fab.onclick = () => setOpen(!side.classList.contains("open"));
  closeBtn.onclick = () => setOpen(false);
  side.addEventListener("keydown", (e) => { if (e.key === "Escape" && side.classList.contains("open")) setOpen(false); });
  side.append(el("section", { class: "card cut sticky", "aria-label": "プレビュー" },
    el("div", { class: "card-head compact" }, icon("eye"), el("h2", { text: "プレビュー" }), el("span", { class: "live-dot", title: "入力するとすぐ反映されます" }, "LIVE"), closeBtn),
    cs.meter, cs.preview));
  cs.root.replaceChildren(
    postsCard(),
    el("div", { class: "compose-grid" },
      el("div", { class: "compose-edit" }, editorCard(), sendCard()),
      side),
    fab,
  );
  refresh();
}

// 入力のたびにプレビューと数だけ描き直す（入力欄は作り直さないのでカーソルが飛ばない）
function refresh() {
  cs.preview.replaceChildren(renderPreview(cs.doc));
  cs.meter.replaceChildren(...meterText(cs.doc));
}
function touch() { cs.dirty = true; refresh(); }

// ==========================================
// 保存したメッセージ
// ==========================================
function postsCard() {
  const { el, icon, api, busy, state } = ctx;
  const confirmLeave = () => !cs.dirty || confirm("保存していない変更があります。破棄しますか？");
  const start = (mode) => {
    if (!confirmLeave()) return;
    Object.assign(cs, { post: null, name: "", doc: newDoc(mode), dirty: false });
    paint();
  };
  const rows = cs.posts.map((p) => {
    const open = el("button", { class: "btn ghost sm cut" }, icon("edit"), "開く");
    open.onclick = () => {
      if (!confirmLeave()) return;
      busy(open, async () => {
        const res = await api(`/api/guilds/${state.guildId}/posts/${p.id}`);
        load(res.post);
      });
    };
    const copy = el("button", { class: "btn ghost sm cut", title: "コピーして新しく作る" }, icon("plus"), "コピー");
    copy.onclick = () => {
      if (!confirmLeave()) return;
      busy(copy, async () => {
        const res = await api(`/api/guilds/${state.guildId}/posts/${p.id}`);
        Object.assign(cs, { post: null, name: `${res.post.name}（コピー）`, doc: reid(res.post.doc), dirty: true });
        paint();
      });
    };
    const del = el("button", { class: "btn ghost sm cut", title: "削除" }, icon("trash"));
    del.onclick = () => {
      const withMessage = p.message_id && confirm("Discordに送ったメッセージも消しますか？\nOK: メッセージも消す / キャンセル: 保存したものだけ消す");
      if (!withMessage && !confirm(`「${p.name}」を削除しますか？`)) return;
      busy(del, async () => {
        const res = await api(`/api/guilds/${state.guildId}/posts/${p.id}${withMessage ? "?message=1" : ""}`, { method: "DELETE" });
        if (cs.post?.id === p.id) Object.assign(cs, { post: null, dirty: true });
        cs.posts = cs.posts.filter((x) => x.id !== p.id);
        paint();
        return res;
      });
    };
    const where = p.message_id
      ? el("a", { href: p.link, target: "_blank", rel: "noopener", text: `送信済み ${channelLabel(p.channel_id)}` })
      : el("span", { text: "下書き" });
    return el("div", { class: `list-row${cs.post?.id === p.id ? " current" : ""}` }, icon(p.mode === "embed" ? "board" : "folder"),
      el("div", { class: "grow" }, el("b", { text: p.name }), el("small", {}, p.mode === "embed" ? "埋め込み ・ " : "V2 ・ ", where)),
      open, copy, del);
  });
  return el("section", { class: "card cut" },
    el("div", { class: "card-head" }, ctx.icon("mail", "ico lg"),
      el("div", {}, el("h2", { text: "保存したメッセージ" }), el("p", { text: "ダッシュボードで作ったメッセージ。開いて直し、もう一度送ると同じメッセージが書き換わります。" }))),
    el("div", { class: "list posts" }, rows.length ? rows : el("div", { class: "empty", text: "まだありません。下で作って保存・送信できます。" })),
    el("div", { class: "actions" },
      el("button", { class: "btn ghost cut", onclick: () => start("embed") }, icon("plus"), "新しい埋め込み"),
      el("button", { class: "btn ghost cut", onclick: () => start("v2") }, icon("plus"), "新しいV2メッセージ")));
}

function load(post) {
  Object.assign(cs, { post, name: post.name, doc: post.doc, channelId: post.channel_id || cs.channelId, asUser: post.as_user, dirty: false });
  paint();
}

// コピーするときは部品のIDを振り直す（押したときの動きが元のメッセージと混ざらないように）
function reid(doc) {
  const copy = JSON.parse(JSON.stringify(doc));
  const walk = (x) => {
    if (Array.isArray(x)) return x.forEach(walk);
    if (x && typeof x === "object") {
      if (typeof x.id === "string") x.id = uid();
      Object.values(x).forEach(walk);
    }
  };
  walk(copy);
  return copy;
}

const channelLabel = (id) => {
  const ch = ctx.state.data.channels.find((c) => c.id === id);
  return ch ? `#${ch.name}` : "";
};

// ==========================================
// 送信
// ==========================================
function sendCard() {
  const { el, icon, api, busy, toast, state } = ctx;
  const select = ctx.channelSelect(cs.channelId, { textOnly: true });
  select.onchange = () => { cs.channelId = select.value; paintSendNote(); };
  const asUser = el("input", { type: "checkbox", checked: cs.asUser });
  asUser.onchange = () => { cs.asUser = asUser.checked; };
  const note = el("p", { class: "hint" });
  const paintSendNote = () => {
    const p = cs.post;
    note.textContent = p?.message_id && p.channel_id === select.value && p.mode === cs.doc.mode
      ? `${channelLabel(p.channel_id)} に送ったメッセージを書き換えます。`
      : p?.message_id ? "新しいメッセージとして送ります（前に送ったものはそのまま残ります）。" : "";
  };
  paintSendNote();

  const save = async () => {
    const body = { name: cs.name, doc: cs.doc };
    const res = cs.post
      ? await api(`/api/guilds/${state.guildId}/posts/${cs.post.id}`, { method: "PUT", json: body })
      : await api(`/api/guilds/${state.guildId}/posts`, { method: "POST", json: body });
    cs.post = res.post;
    cs.name = res.post.name;
    cs.dirty = false;
    const others = cs.posts.filter((p) => p.id !== res.post.id);
    cs.posts = [res.post, ...others];
    return res;
  };
  const saveBtn = el("button", { class: "btn ghost cut" }, icon("check"), "保存");
  saveBtn.onclick = () => busy(saveBtn, async () => { const r = await save(); paint(); return r; });
  const sendBtn = el("button", { class: "btn primary cut" }, icon("megaphone"), "送信");
  sendBtn.onclick = () => busy(sendBtn, async () => {
    if (!select.value) throw new Error("送るチャンネルを選んでください。");
    await save();
    const res = await api(`/api/guilds/${state.guildId}/posts/${cs.post.id}/send`, { method: "POST", json: { channel_id: select.value, as_user: cs.asUser } });
    cs.post = res.post;
    cs.posts = [res.post, ...cs.posts.filter((p) => p.id !== res.post.id)];
    paint();
    toast(res.message);
    return null;
  });
  const status = cs.post?.message_id
    ? el("div", { class: "status" }, el("span", { class: "dot on" }), "送信済み: ",
      el("a", { href: cs.post.link, target: "_blank", rel: "noopener", text: `${channelLabel(cs.post.channel_id)} のメッセージを開く` }))
    : el("div", { class: "status" }, el("span", { class: "dot" }), cs.post ? "下書き（まだ送っていません）" : "新しいメッセージ（まだ保存していません）");
  return el("section", { class: "card cut" },
    el("div", { class: "card-head compact" }, icon("megaphone"), el("h2", { text: "送信" })),
    status,
    el("label", { class: "field" }, el("span", { text: "送るチャンネル" }), select, note),
    el("label", { class: "switch" }, asUser, "自分の名前とアイコンで送る（Webhook）"),
    el("div", { class: "actions" }, saveBtn, sendBtn));
}

// ==========================================
// 編集
// ==========================================
function editorCard() {
  const { el, icon } = ctx;
  const name = el("input", { class: "input", value: cs.name, placeholder: "空なら本文の最初の行", maxlength: 50 });
  name.oninput = () => { cs.name = name.value; cs.dirty = true; };
  const segment = el("div", { class: "segment", role: "group" });
  for (const [mode, label] of [["embed", "埋め込み（Embed）"], ["v2", "コンポーネントV2"]]) {
    segment.append(el("button", { type: "button", class: cs.doc.mode === mode ? "active" : "", text: label, onclick: () => {
      if (cs.doc.mode === mode) return;
      if (!confirm("形式を変えると、いま作っている内容は消えます。よろしいですか？")) return;
      cs.doc = newDoc(mode);
      cs.dirty = true;
      paint();
    } }));
  }
  const body = cs.doc.mode === "embed" ? embedEditor(cs.doc) : blocksEditor(cs.doc.blocks, false);
  return el("section", { class: "card cut" },
    el("div", { class: "card-head compact" }, icon("edit"), el("h2", { text: "内容" })),
    el("label", { class: "field" }, el("span", { text: "管理用の名前" }), name),
    el("div", { class: "field" }, el("span", { text: "形式" }), segment),
    body);
}

// --- 小さな入力部品 ---
function text(obj, key, label, { area = false, max, rows = 3, placeholder = "" } = {}) {
  const { el } = ctx;
  const input = area
    ? el("textarea", { class: "input", rows, maxlength: max, placeholder })
    : el("input", { class: "input", maxlength: max, placeholder });
  input.value = obj[key] ?? "";
  input.oninput = () => { obj[key] = input.value; touch(); };
  return label ? el("label", { class: "field" }, el("span", { text: label }), input) : input;
}

function check(obj, key, label) {
  const { el } = ctx;
  const input = el("input", { type: "checkbox", checked: !!obj[key] });
  input.onchange = () => { obj[key] = input.checked; touch(); };
  return el("label", { class: "switch small" }, input, label);
}

function color(obj, key, label, { optional = false } = {}) {
  const { el } = ctx;
  const picker = el("input", { type: "color", class: "color", value: obj[key] || "#FF4655" });
  const hex = el("input", { class: "input", value: obj[key] || "", placeholder: optional ? "なし" : "#FF4655", maxlength: 7 });
  picker.oninput = () => { obj[key] = picker.value.toUpperCase(); hex.value = obj[key]; touch(); };
  hex.oninput = () => {
    const v = hex.value.trim();
    obj[key] = /^#?[0-9a-fA-F]{6}$/.test(v) ? `#${v.replace("#", "").toUpperCase()}` : (optional && !v ? null : obj[key]);
    if (obj[key]) picker.value = obj[key];
    touch();
  };
  return el("label", { class: "field" }, el("span", { text: label }), el("div", { class: "row tight" }, picker, hex));
}

// 画像: URL を入れるか、画像を上げる（上げた画像は送るときに添付される）
function image(obj, key, label) {
  const { el, icon, api, busy, state } = ctx;
  const input = el("input", { class: "input", placeholder: "https://... または「画像を上げる」" });
  input.value = obj[key] || "";
  input.oninput = () => { obj[key] = input.value.trim(); touch(); };
  const file = el("input", { type: "file", accept: "image/png,image/jpeg,image/gif,image/webp", class: "hidden" });
  const up = el("button", { type: "button", class: "btn ghost sm cut" }, icon("image"), "画像を上げる");
  up.onclick = () => file.click();
  file.onchange = () => {
    if (!file.files[0]) return;
    const fd = new FormData();
    fd.append("file", file.files[0]);
    busy(up, async () => {
      const res = await api(`/api/guilds/${state.guildId}/uploads`, { method: "POST", body: fd });
      obj[key] = res.ref;
      input.value = res.ref;
      touch();
      return { message: "画像を上げました。" };
    });
    file.value = "";
  };
  return el("label", { class: "field" }, el("span", { text: label }), el("div", { class: "row tight" }, input, up), file);
}

function selectInput(obj, key, options, label, onchange) {
  const { el } = ctx;
  const select = el("select", { class: "input" }, options.map(([v, t]) => el("option", { value: v, text: t, selected: obj[key] === v })));
  select.onchange = () => { obj[key] = select.value; touch(); onchange?.(); };
  return label ? el("label", { class: "field" }, el("span", { text: label }), select) : select;
}

function roleSelect(obj) {
  const roles = ctx.state.data.bot_settings.roles.map((r) => [r.id, `@${r.name}`]);
  return selectInput(obj, "role_id", [["", "ロールを選ぶ"], ...roles], "付け外しするロール");
}

// 並べ替え・削除ボタン（list の i 番目）
function tools(list, i, rerender, { min = 0 } = {}) {
  const { el, icon } = ctx;
  const move = (d) => {
    const j = i + d;
    if (j < 0 || j >= list.length) return;
    [list[i], list[j]] = [list[j], list[i]];
    cs.dirty = true;
    rerender();
  };
  return el("div", { class: "tools" },
    el("button", { type: "button", class: "icon-btn", title: "上へ", disabled: i === 0, onclick: () => move(-1) }, "▲"),
    el("button", { type: "button", class: "icon-btn", title: "下へ", disabled: i === list.length - 1, onclick: () => move(1) }, "▼"),
    el("button", { type: "button", class: "icon-btn", title: "削除", disabled: list.length <= min, onclick: () => {
      list.splice(i, 1);
      cs.dirty = true;
      rerender();
    } }, icon("trash")));
}

// 押したときの動き（リンク / 返事 / ロール）
function buttonEditor(b, list, i, rerender, { min = 0 } = {}) {
  const { el } = ctx;
  const box = el("div", { class: "sub-box" });
  const draw = () => {
    const actionOptions = [["link", "リンクを開く"], ["reply", "本人だけに返事を出す"], ["role", "ロールを付け外し"]];
    const parts = [
      el("div", { class: "sub-head" }, el("b", { text: `ボタン ${list ? i + 1 : ""}` }), list ? tools(list, i, rerender, { min }) : null),
      el("div", { class: "row tight" }, text(b, "label", "文字", { max: 80 }), selectInput(b, "action", actionOptions, "押したとき", draw)),
    ];
    if (b.action === "link") parts.push(text(b, "url", "リンク先URL", { placeholder: "https://" }));
    else {
      parts.push(selectInput(b, "style", STYLES, "色"));
      parts.push(b.action === "role" ? roleSelect(b) : text(b, "reply", "返事（押した人にだけ見えます）", { area: true, max: 2000, rows: 2 }));
    }
    box.replaceChildren(...parts);
  };
  draw();
  return box;
}

// ==========================================
// 埋め込み
// ==========================================
function embedEditor(doc) {
  const { el, icon } = ctx;
  const wrap = el("div");
  const draw = () => {
    const embeds = doc.embeds.map((e, i) => {
      const fields = el("div", { class: "list" }, e.fields.map((f, j) => el("div", { class: "sub-box" },
        el("div", { class: "sub-head" }, el("b", { text: `項目 ${j + 1}` }), tools(e.fields, j, draw)),
        text(f, "name", "項目名", { max: 256 }), text(f, "value", "内容", { area: true, max: 1024, rows: 2 }), check(f, "inline", "横に並べる"))));
      return el("details", { class: "block", open: i === doc.embeds.length - 1 || doc.embeds.length === 1 },
        el("summary", {}, el("span", { class: "block-title", text: `埋め込み ${i + 1}` }), tools(doc.embeds, i, draw, { min: 0 })),
        el("div", { class: "block-body" },
          color(e, "color", "左の線の色"),
          el("div", { class: "row tight" }, text(e.author, "name", "作者名", { max: 256 }), text(e.author, "url", "作者のリンク")),
          image(e.author, "icon", "作者アイコン"),
          text(e, "title", "タイトル", { max: 256 }), text(e, "url", "タイトルのリンク", { placeholder: "https://" }),
          text(e, "description", "本文（Markdownが使えます）", { area: true, max: 4096, rows: 6 }),
          el("div", { class: "field" }, el("span", { text: "項目（フィールド）" }), fields,
            el("button", { type: "button", class: "btn ghost sm cut", disabled: e.fields.length >= 25, onclick: () => {
              e.fields.push({ name: "", value: "", inline: false }); cs.dirty = true; draw();
            } }, icon("plus"), "項目を追加")),
          image(e, "image", "大きい画像（下）"), image(e, "thumbnail", "小さい画像（右上）"),
          el("div", { class: "row tight" }, text(e.footer, "text", "フッター", { max: 2048 }), check(e, "timestamp", "送った時刻を出す")),
          image(e.footer, "icon", "フッターアイコン")));
    });
    const buttons = doc.buttons.map((b, i) => buttonEditor(b, doc.buttons, i, draw));
    wrap.replaceChildren(
      text(doc, "content", "メッセージ本文（埋め込みの上に出る文字。空でもOK）", { area: true, max: 2000, rows: 3 }),
      ...embeds,
      el("div", { class: "add-row" }, el("button", { type: "button", class: "btn ghost sm cut", disabled: doc.embeds.length >= 10, onclick: () => {
        doc.embeds.push(newEmbed()); cs.dirty = true; draw();
      } }, icon("plus"), "埋め込みを追加")),
      el("div", { class: "field" }, el("span", { text: "ボタン（5個ずつ1列に並びます）" }), el("div", { class: "list" }, buttons),
        el("button", { type: "button", class: "btn ghost sm cut", disabled: doc.buttons.length >= 25, onclick: () => {
          doc.buttons.push(newButton()); cs.dirty = true; draw();
        } }, icon("plus"), "ボタンを追加")));
    refresh();
  };
  draw();
  return wrap;
}

// ==========================================
// コンポーネントV2
// ==========================================
function blocksEditor(blocks, inside) {
  const { el, icon } = ctx;
  const wrap = el("div", { class: inside ? "nested" : "" });
  const draw = () => {
    const items = blocks.map((b, i) => el("details", { class: `block t-${b.type}`, open: true },
      el("summary", {}, el("span", { class: "block-title", text: BLOCK_LABEL[b.type] }), tools(blocks, i, draw)),
      el("div", { class: "block-body" }, blockBody(b, draw))));
    const add = el("div", { class: "add-row" }, el("span", { class: "hint", text: inside ? "ボックスに追加:" : "追加:" }),
      BLOCKS.filter(([k]) => !(inside && k === "container")).map(([k, ico, label]) =>
        el("button", { type: "button", class: "btn ghost sm cut", onclick: () => { blocks.push(newBlock(k)); cs.dirty = true; draw(); } },
          icon(ico), label)));
    wrap.replaceChildren(...items, add);
    refresh();
  };
  draw();
  return wrap;
}

function blockBody(b, redraw) {
  const { el, icon } = ctx;
  switch (b.type) {
    case "text":
      return text(b, "content", "", { area: true, max: 4000, rows: 5, placeholder: "# 見出し\n本文。**太字** や [リンク](https://...) も使えます" });
    case "section": {
      const box = el("div");
      const draw = () => {
        const acc = b.accessory;
        const kinds = el("div", { class: "segment small" }, [["image", "右に画像"], ["button", "右にボタン"]].map(([k, label]) =>
          el("button", { type: "button", class: acc.kind === k ? "active" : "", text: label, onclick: () => {
            b.accessory = k === "image" ? { kind: "image", url: "", description: "", spoiler: false } : { kind: "button", ...newButton() };
            cs.dirty = true; draw(); refresh();
          } })));
        box.replaceChildren(
          ...b.texts.map((_, j) => el("div", { class: "sub-box" },
            el("div", { class: "sub-head" }, el("b", { text: `テキスト ${j + 1}` }), tools(b.texts, j, draw, { min: 1 })),
            text(b.texts, j, "", { area: true, max: 4000, rows: 3 }))),
          el("button", { type: "button", class: "btn ghost sm cut", disabled: b.texts.length >= 3, onclick: () => {
            b.texts.push(""); cs.dirty = true; draw();
          } }, icon("plus"), "テキストを追加（3つまで）"),
          el("div", { class: "field" }, el("span", { text: "右側" }), kinds),
          acc.kind === "image"
            ? el("div", {}, image(acc, "url", "画像（小さく右に出ます）"), text(acc, "description", "画像の説明（代替テキスト）", { max: 1024 }), check(acc, "spoiler", "ネタバレ（ぼかす）"))
            : buttonEditor(acc, null, 0, draw));
      };
      draw();
      return box;
    }
    case "gallery": {
      const box = el("div");
      const draw = () => {
        box.replaceChildren(
          ...b.items.map((it, j) => el("div", { class: "sub-box" },
            el("div", { class: "sub-head" }, el("b", { text: `画像 ${j + 1}` }), tools(b.items, j, draw, { min: 1 })),
            image(it, "url", ""), text(it, "description", "説明（代替テキスト）", { max: 1024 }), check(it, "spoiler", "ネタバレ（ぼかす）"))),
          el("button", { type: "button", class: "btn ghost sm cut", disabled: b.items.length >= 10, onclick: () => {
            b.items.push({ url: "", description: "", spoiler: false }); cs.dirty = true; draw(); refresh();
          } }, icon("plus"), "画像を追加（10枚まで）"));
      };
      draw();
      return box;
    }
    case "separator":
      return el("div", { class: "row tight" }, check(b, "divider", "線を表示する"),
        selectInput(b, "spacing", [["small", "余白: 小"], ["large", "余白: 大"]]));
    case "buttons": {
      const box = el("div");
      const draw = () => {
        box.replaceChildren(...b.buttons.map((x, j) => buttonEditor(x, b.buttons, j, draw, { min: 1 })),
          el("button", { type: "button", class: "btn ghost sm cut", disabled: b.buttons.length >= 5, onclick: () => {
            b.buttons.push(newButton()); cs.dirty = true; draw(); refresh();
          } }, icon("plus"), "ボタンを追加（5個まで）"));
        refresh();
      };
      draw();
      return box;
    }
    case "select": {
      const box = el("div");
      const draw = () => {
        box.replaceChildren(text(b, "placeholder", "選ぶ前に出る案内", { max: 150 }),
          ...b.options.map((o, j) => {
            const sub = el("div", { class: "sub-box" });
            const drawOpt = () => sub.replaceChildren(
              el("div", { class: "sub-head" }, el("b", { text: `選択肢 ${j + 1}` }), tools(b.options, j, draw, { min: 1 })),
              el("div", { class: "row tight" }, text(o, "label", "名前", { max: 100 }), text(o, "description", "説明（任意）", { max: 100 })),
              selectInput(o, "action", [["reply", "本人だけに返事を出す"], ["role", "ロールを付け外し"]], "選んだとき", drawOpt),
              o.action === "role" ? roleSelect(o) : text(o, "reply", "返事", { area: true, max: 2000, rows: 2 }));
            drawOpt();
            return sub;
          }),
          el("button", { type: "button", class: "btn ghost sm cut", disabled: b.options.length >= 25, onclick: () => {
            b.options.push({ id: uid(), label: `選択肢${b.options.length + 1}`, description: "", action: "reply", reply: "", role_id: "" });
            cs.dirty = true; draw(); refresh();
          } }, icon("plus"), "選択肢を追加"));
      };
      draw();
      return box;
    }
    default:
      return el("div", {},
        el("div", { class: "row tight" }, color(b, "accent", "左の線の色（空ならなし）", { optional: true }), check(b, "spoiler", "中身をぼかす")),
        blocksEditor(b.blocks, true));
  }
}

// ==========================================
// 数（Discordの上限）
// ==========================================
function v2Counts(blocks) {
  let count = 0, chars = 0;
  for (const b of blocks) {
    count += 1;
    if (b.type === "text") chars += b.content.length;
    else if (b.type === "section") { count += b.texts.length + 1; chars += b.texts.join("").length; }
    else if (b.type === "buttons") count += b.buttons.length;
    else if (b.type === "select") count += 1;
    else if (b.type === "container") { const [c, t] = v2Counts(b.blocks); count += c; chars += t; }
  }
  return [count, chars];
}

function meterText(doc) {
  const { el } = ctx;
  const item = (label, n, max) => el("span", { class: n > max ? "over" : "" }, `${label} ${n} / ${max}`);
  if (doc.mode === "embed") {
    const total = doc.embeds.reduce((s, e) => s + e.title.length + e.description.length + e.author.name.length + e.footer.text.length
      + e.fields.reduce((t, f) => t + f.name.length + f.value.length, 0), 0);
    return [item("埋め込みの文字", total, LIMITS.embedTotal), item("本文", doc.content.length, 2000), item("ボタン", doc.buttons.length, 25)];
  }
  const [count, chars] = v2Counts(doc.blocks);
  return [item("部品", count, LIMITS.components), item("文字", chars, LIMITS.text)];
}

// ==========================================
// プレビュー（Discordの見た目に近づけたもの）
// ==========================================
const mediaUrl = (url) => {
  const m = /^upload:(.+)$/.exec(url || "");
  return m ? `/api/guilds/${ctx.state.guildId}/uploads/${m[1]}` : url;
};

function renderPreview(doc) {
  const { el, state } = ctx;
  const me = state.me.user;
  const guild = state.me.guilds.find((g) => g.id === state.guildId);
  const name = cs.asUser ? me.name : state.me.brand;
  const avatar = cs.asUser ? me.avatar : (guild?.icon || "/icons/board.png");
  const body = el("div", { class: "dc-body" });
  if (doc.mode === "embed") {
    if (doc.content) body.append(md(doc.content));
    for (const e of doc.embeds) body.append(embedPreview(e));
    if (doc.buttons.length) {
      for (let i = 0; i < doc.buttons.length; i += 5) body.append(el("div", { class: "dc-row" }, doc.buttons.slice(i, i + 5).map(buttonPreview)));
    }
  } else {
    for (const b of doc.blocks) body.append(blockPreview(b));
  }
  return el("div", { class: "dc-msg" },
    el("img", { class: "dc-avatar", src: avatar, alt: "" }),
    el("div", { class: "dc-main" },
      el("div", { class: "dc-head" }, el("b", { text: name }), cs.asUser ? null : el("span", { class: "dc-app", text: "アプリ" }),
        el("span", { class: "dc-time", text: "今日" })),
      body));
}

function embedPreview(e) {
  const { el } = ctx;
  const box = el("div", { class: "dc-embed", style: `border-left-color:${e.color || "#1e1f22"}` });
  const main = el("div", { class: "dc-embed-main" });
  if (e.author.name) {
    main.append(el("div", { class: "dc-author" }, e.author.icon ? el("img", { src: mediaUrl(e.author.icon), alt: "" }) : null,
      e.author.url ? el("a", { href: e.author.url, target: "_blank", rel: "noopener", text: e.author.name }) : e.author.name));
  }
  if (e.title) main.append(el("div", { class: "dc-title" }, e.url ? el("a", { href: e.url, target: "_blank", rel: "noopener", text: e.title }) : e.title));
  if (e.description) main.append(el("div", { class: "dc-desc" }, md(e.description)));
  if (e.fields.length) {
    const fields = el("div", { class: "dc-fields" });
    for (const f of e.fields) {
      if (!f.name && !f.value) continue;
      fields.append(el("div", { class: `dc-field${f.inline ? " inline" : ""}` }, el("b", { text: f.name }), el("div", {}, md(f.value))));
    }
    main.append(fields);
  }
  if (e.image) main.append(el("img", { class: "dc-image", src: mediaUrl(e.image), alt: "" }));
  if (e.footer.text || e.timestamp) {
    main.append(el("div", { class: "dc-footer" }, e.footer.icon ? el("img", { src: mediaUrl(e.footer.icon), alt: "" }) : null,
      [e.footer.text, e.timestamp ? "今日" : ""].filter(Boolean).join(" ・ ")));
  }
  box.append(main);
  if (e.thumbnail) box.append(el("img", { class: "dc-thumb", src: mediaUrl(e.thumbnail), alt: "" }));
  return box;
}

function buttonPreview(b) {
  const { el } = ctx;
  const style = b.action === "link" ? "link" : b.style;
  return el("span", { class: `dc-btn ${style}` }, b.label || " ", b.action === "link" ? el("span", { class: "dc-ext", text: "↗" }) : null);
}

function blockPreview(b) {
  const { el } = ctx;
  switch (b.type) {
    case "text": return el("div", { class: "dc-text" }, md(b.content));
    case "section": {
      const acc = b.accessory;
      return el("div", { class: "dc-section" }, el("div", { class: "grow" }, b.texts.map((t) => el("div", { class: "dc-text" }, md(t)))),
        acc.kind === "image"
          ? (acc.url ? el("img", { class: `dc-thumb${acc.spoiler ? " spoiler" : ""}`, src: mediaUrl(acc.url), alt: "" }) : el("div", { class: "dc-thumb empty" }))
          : buttonPreview(acc));
    }
    case "gallery": {
      const items = b.items.filter((i) => i.url);
      return el("div", { class: `dc-gallery n${Math.min(items.length, 4)}` },
        items.map((i) => el("img", { class: i.spoiler ? "spoiler" : "", src: mediaUrl(i.url), alt: "" })));
    }
    case "separator": return el("div", { class: `dc-sep ${b.spacing}${b.divider ? " line" : ""}` });
    case "buttons": return el("div", { class: "dc-row" }, b.buttons.map(buttonPreview));
    case "select": return el("div", { class: "dc-select" }, el("span", { text: b.placeholder || "選んでください" }), el("span", { text: "▾" }));
    default:
      return el("div", { class: `dc-container${b.spoiler ? " spoiler" : ""}`, style: b.accent ? `border-left:4px solid ${b.accent}` : "" },
        b.blocks.map(blockPreview));
  }
}

// --- かんたんな Markdown（Discordで使う範囲）。必ず DOM を組み立てて入れる ---
function md(src) {
  const { el } = ctx;
  const frag = document.createDocumentFragment();
  const lines = (src || "").split("\n");
  let code = null;
  for (const line of lines) {
    if (/^```/.test(line)) {
      if (code) { frag.append(el("pre", { class: "dc-code", text: code.join("\n") })); code = null; }
      else code = [];
      continue;
    }
    if (code) { code.push(line); continue; }
    let m;
    if ((m = /^(#{1,3}) (.+)$/.exec(line))) frag.append(el(`h${m[1].length + 2}`, { class: "dc-h" }, inline(m[2])));
    else if ((m = /^-# (.+)$/.exec(line))) frag.append(el("div", { class: "dc-subtext" }, inline(m[1])));
    else if ((m = /^>>? ?(.*)$/.exec(line))) frag.append(el("div", { class: "dc-quote" }, inline(m[1])));
    else if ((m = /^\s*[-*] (.+)$/.exec(line))) frag.append(el("div", { class: "dc-li" }, inline(m[1])));
    else frag.append(el("div", { class: "dc-line" }, line ? inline(line) : " "));
  }
  if (code) frag.append(el("pre", { class: "dc-code", text: code.join("\n") }));
  return frag;
}

const INLINE = [
  [/\*\*(.+?)\*\*/, "b"], [/__(.+?)__/, "u"], [/\*(.+?)\*/, "i"], [/_(.+?)_/, "i"], [/~~(.+?)~~/, "s"],
  [/\|\|(.+?)\|\|/, "spoiler"], [/`([^`]+)`/, "code"], [/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/, "link"],
  [/<@&(\d+)>/, "role"], [/<#(\d+)>/, "channel"], [/<@!?(\d+)>/, "user"], [/(https?:\/\/[^\s<]+)/, "url"],
];

function inline(textValue) {
  const { el, state } = ctx;
  const out = [];
  let rest = textValue;
  while (rest) {
    let best = null;
    for (const [re, kind] of INLINE) {
      const m = re.exec(rest);
      if (m && (!best || m.index < best.m.index)) best = { m, kind };
    }
    if (!best) { out.push(rest); break; }
    const { m, kind } = best;
    if (m.index) out.push(rest.slice(0, m.index));
    if (kind === "link") out.push(el("a", { href: m[2], target: "_blank", rel: "noopener" }, inline(m[1])));
    else if (kind === "url") out.push(el("a", { href: m[1], target: "_blank", rel: "noopener", text: m[1] }));
    else if (kind === "code") out.push(el("code", { text: m[1] }));
    else if (kind === "spoiler") out.push(el("span", { class: "dc-spoiler" }, inline(m[1])));
    else if (kind === "role") {
      const role = state.data.bot_settings.roles.find((r) => r.id === m[1]);
      out.push(el("span", { class: "dc-mention", text: `@${role ? role.name : "ロール"}` }));
    } else if (kind === "channel") {
      const ch = state.data.channels.find((c) => c.id === m[1]);
      out.push(el("span", { class: "dc-mention", text: `#${ch ? ch.name : "チャンネル"}` }));
    } else if (kind === "user") out.push(el("span", { class: "dc-mention", text: "@メンバー" }));
    else out.push(el(kind, {}, inline(m[1])));
    rest = rest.slice(m.index + m[0].length);
  }
  return out;
}
