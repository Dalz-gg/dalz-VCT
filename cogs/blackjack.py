"""/blackjack — FPを賭けるブラックジャック。

ルール・ゲームの保存・FPの記録は economy/blackjack.py（ファンサイトのブラックジャックと共通）。
サイトで始めたゲームも、/blackjack を実行すると続きから遊べる。
"""
import discord
from discord import app_commands, ui
from discord.ext import commands, tasks

from economy import reply
from economy.blackjack import MAX_BET, MIN_BET, STALE_MINUTES, Blackjack, BlackjackError, card_text
from economy.emojis import e, set_emojis

COLOR_PLAYING = 0x1F2731
COLOR_WIN = 0xFF4655
COLOR_PUSH = 0xECE8E1
COLOR_LOSE = 0x59645E
RESULT_TEXT = {"win": "勝ち", "lose": "負け", "push": "引き分け", "blackjack": "ブラックジャック！"}

HELP_TEXT = (
    "## ブラックジャックの遊び方\n"
    "カードの合計を **21** に近づけて、ディーラーより大きければ勝ちです。21を超えると「バースト」で負けになります。\n\n"
    "### カードの数え方\n"
    "> **2〜10**：数字のまま\n"
    "> **J・Q・K**：10\n"
    "> **A**：1 か 11（有利なほうで自動で数えます）\n\n"
    "### ボタン\n"
    "- **ヒット**：1枚引く\n"
    "- **スタンド**：引かずに勝負する\n"
    "- **ダブルダウン**：最初の2枚のときだけ。同じ額を追加して、1枚だけ引いて勝負\n"
    "- **スプリット**：最初の2枚が同じ数字のとき。手を2つに分けて、それぞれで勝負（同じ額を追加）\n\n"
    "### 払い戻し\n"
    "- 勝ち：ベットの **2倍**\n"
    "- 最初の2枚で21（ブラックジャック）：ベットの **2.5倍**\n"
    "- 引き分け：ベットが戻ります\n"
    "- ディーラーは17以上になるまで引きます\n\n"
    f"ベットは {MIN_BET:,}〜{MAX_BET:,} FP。{STALE_MINUTES}分操作がないと、残りの手をスタンドして自動で精算します。\n"
    "VCT FAN のサイトのマイページからも遊べます（同じゲーム・同じFP）。"
)


def game_embed(game: dict, balance: int, note: str = "") -> discord.Embed:
    fp = e("points") or ""
    lines = []
    if note:
        lines += [note, ""]
    d = game["dealer"]
    d_score = f"{d['score']}" + ("（ブラックジャック）" if d["blackjack"] else "") if game["status"] == "finished" else f"{d['score']} + ?"
    lines += [f"### ディーラー　{d_score}", " ".join(card_text(c) for c in d["cards"]), ""]
    split = len(game["hands"]) > 1
    for i, h in enumerate(game["hands"]):
        name = f"ハンド{i + 1}" if split else "あなた"
        mark = "▶ " if game["active"] == i and split else ""
        score = "バースト" if h["status"] == "bust" else ("ブラックジャック" if h["status"] == "blackjack" else str(h["score"]))
        extra = "（ダブル）" if h["doubled"] else ""
        result = f"　**{RESULT_TEXT[h['result']]}**" if h["result"] and split else ""
        lines += [f"### {mark}{name}　{score}", f"{' '.join(card_text(c) for c in h['cards'])}　BET {h['bet']:,} FP{extra}{result}", ""]
    if game["status"] == "finished":
        r = game["result"]
        net = r["net"]
        overall = "勝ち" if net > 0 else "負け" if net < 0 else "引き分け"
        if not split and game["hands"][0]["result"] == "blackjack":
            overall = "ブラックジャック！"
        sign = f"+{net:,}" if net > 0 else f"{net:,}"
        lines += [f"# {overall}", f"**{sign}** {fp}FP（払い戻し {r['payout']:,} FP）"]
        color = COLOR_WIN if net > 0 else COLOR_PUSH if net == 0 else COLOR_LOSE
    else:
        color = COLOR_PLAYING
    embed = discord.Embed(description="\n".join(lines).strip(), color=color)
    embed.set_author(name="ブラックジャック")
    embed.set_footer(text=f"手元 {balance:,} FP" + ("" if game["status"] == "finished" else f"・{STALE_MINUTES}分操作しないと自動でスタンド"))
    return embed


class BlackjackView(ui.View):
    def __init__(self, owner_id: int, game: dict, balance: int):
        super().__init__(timeout=600)
        self.owner_id = owner_id
        self.game = game
        self.balance = balance
        self.message: discord.Message | None = None
        set_emojis(self, help_btn="list")
        self.refresh()

    def refresh(self):
        playing = self.game["status"] == "playing"
        actions = set(self.game["actions"])
        for btn, name in ((self.hit_btn, "hit"), (self.stand_btn, "stand"), (self.double_btn, "double"), (self.split_btn, "split")):
            btn.disabled = name not in actions
        if not playing:
            for btn in (self.hit_btn, self.stand_btn, self.double_btn, self.split_btn):
                self.remove_item(btn)
            self.again_btn.disabled = self.balance < self.game["bet"]
            self.again_btn.label = f"もう一度（{self.game['bet']:,} FP）"
        else:
            self.remove_item(self.again_btn)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await reply.error(interaction, "これはほかの人のゲームです。`/blackjack` で自分のゲームを始められます。")
            return False
        return True

    async def on_timeout(self):
        if self.message and self.game["status"] == "playing":
            for item in self.children:
                item.disabled = True
            try:
                embed = game_embed(self.game, self.balance, "続きは `/blackjack` で遊べます。")
                await self.message.edit(embed=embed, view=self)
            except discord.HTTPException:
                pass

    async def act(self, interaction: discord.Interaction, action: str):
        try:
            game = await Blackjack.act(interaction.guild.id, interaction.user.id, self.game["id"], action)
        except BlackjackError as err:
            return await reply.error(interaction, err.message)
        _, balance = await Blackjack.current(interaction.guild.id, interaction.user.id)
        view = BlackjackView(self.owner_id, game, balance)
        view.message = self.message
        self.stop()
        await interaction.response.edit_message(embed=game_embed(game, balance), view=view)
        if game["status"] == "finished":
            interaction.client.dispatch("economy_activity", interaction.user, interaction.channel, True)

    @ui.button(label="ヒット", style=discord.ButtonStyle.primary, row=0)
    async def hit_btn(self, interaction: discord.Interaction, button: ui.Button):
        await self.act(interaction, "hit")

    @ui.button(label="スタンド", style=discord.ButtonStyle.success, row=0)
    async def stand_btn(self, interaction: discord.Interaction, button: ui.Button):
        await self.act(interaction, "stand")

    @ui.button(label="ダブルダウン", style=discord.ButtonStyle.secondary, row=0)
    async def double_btn(self, interaction: discord.Interaction, button: ui.Button):
        await self.act(interaction, "double")

    @ui.button(label="スプリット", style=discord.ButtonStyle.secondary, row=0)
    async def split_btn(self, interaction: discord.Interaction, button: ui.Button):
        await self.act(interaction, "split")

    @ui.button(label="もう一度", style=discord.ButtonStyle.primary, row=1)
    async def again_btn(self, interaction: discord.Interaction, button: ui.Button):
        await start_game(interaction, self.game["bet"], edit=True)

    @ui.button(label="ルール", style=discord.ButtonStyle.secondary, row=1)
    async def help_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(HELP_TEXT, ephemeral=True)


BET_PRESETS = (10, 50, 100, 500, 1000)


class BetModal(ui.Modal, title="ベットするFP"):
    amount = ui.TextInput(label=f"{MIN_BET:,}〜{MAX_BET:,} FP", placeholder="100", max_length=7)

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.amount.value.replace(",", "").strip()
        if not raw.isdigit():
            return await reply.error(interaction, "数字で入力してください。")
        await start_game(interaction, int(raw))


class BetView(ui.View):
    """/blackjack をベットなしで実行したとき: 金額を選んで始める"""

    def __init__(self, owner_id: int, balance: int):
        super().__init__(timeout=120)
        self.owner_id = owner_id
        for amount in BET_PRESETS:
            if MIN_BET <= amount <= MAX_BET:
                btn = ui.Button(label=f"{amount:,} FP", style=discord.ButtonStyle.primary, disabled=balance < amount, row=0)
                btn.callback = self._make(amount)
                self.add_item(btn)
        other = ui.Button(label="金額を入力", style=discord.ButtonStyle.secondary, row=1)
        other.callback = self._custom
        self.add_item(other)
        rules = ui.Button(label="ルール", style=discord.ButtonStyle.secondary, row=1)
        rules.callback = self._rules
        self.add_item(rules)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await reply.error(interaction, "`/blackjack` で自分のゲームを始められます。")
            return False
        return True

    def _make(self, amount):
        async def cb(interaction: discord.Interaction):
            await start_game(interaction, amount, edit=True)
        return cb

    async def _custom(self, interaction: discord.Interaction):
        await interaction.response.send_modal(BetModal())

    async def _rules(self, interaction: discord.Interaction):
        await interaction.response.send_message(HELP_TEXT, ephemeral=True)


async def start_game(interaction: discord.Interaction, bet: int | None, edit: bool = False):
    gid, uid = interaction.guild.id, interaction.user.id
    current, balance = await Blackjack.current(gid, uid)
    note = ""
    if current:
        game, note = current, "進行中のゲームの続きです。"
    elif bet is None:
        embed = discord.Embed(
            description=f"## ブラックジャック\nベットするFPを選んでください。\n\n手元 **{balance:,}** FP・ベットは {MIN_BET:,}〜{MAX_BET:,} FP",
            color=COLOR_PLAYING)
        return await interaction.response.send_message(embed=embed, view=BetView(uid, balance))
    else:
        try:
            game = await Blackjack.start(gid, uid, bet, source="discord")
        except BlackjackError as err:
            msg = err.message + (f"（手元 {balance:,} FP）" if err.code == "insufficient_fp" else "")
            return await reply.error(interaction, msg)
        _, balance = await Blackjack.current(gid, uid)
    view = BlackjackView(uid, game, balance)
    if edit:
        await interaction.response.edit_message(embed=game_embed(game, balance, note), view=view)
        view.message = interaction.message
    else:
        await interaction.response.send_message(embed=game_embed(game, balance, note), view=view)
        view.message = await interaction.original_response()
    if game["status"] == "finished":
        interaction.client.dispatch("economy_activity", interaction.user, interaction.channel, True)


class BlackjackCog(commands.Cog, name="Blackjack"):
    def __init__(self, bot):
        self.bot = bot
        self.cleanup.start()

    def cog_unload(self):
        self.cleanup.cancel()

    @tasks.loop(minutes=5)
    async def cleanup(self):
        await Blackjack.close_stale()

    @cleanup.before_loop
    async def before_cleanup(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="blackjack", description="FPを賭けてブラックジャック（進行中のゲームがあれば続きから）")
    @app_commands.describe(bet=f"ベットするFP（{MIN_BET:,}〜{MAX_BET:,}）")
    @app_commands.guild_only()
    async def blackjack(self, interaction: discord.Interaction, bet: app_commands.Range[int, 1, 1_000_000] | None = None):
        await start_game(interaction, bet)


async def setup(bot):
    await bot.add_cog(BlackjackCog(bot))
