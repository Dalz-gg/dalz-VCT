"""コマンドチャンネルにピン止めするコマンド一覧のパネル。

パネルには種類ごとのボタンだけを置いて短くしておき、押すとその種類のコマンドが「自分だけに見える」
メッセージで出てくる。そこでコマンドのボタンを押すと、スラッシュコマンドを打ったのと同じ処理がすぐ動く。
ボタンは custom_id（"cmdg:..."）で見分けて on_interaction で受けるので、BOTを再起動しても押せる。
送る View はボタンを並べるためだけのもので、すぐ期限切れにして discord.py に溜まらないようにしている。
"""
import discord
from discord import app_commands
from discord.ext import commands

from economy.emojis import e, pe
from economy.sticky import sticky_panel

PREFIX = "cmdg"
VIEW_TIMEOUT = 60  # 押されたときの処理は on_interaction がするので、View は短くてよい

# (見出し, 見出しの絵文字, [(コマンド名, 絵文字, 説明), ...]) — 上から順に表示
SECTIONS = [
    ("プロフィール・レベル", "intro", [
        ("profile", "intro", "プロフィールカードを表示"),
        ("profile_bio", "edit", "カードに表示する一言を設定"),
        ("intro", "chat", "自己紹介を書いてカードを投稿"),
        ("daily", "calendar", "デイリー報酬を受け取る"),
        ("ranking", "chart", "様々なランキングを表示"),
    ]),
    ("実績・ショップ", "trophy", [
        ("achievement", "trophy", "クエストボードで実績を確認"),
        ("shop", "cart", "FPで背景・フォント・称号・カラーを購入"),
        ("customize", "palette", "持っているアイテムでカードを着せ替え"),
    ]),
    ("試合予想", "predict", [
        ("predict list", "list", "受付中の試合予想を表示"),
        ("predict me", "predict", "予想の成績（的中率・連続的中）"),
        ("predict ranking", "chart", "予想の的中率ランキング"),
    ]),
    ("VALORANT", "crosshair", [
        ("valo-rank", "shield", "VALORANTのランクを表示"),
        ("valo-status", "clock", "直近の試合履歴を表示"),
    ]),
]


def all_commands() -> list[str]:
    return [name for _, _, cmds in SECTIONS for name, _, _ in cmds]


def build_panel_text() -> str:
    return "\n".join([
        f"## {e('command')}コマンド一覧",
        "-# 種類のボタンを押すと、あなただけに見えるコマンドのリストが出ます。そこでコマンドを押すとすぐ実行できます。",
    ])


def panel_view() -> discord.ui.View:
    view = discord.ui.View(timeout=VIEW_TIMEOUT)
    for i, (title, icon, _) in enumerate(SECTIONS):
        view.add_item(discord.ui.Button(label=title, emoji=pe(icon), style=discord.ButtonStyle.secondary, custom_id=f"{PREFIX}:sec:{i}"))
    return view


@sticky_panel("command_guide", "コマンド一覧")
async def build_panel(bot, channel):
    return {"content": build_panel_text(), "view": panel_view(), "allowed_mentions": discord.AllowedMentions.none()}


def find_command(bot: commands.Bot, name: str):
    """"predict me" のようなサブコマンドも含めて、登録されているコマンドを探す"""
    root, *rest = name.split()
    cmd = bot.tree.get_command(root)
    for part in rest:
        cmd = cmd.get_command(part) if isinstance(cmd, app_commands.Group) else None
    return cmd if isinstance(cmd, app_commands.Command) else None


async def run_command(cmd: app_commands.Command, interaction: discord.Interaction, **kwargs):
    """スラッシュコマンドを打ったときと同じ処理を、ボタンの interaction で動かす"""
    if cmd.binding is not None:
        await cmd.callback(cmd.binding, interaction, **kwargs)
    else:
        await cmd.callback(interaction, **kwargs)


class BioModal(discord.ui.Modal, title="カードに表示する一言"):
    text = discord.ui.TextInput(label="一言（60文字まで・空欄で削除）", max_length=60, required=False)

    def __init__(self, cmd: app_commands.Command):
        super().__init__()
        self.cmd = cmd

    async def on_submit(self, interaction: discord.Interaction):
        await run_command(self.cmd, interaction, text=self.text.value or None)


class CommandGuideCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # --- ボタン ---
    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        if interaction.type != discord.InteractionType.component:
            return
        data = interaction.data or {}
        parts = str(data.get("custom_id", "")).split(":", 2)
        if len(parts) != 3 or parts[0] != PREFIX:
            return
        try:
            if parts[1] == "sec":
                await self.show_section(interaction, parts[2])
            elif parts[1] == "run":
                await self.run(interaction, parts[2].replace(".", " "))
            elif parts[1] == "rank":
                await self.run_ranking(interaction, (data.get("values") or [None])[0])
        except Exception as err:  # コマンド側のエラーでボタンが「失敗しました」だけにならないようにする
            print(f"[command_guide] {parts}: {err!r}")
            if not interaction.response.is_done():
                await interaction.response.send_message(f"{e('alert')}実行できませんでした。スラッシュコマンドから試してください。", ephemeral=True)

    async def show_section(self, interaction: discord.Interaction, index: str):
        if not index.isdigit() or int(index) >= len(SECTIONS):
            return await interaction.response.send_message(f"{e('alert')}このボタンは使えなくなりました。", ephemeral=True)
        title, icon, cmds = SECTIONS[int(index)]
        lines = [f"### {e(icon)}{title}", "-# ボタンを押すとすぐ実行されます。"]
        view = discord.ui.View(timeout=VIEW_TIMEOUT)
        for name, cicon, desc in cmds:
            if not find_command(self.bot, name):
                continue
            lines.append(f"{e(cicon)}**/{name}** — {desc}")
            view.add_item(discord.ui.Button(label=f"/{name}", emoji=pe(cicon), style=discord.ButtonStyle.secondary,
                                            custom_id=f"{PREFIX}:run:{name.replace(' ', '.')}"))
        if not view.children:
            return await interaction.response.send_message(f"{e('alert')}使えるコマンドがありません。", ephemeral=True)
        await interaction.response.send_message("\n".join(lines), view=view, ephemeral=True)

    async def run(self, interaction: discord.Interaction, name: str):
        cmd = find_command(self.bot, name) if name in all_commands() else None
        if not cmd:
            return await interaction.response.send_message(f"{e('alert')}このコマンドは使えなくなりました。", ephemeral=True)
        if name == "profile_bio":  # 入力が要るので入力欄を出す（何も入れずに実行すると一言が消えてしまう）
            return await interaction.response.send_modal(BioModal(cmd))
        if name == "ranking":  # 項目を選んでもらう
            return await interaction.response.send_message(f"{e('chart')}どのランキングを表示しますか？", view=self.ranking_view(cmd), ephemeral=True)
        await run_command(cmd, interaction)

    def ranking_view(self, cmd: app_commands.Command) -> discord.ui.View:
        param = cmd.get_parameter("category")
        options = [discord.SelectOption(label=c.name, value=str(c.value)) for c in (param.choices if param else [])]
        view = discord.ui.View(timeout=VIEW_TIMEOUT)
        view.add_item(discord.ui.Select(placeholder="ランキングの項目を選ぶ", options=options, custom_id=f"{PREFIX}:rank:x"))
        return view

    async def run_ranking(self, interaction: discord.Interaction, value):
        cmd = find_command(self.bot, "ranking")
        param = cmd.get_parameter("category") if cmd else None
        choice = next((c for c in (param.choices if param else []) if str(c.value) == value), None)
        if not choice:
            return await interaction.response.send_message(f"{e('alert')}このメニューは使えなくなりました。", ephemeral=True)
        await run_command(cmd, interaction, category=choice)

    # --- 設置 ---
    @app_commands.command(name="command_guide", description="[管理者] コマンド一覧のパネルをこのチャンネルに設置します")
    @app_commands.describe(pin="ピン止めする（新しいメッセージが来ても常に一番下に表示し直す）")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def command_guide(self, interaction: discord.Interaction, pin: bool = True):
        await interaction.response.defer(ephemeral=True)
        missing = [name for name in all_commands() if not find_command(self.bot, name)]

        sticky = self.bot.get_cog("StickyCog")
        try:
            if pin and sticky:
                await sticky.pin(interaction.channel, "command_guide")
            else:
                await interaction.channel.send(**await build_panel(self.bot, interaction.channel))
        except discord.HTTPException as err:
            return await interaction.followup.send(f"{e('alert')}設置できませんでした（{err.text or err.status}）。BOTの権限を確認してください。", ephemeral=True)
        result = f"{e('check')}コマンド一覧を{'ピン止め' if pin and sticky else '設置'}しました。"
        if missing:
            result += f"\n{e('alert')}次のコマンドは見つからなかったため、一覧に出ません: " + ", ".join(f"/{m}" for m in missing)
        await interaction.followup.send(result, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(CommandGuideCog(bot))
