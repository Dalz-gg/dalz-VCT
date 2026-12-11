"""運営専用: メンバーデータ（XP・DP・統計・実績・アイテム）の確認・編集・リセット"""
import datetime

import discord
from discord import app_commands
from discord.ext import commands

from economy import config
from economy.achievements import ACHIEVEMENT_MAP, ACHIEVEMENTS
from economy.db import RESET_PARTS, EconomyDB, calculate_level_from_xp
from economy.emojis import e, pe
from economy import member_admin
from economy.member_admin import FIELDS, apply_reset, apply_set, field_value

P = config.POINT_EMOJI
JST = datetime.timezone(datetime.timedelta(hours=9))


def is_admin(user) -> bool:
    return isinstance(user, discord.Member) and user.guild_permissions.administrator


async def member_embed(member: discord.Member) -> discord.Embed:
    stats = await EconomyDB.get_member(member.guild.id, member.id)
    unlocked = [a for a in await EconomyDB.get_unlocked(member.guild.id, member.id) if a in ACHIEVEMENT_MAP]
    owned = await EconomyDB.owned_item_ids(member.guild.id, member.id)
    equipped = []
    for kind, column in (("背景", "bg_item_id"), ("フォント", "font_item_id"), ("称号", "title_item_id"), ("カラー", "color_item_id")):
        item = await EconomyDB.get_item(member.guild.id, stats[column])
        equipped.append(f"{kind}: {item['name'] if item else 'デフォルト'}")
    last_daily = "なし"
    if stats["last_daily_at"]:
        last_daily = datetime.datetime.fromisoformat(stats["last_daily_at"]).astimezone(JST).strftime("%Y/%m/%d %H:%M")

    embed = discord.Embed(title=f"{e('folder')}{member.display_name} のデータ", color=0x5865F2)
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name="レベル", value=f"Lv.{calculate_level_from_xp(stats['xp'])}（{stats['xp']:,} XP）", inline=True)
    embed.add_field(name="DP", value=f"{stats['dp']:,} {P}\n財布: {'作成済み' if stats['wallet'] else '未作成'}", inline=True)
    embed.add_field(name="実績", value=f"{len(unlocked)} / {len(ACHIEVEMENTS)}", inline=True)
    embed.add_field(name="統計", value=f"メッセージ {stats['messages']:,}\nリアクション {stats['reactions']:,}\nVC {stats['vc_seconds'] // 3600}時間{stats['vc_seconds'] % 3600 // 60}分", inline=True)
    embed.add_field(name="デイリー", value=f"受取 {stats['daily_total']}回\n連続 {stats['daily_streak']}日（最長 {stats['best_streak']}日）\n最終 {last_daily}", inline=True)
    embed.add_field(name=f"アイテム（{len(owned)}個）", value="\n".join(equipped), inline=True)
    embed.add_field(name="一言", value=stats["bio"] or "未設定", inline=False)
    embed.set_footer(text=f"ユーザーID: {member.id}")
    return embed


def format_log(rows) -> str:
    if not rows:
        return "操作ログはまだありません。"
    lines = []
    for r in rows:
        at = datetime.datetime.fromisoformat(r["created_at"]).astimezone(JST).strftime("%m/%d %H:%M")
        target = f" → <@{r['target_id']}>" if r["target_id"] else " → サーバー全体"
        lines.append(f"`{at}` <@{r['admin_id']}>{target}\n　**{r['action']}** {r['detail'] or ''}")
    return "\n".join(lines)[:4000]


# ==========================================
# 確認ダイアログ
# ==========================================
class ConfirmView(discord.ui.View):
    def __init__(self, admin_id: int, on_confirm, confirm_label="実行する"):
        super().__init__(timeout=60)
        self.admin_id = admin_id
        self.on_confirm = on_confirm
        self.children[0].label = confirm_label
        self.confirm.emoji = pe("alert")
        self.cancel.emoji = pe("back")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.admin_id:
            await interaction.response.send_message(f"{e('cross')}操作した運営のみ押せます。", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="実行する", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await self.on_confirm(interaction)

    @discord.ui.button(label="キャンセル", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content=f"{e('back')}キャンセルしました。", embed=None, view=None)


class TypeToConfirmModal(discord.ui.Modal, title="サーバー全体のリセット"):
    answer = discord.ui.TextInput(label="確認のため「リセット」と入力してください", max_length=10)

    def __init__(self, on_confirm):
        super().__init__()
        self.on_confirm = on_confirm

    async def on_submit(self, interaction: discord.Interaction):
        if self.answer.value.strip() != "リセット":
            return await interaction.response.edit_message(content=f"{e('back')}入力が一致しなかったため中止しました。", view=None)
        await self.on_confirm(interaction)


# ==========================================
# メンバー管理パネル
# ==========================================
class EditValueModal(discord.ui.Modal):
    def __init__(self, panel: "MemberPanelView", key: str, current: int):
        super().__init__(title=f"{FIELDS[key][0]} を編集")
        self.panel = panel
        self.key = key
        self.value = discord.ui.TextInput(label=f"新しい値（現在: {current:,}）", default=str(current), max_length=12)
        self.add_item(self.value)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            value = int(self.value.value.replace(",", ""))
            if value < 0:
                raise ValueError
        except ValueError:
            return await interaction.response.send_message(f"{e('cross')}0以上の整数を入力してください。", ephemeral=True)
        detail = await apply_set(interaction.guild, interaction.user, self.panel.member, self.key, value)
        await self.panel.refresh(interaction, note=f"{e('edit')}{detail}")


class FieldSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(placeholder="値を編集する項目を選ぶ", row=0,
                         options=[discord.SelectOption(label=label, value=key, emoji=pe("edit")) for key, (label, _, _) in FIELDS.items()])

    async def callback(self, interaction: discord.Interaction):
        stats = await EconomyDB.get_member(interaction.guild_id, self.view.member.id)
        key = self.values[0]
        await interaction.response.send_modal(EditValueModal(self.view, key, field_value(stats, key)))


class ResetSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(placeholder="リセットする項目を選ぶ", row=1,
                         options=[discord.SelectOption(label=label, value=key, emoji=pe("alert" if key == "all" else "reset"))
                                  for key, (label, _) in RESET_PARTS.items()])

    async def callback(self, interaction: discord.Interaction):
        panel, part = self.view, self.values[0]

        async def do_reset(confirm_interaction: discord.Interaction):
            detail = await apply_reset(confirm_interaction.guild, confirm_interaction.user, panel.member, part)
            await confirm_interaction.response.edit_message(content=f"{e('check')}{panel.member.mention} の{detail}しました。", view=None)
            await panel.refresh(None, note=f"{e('reset')}{detail}")

        await interaction.response.send_message(
            f"{e('alert')}{panel.member.mention} の **{RESET_PARTS[part][0]}** をリセットします。元に戻せません。\n"
            "-# 実績をリセットしても、受け取り済みの報酬（DP・XP・称号）はそのまま残ります。",
            view=ConfirmView(interaction.user.id, do_reset, "リセットする"), ephemeral=True
        )


class PickSelect(discord.ui.Select):
    """実績の取り消し・アイテム没収で対象を選ぶメニュー"""
    def __init__(self, panel, options, placeholder, action):
        super().__init__(placeholder=placeholder, options=options[:25])
        self.panel = panel
        self.action = action

    async def callback(self, interaction: discord.Interaction):
        detail = await self.action(interaction, self.values[0])
        await interaction.response.edit_message(content=f"{e('check')}{detail}", view=None)
        await self.panel.refresh(None, note=f"{e('check')}{detail}")


class MemberPanelView(discord.ui.View):
    def __init__(self, admin: discord.Member, member: discord.Member, origin: discord.Interaction):
        super().__init__(timeout=840)  # 元の応答を編集できるのは15分まで
        self.admin = admin
        self.member = member
        self.origin = origin
        self.add_item(FieldSelect())
        self.add_item(ResetSelect())
        for button, icon in ((self.btn_refresh, "refresh"), (self.btn_revoke, "trophy"), (self.btn_remove_item, "bag"), (self.btn_log, "list")):
            button.emoji = pe(icon)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.admin.id or not is_admin(interaction.user):
            await interaction.response.send_message(f"{e('cross')}このパネルは開いた運営のみ操作できます。", ephemeral=True)
            return False
        return True

    async def refresh(self, interaction=None, note=None):
        embed = await member_embed(self.member)
        content = note or None
        if interaction is not None:
            await interaction.response.edit_message(content=content, embed=embed, view=self)
        else:
            try:
                await self.origin.edit_original_response(content=content, embed=embed, view=self)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="更新", style=discord.ButtonStyle.secondary, row=2)
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.refresh(interaction)

    @discord.ui.button(label="実績を取り消す", style=discord.ButtonStyle.secondary, row=2)
    async def btn_revoke(self, interaction: discord.Interaction, button: discord.ui.Button):
        unlocked = [ACHIEVEMENT_MAP[a] for a in await EconomyDB.get_unlocked(interaction.guild_id, self.member.id) if a in ACHIEVEMENT_MAP]
        if not unlocked:
            return await interaction.response.send_message("このメンバーは実績を解除していません。", ephemeral=True)

        async def revoke(i, ach_id):
            return await revoke_achievement(i.guild, i.user, self.member, ach_id)

        view = discord.ui.View(timeout=120)
        view.add_item(PickSelect(self, [discord.SelectOption(label=a.name, value=a.id, description=a.desc[:100]) for a in unlocked],
                                 "取り消す実績を選ぶ", revoke))
        note = "\n-# 26個以上ある場合は `/data revoke_achievement` を使ってください。" if len(unlocked) > 25 else ""
        await interaction.response.send_message(f"{e('trophy')}取り消す実績を選んでください。{note}", view=view, ephemeral=True)

    @discord.ui.button(label="アイテムを没収", style=discord.ButtonStyle.secondary, row=2)
    async def btn_remove_item(self, interaction: discord.Interaction, button: discord.ui.Button):
        owned = [await EconomyDB.get_item(interaction.guild_id, i) for i in await EconomyDB.owned_item_ids(interaction.guild_id, self.member.id)]
        owned = [i for i in owned if i]
        if not owned:
            return await interaction.response.send_message("このメンバーはアイテムを持っていません。", ephemeral=True)

        async def remove(i, item_id):
            return await remove_item(i.guild, i.user, self.member, int(item_id))

        view = discord.ui.View(timeout=120)
        view.add_item(PickSelect(self, [discord.SelectOption(label=f"#{it['id']} {it['name']}", value=str(it["id"]),
                                                             description=config.ITEM_KINDS.get(it["kind"], it["kind"])) for it in owned],
                                 "没収するアイテムを選ぶ", remove))
        await interaction.response.send_message(f"{e('bag')}没収するアイテムを選んでください（返金はされません）。", view=view, ephemeral=True)

    @discord.ui.button(label="操作ログ", style=discord.ButtonStyle.secondary, row=2)
    async def btn_log(self, interaction: discord.Interaction, button: discord.ui.Button):
        rows = await EconomyDB.get_admin_log(interaction.guild_id, self.member.id)
        embed = discord.Embed(title=f"{e('list')}{self.member.display_name} への操作ログ", description=format_log(rows), color=0x5865F2)
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def revoke_achievement(guild, admin, member, ach_id) -> str:
    ok, detail = await member_admin.revoke_achievement(guild, admin, member, ach_id)
    return f"{member.mention} の{detail}ました。" if ok else detail


async def remove_item(guild, admin, member, item_id) -> str:
    ok, detail = await member_admin.remove_item(guild, admin, member, item_id)
    return f"{member.mention} の{detail}しました。" if ok else detail


# ==========================================
# 🛠️ Cog
# ==========================================
class AdminDataCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    data = app_commands.Group(name="data", description="[運営] メンバーデータの確認・編集・リセット",
                              default_permissions=discord.Permissions(administrator=True), guild_only=True)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # 権限の表示設定がサーバー側で変更されていても、実行時に管理者か確認する
        if not is_admin(interaction.user):
            await interaction.response.send_message(f"{e('cross')}このコマンドは運営（管理者）のみ使用できます。", ephemeral=True)
            return False
        return True

    async def cog_app_command_error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            return
        print(f"[AdminData] {error}")
        msg = f"{e('cross')}エラーが発生しました: {error}"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    # --- 補完 ---
    async def achievement_autocomplete(self, interaction: discord.Interaction, current: str):
        target = getattr(interaction.namespace, "member", None)
        ids = await EconomyDB.get_unlocked(interaction.guild_id, target.id) if target else {}
        return [app_commands.Choice(name=ACHIEVEMENT_MAP[a].name, value=a)
                for a in ids if a in ACHIEVEMENT_MAP and current.lower() in ACHIEVEMENT_MAP[a].name.lower()][:25]

    async def item_autocomplete(self, interaction: discord.Interaction, current: str):
        target = getattr(interaction.namespace, "member", None)
        if not target:
            return []
        choices = []
        for item_id in await EconomyDB.owned_item_ids(interaction.guild_id, target.id):
            item = await EconomyDB.get_item(interaction.guild_id, item_id)
            if item and current.lower() in item["name"].lower():
                choices.append(app_commands.Choice(name=f"#{item['id']} {item['name']}", value=str(item["id"])))
        return choices[:25]

    # --- コマンド ---
    @data.command(name="member", description="メンバーのデータを表示し、パネルから編集・リセットします")
    @app_commands.describe(member="対象メンバー")
    async def data_member(self, interaction: discord.Interaction, member: discord.Member):
        view = MemberPanelView(interaction.user, member, interaction)
        await interaction.response.send_message(embed=await member_embed(member), view=view, ephemeral=True)

    @data.command(name="set", description="メンバーの値を直接書き換えます（レベルアップ報酬などは発生しません）")
    @app_commands.describe(member="対象メンバー", field="書き換える項目", value="新しい値")
    @app_commands.choices(field=[app_commands.Choice(name=label, value=key) for key, (label, _, _) in FIELDS.items()])
    async def data_set(self, interaction: discord.Interaction, member: discord.Member,
                       field: app_commands.Choice[str], value: app_commands.Range[int, 0]):
        detail = await apply_set(interaction.guild, interaction.user, member, field.value, value)
        await interaction.response.send_message(f"{e('edit')}{member.mention} の {detail} に変更しました。", ephemeral=True)

    @data.command(name="reset", description="メンバーのデータを項目ごとにリセットします")
    @app_commands.describe(member="対象メンバー", part="リセットする項目")
    @app_commands.choices(part=[app_commands.Choice(name=label, value=key) for key, (label, _) in RESET_PARTS.items()])
    async def data_reset(self, interaction: discord.Interaction, member: discord.Member, part: app_commands.Choice[str]):
        async def do_reset(i: discord.Interaction):
            detail = await apply_reset(i.guild, i.user, member, part.value)
            await i.response.edit_message(content=f"{e('check')}{member.mention} の{detail}しました。", view=None)

        await interaction.response.send_message(
            f"{e('alert')}{member.mention} の **{part.name}** をリセットします。元に戻せません。\n"
            "-# 実績をリセットしても、受け取り済みの報酬（DP・XP・称号）はそのまま残ります。",
            view=ConfirmView(interaction.user.id, do_reset, "リセットする"), ephemeral=True
        )

    @data.command(name="revoke_achievement", description="メンバーの実績の解除を取り消します")
    @app_commands.describe(member="対象メンバー", achievement="取り消す実績")
    @app_commands.autocomplete(achievement=achievement_autocomplete)
    async def data_revoke(self, interaction: discord.Interaction, member: discord.Member, achievement: str):
        await interaction.response.send_message(await revoke_achievement(interaction.guild, interaction.user, member, achievement), ephemeral=True)

    @data.command(name="remove_item", description="メンバーの所持アイテムを没収します（返金なし）")
    @app_commands.describe(member="対象メンバー", item="没収するアイテム")
    @app_commands.autocomplete(item=item_autocomplete)
    async def data_remove_item(self, interaction: discord.Interaction, member: discord.Member, item: str):
        if not item.isdigit():
            return await interaction.response.send_message(f"{e('cross')}候補からアイテムを選んでください。", ephemeral=True)
        await interaction.response.send_message(await remove_item(interaction.guild, interaction.user, member, int(item)), ephemeral=True)

    @data.command(name="reset_server", description="[注意] サーバー全員のデータを項目ごとにリセットします")
    @app_commands.describe(part="リセットする項目")
    @app_commands.choices(part=[app_commands.Choice(name=label, value=key) for key, (label, _) in RESET_PARTS.items()])
    async def data_reset_server(self, interaction: discord.Interaction, part: app_commands.Choice[str]):
        async def finally_reset(i: discord.Interaction):
            count = await EconomyDB.reset_guild(i.guild_id, part.value)
            await EconomyDB.log_admin(i.guild_id, i.user.id, None, "サーバーリセット", f"{part.name} をリセット（{count}人）")
            await i.response.edit_message(content=f"{e('check')}サーバー全員（{count}人）の **{part.name}** をリセットしました。", view=None)

        async def ask_text(i: discord.Interaction):
            await i.response.send_modal(TypeToConfirmModal(finally_reset))

        await interaction.response.send_message(
            f"{e('alert')}**サーバー全員の「{part.name}」をリセットします。元に戻せません。**\n"
            "次の画面で「リセット」と入力すると実行されます。",
            view=ConfirmView(interaction.user.id, ask_text, "続ける"), ephemeral=True
        )

    @data.command(name="log", description="運営によるデータ操作のログを表示します")
    @app_commands.describe(member="このメンバーへの操作だけ表示（空欄で全体）")
    async def data_log(self, interaction: discord.Interaction, member: discord.Member = None):
        rows = await EconomyDB.get_admin_log(interaction.guild_id, member.id if member else None, limit=20)
        title = f"{e('list')}{member.display_name} への操作ログ" if member else f"{e('list')}データ操作ログ（直近20件）"
        await interaction.response.send_message(embed=discord.Embed(title=title, description=format_log(rows), color=0x5865F2), ephemeral=True)


async def setup(bot):
    await bot.add_cog(AdminDataCog(bot))
