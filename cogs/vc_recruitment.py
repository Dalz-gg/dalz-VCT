import discord
from discord import app_commands, ui
from discord.ext import commands
from discord.flags import MessageFlags
from discord.http import Route
import os
import json
import asyncio
from economy.emojis import e as em, set_emojis

# --- 設定保存 ---
CONFIG_PATH = "data/vc_config.json"

def load_config():
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            try:
                data = json.load(f)
                if "active_sessions" not in data: data["active_sessions"] = []
                data["active_sessions"] = [int(sid) for sid in data["active_sessions"]]
                if data.get("hub_vc_id"):
                    data["hub_vc_id"] = int(data["hub_vc_id"])
                if data.get("category_id"):
                    data["category_id"] = int(data["category_id"])
                if data.get("recruit_role_id"):
                    data["recruit_role_id"] = int(data["recruit_role_id"])
                return data
            except: pass
    return {"hub_vc_id": None, "category_id": None, "recruit_role_id": None, "active_sessions": []}

def save_config(config):
    os.makedirs("data", exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=4)

# --- 操作用コンポーネント ---

class RenameModal(ui.Modal, title="VC名の変更"):
    name_input = ui.TextInput(label="新しいチャンネル名", placeholder="例: 雑談 / まったり", required=True)
    def __init__(self, vc):
        super().__init__()
        self.vc = vc
    async def on_submit(self, interaction: discord.Interaction):
        await self.vc.edit(name=f"🔊￤{self.name_input.value}")  # チャンネル名にはカスタム絵文字を使えない
        await interaction.response.send_message(f"{em('check')}VC名を「🔊￤{self.name_input.value}」に変更しました。", ephemeral=True)

class StatusModal(ui.Modal, title="VCステータスの変更"):
    status_input = ui.TextInput(label="ステータスメッセージ", placeholder="例: 作業中 / 雑談中", required=False, max_length=500)
    def __init__(self, vc):
        super().__init__()
        self.vc = vc
    async def on_submit(self, interaction: discord.Interaction):
        try:
            await self.vc.edit(status=self.status_input.value or "")
            await interaction.response.send_message(f"{em('check')}ステータスを「{self.status_input.value or '未設定'}」に更新しました。", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"{em('cross')}エラーが発生しました: {e}", ephemeral=True)

class UserSelectView(ui.View):
    def __init__(self, vc, mode):
        super().__init__(timeout=60)
        self.vc = vc
        self.mode = mode
        
    @ui.select(cls=ui.UserSelect, placeholder="ユーザーを選択してください", custom_id="vc_user_select")
    async def select_user(self, interaction: discord.Interaction, select: ui.UserSelect):
        target = select.values[0]
        if self.mode == "invite":
            try:
                inv = await self.vc.create_invite(max_age=300)
                await target.send(f"{em('mail')}招待: {inv.url}")
                await interaction.response.send_message(f"{em('mail')}{target.display_name}に招待を送信しました。", ephemeral=True)
            except: 
                await interaction.response.send_message(f"{em('cross')}DMを送信できませんでした。", ephemeral=True)
        elif self.mode == "allow":
            try:
                # 対象ユーザーに「接続」と「閲覧」の許可を付与
                await self.vc.set_permissions(target, connect=True, view_channel=True)
                await interaction.response.send_message(f"{em('check')}{target.display_name} にVCの表示と接続を許可しました。", ephemeral=True)
            except Exception as e:
                await interaction.response.send_message(f"{em('cross')}権限の変更に失敗しました: {e}", ephemeral=True)
        self.stop()

class DeleteConfirmView(ui.View):
    def __init__(self, vc):
        super().__init__(timeout=None)
        self.vc = vc
        
    @ui.button(label="本当に削除する", style=discord.ButtonStyle.danger, custom_id="vc_confirm:delete")
    async def confirm(self, interaction: discord.Interaction, button: ui.Button):
        cog = interaction.client.get_cog("VCSystem")
        if cog:
            await cog.cleanup_vc(self.vc)
            await interaction.response.edit_message(content=f"{em('check')}削除しました。", view=None)
        else:
            await interaction.response.edit_message(content=f"{em('cross')}システムエラーが発生しました。", view=None)
            
    @ui.button(label="キャンセル", style=discord.ButtonStyle.secondary, custom_id="vc_confirm:cancel")
    async def cancel(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.edit_message(content=f"{em('back')}キャンセルしました。", view=None)

# --- 管理ダッシュボード ---
class VCAdminDashboard(ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        set_emojis(self, rename="edit", status="chat", limit="users", invite="link", toggle_lock="lock", toggle_hide="eye_off", allow_user="user_add", delete_vc_btn="trash")
        
    async def get_user_vc(self, interaction: discord.Interaction):
        config = load_config(); active_ids = config.get("active_sessions", []); hub_id = config.get("hub_vc_id")
        if interaction.user.voice and interaction.user.voice.channel:
            curr_vc = interaction.user.voice.channel
            if curr_vc.id != hub_id and curr_vc.id in active_ids:
                if curr_vc.permissions_for(interaction.user).manage_channels: return curr_vc
        for vc_id in active_ids:
            vc = interaction.guild.get_channel(vc_id)
            if vc and vc.permissions_for(interaction.user).manage_channels: return vc
        return None

    # 基本設定 (Row 0)
    @ui.button(label="", style=discord.ButtonStyle.secondary, custom_id="vc_dash:rename", row=0)
    async def rename(self, interaction: discord.Interaction, button: ui.Button):
        vc = await self.get_user_vc(interaction)
        if vc: await interaction.response.send_modal(RenameModal(vc))
        else: await interaction.response.send_message(f"{em('cross')}管理可能な対象のVCに接続していません。", ephemeral=True)

    @ui.button(label="", style=discord.ButtonStyle.secondary, custom_id="vc_dash:status", row=0)
    async def status(self, interaction: discord.Interaction, button: ui.Button):
        vc = await self.get_user_vc(interaction)
        if vc: await interaction.response.send_modal(StatusModal(vc))
        else: await interaction.response.send_message(f"{em('cross')}管理可能な対象のVCに接続していません。", ephemeral=True)

    @ui.button(label="", style=discord.ButtonStyle.secondary, custom_id="vc_dash:limit", row=0)
    async def limit(self, interaction: discord.Interaction, button: ui.Button):
        vc = await self.get_user_vc(interaction)
        if vc:
            modal = ui.Modal(title="人数制限"); l_in = ui.TextInput(label="人数 (0で無制限)", default=str(vc.user_limit))
            async def m_sub(it): 
                await vc.edit(user_limit=int(l_in.value) if l_in.value.isdigit() else 0)
                await it.response.send_message(f"{em('check')}人数制限を更新しました。", ephemeral=True)
            modal.on_submit = m_sub; modal.add_item(l_in); await interaction.response.send_modal(modal)
        else: await interaction.response.send_message(f"{em('cross')}管理可能な対象のVCに接続していません。", ephemeral=True)

    @ui.button(label="", style=discord.ButtonStyle.secondary, custom_id="vc_dash:invite", row=0)
    async def invite(self, interaction: discord.Interaction, button: ui.Button):
        vc = await self.get_user_vc(interaction)
        if vc: await interaction.response.send_message("招待するユーザーを選択", view=UserSelectView(vc, "invite"), ephemeral=True)
        else: await interaction.response.send_message(f"{em('cross')}管理可能な対象のVCに接続していません。", ephemeral=True)

    # 管理機能 (Row 1)
    @ui.button(label="", style=discord.ButtonStyle.secondary, custom_id="vc_dash:lock", row=1)
    async def toggle_lock(self, interaction: discord.Interaction, button: ui.Button):
        vc = await self.get_user_vc(interaction)
        if vc:
            ov = vc.overwrites_for(interaction.guild.default_role); nl = not (ov.connect == False)
            await vc.set_permissions(interaction.guild.default_role, connect=False if nl else None)
            state = f"ロックしました{em('lock')}" if nl else f"ロックを解除しました{em('unlock')}"
            await interaction.response.send_message(f"{em('check')}{state}", ephemeral=True)
        else: await interaction.response.send_message(f"{em('cross')}管理可能な対象のVCに接続していません。", ephemeral=True)

    @ui.button(label="", style=discord.ButtonStyle.secondary, custom_id="vc_dash:hide", row=1)
    async def toggle_hide(self, interaction: discord.Interaction, button: ui.Button):
        vc = await self.get_user_vc(interaction)
        if vc:
            ov = vc.overwrites_for(interaction.guild.default_role); nh = not (ov.view_channel == False)
            await vc.set_permissions(interaction.guild.default_role, view_channel=False if nh else None)
            state = f"非表示にしました{em('eye_off')}" if nh else f"表示に戻しました{em('eye')}"
            await interaction.response.send_message(f"{em('check')}{state}", ephemeral=True)
        else: await interaction.response.send_message(f"{em('cross')}管理可能な対象のVCに接続していません。", ephemeral=True)

    @ui.button(label="", style=discord.ButtonStyle.secondary, custom_id="vc_dash:allow", row=1)
    async def allow_user(self, interaction: discord.Interaction, button: ui.Button):
        vc = await self.get_user_vc(interaction)
        if vc: await interaction.response.send_message("許可するユーザーを選択", view=UserSelectView(vc, "allow"), ephemeral=True)
        else: await interaction.response.send_message(f"{em('cross')}管理可能な対象のVCに接続していません。", ephemeral=True)

    @ui.button(label="", style=discord.ButtonStyle.danger, custom_id="vc_dash:delete", row=1)
    async def delete_vc_btn(self, interaction: discord.Interaction, button: ui.Button):
        vc = await self.get_user_vc(interaction)
        if vc:
            await interaction.response.send_message(f"{em('alert')}**{vc.name}** を強制的に削除して解散しますか？", view=DeleteConfirmView(vc), ephemeral=True)
        else: await interaction.response.send_message(f"{em('cross')}管理可能な対象のVCに接続していません。", ephemeral=True)

# --- 通話募集用モーダルとView ---

class RecruitModal(ui.Modal, title="通話募集のタイトル入力"):
    title_input = ui.TextInput(label="募集タイトル", placeholder="例: ランク@2 / 雑談しませんか？", required=True, max_length=100)
    
    async def on_submit(self, interaction: discord.Interaction):
        config = load_config()
        role_id = config.get("recruit_role_id")
        role_mention = f"<@&{role_id}>" if role_id else "@VC通知"
        
        vc_channel = interaction.user.voice.channel
        vc_link = f"https://discord.com/channels/{interaction.guild.id}/{vc_channel.id}"

        content = f"{role_mention}\n## [{self.title_input.value}]\n> **{interaction.user.mention}[が通話募集中です！]({vc_link})**"
        
        await interaction.channel.send(content=content, allowed_mentions=discord.AllowedMentions(roles=True, users=True))
        
        try:
            embed = interaction.message.embeds[0] if interaction.message.embeds else None
            await interaction.message.delete()
            await interaction.channel.send(embed=embed, view=CallRecruitView(), silent=True)
        except: pass
        
        if not interaction.response.is_done():
            await interaction.response.send_message(f"{em('check')}募集を投稿しました。", ephemeral=True)

class CallRecruitView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        set_emojis(self, recruit="megaphone")

    @ui.button(label="通話募集をかける", style=discord.ButtonStyle.primary, custom_id="vc_sys:recruit_btn")
    async def recruit(self, interaction: discord.Interaction, button: ui.Button):
        if not interaction.user.voice or not interaction.user.voice.channel:
            return await interaction.response.send_message(f"{em('cross')}VCに接続した状態でボタンを押してください。", ephemeral=True)
        await interaction.response.send_modal(RecruitModal())


class VCSystem(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.lock = asyncio.Lock()

    @app_commands.command(name="vc_setup_hub", description="【管理者】通話募集のハブVCを設定します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_hub(self, interaction: discord.Interaction, channel: discord.VoiceChannel):
        config = load_config(); config["hub_vc_id"] = channel.id; save_config(config)
        await interaction.response.send_message(f"{em('check')}{channel.mention} をHubに設定しました。", ephemeral=True)

    @app_commands.command(name="vc_setup_category", description="【管理者】通話募集のVCを作るカテゴリーを設定します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_category(self, interaction: discord.Interaction, category: discord.CategoryChannel):
        config = load_config(); config["category_id"] = category.id; save_config(config)
        await interaction.response.send_message(f"{em('check')}カテゴリーを {category.name} に設定しました。", ephemeral=True)

    @app_commands.command(name="vc_setup_admin", description="【管理者】通話募集（V2）の管理パネルを設置します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_admin(self, interaction: discord.Interaction):
        await interaction.response.defer()
            
        try:
            view = VCAdminDashboard()
            action_rows = view.to_components()
            row_0 = action_rows[0].to_dict() if hasattr(action_rows[0], 'to_dict') else action_rows[0]
            row_1 = action_rows[1].to_dict() if hasattr(action_rows[1], 'to_dict') else action_rows[1]
            
            # V2コンポーネント構造内の全てのアイテムにIDを自動付与する関数
            comp_id = 1
            def assign_ids(comp):
                nonlocal comp_id
                if isinstance(comp, dict):
                    comp["id"] = comp_id
                    comp_id += 1
                    if "components" in comp:
                        for child in comp["components"]:
                            assign_ids(child)

            # --- 修正: 1つのコンテナ（埋め込み）内に全てをまとめる ---
            main_container = {
                "type": 17, 
                "components": [
                    {"type": 10, "content": f"## {em('speaker')}カスタムVC コントロールパネル\n対象のVCに接続した状態で操作してください。"},
                    {"type": 14, "divider": True, "spacing": 2},
                    {"type": 10, "content": f"### {em('gear')}基本設定"},
                    row_0,
                    {"type": 10, "content": f"### {em('shield')}管理機能"},
                    row_1
                ]
            }

            assign_ids(main_container)

            # ペイロード作成 (全てを一つに収める)
            payload = {
                "content": "", 
                "flags": MessageFlags(components_v2=True).value,
                "components": [main_container]
            }

            route = Route('POST', '/channels/{channel_id}/messages', channel_id=interaction.channel.id)
            await self.bot.http.request(route, json=payload)

            await interaction.followup.send(f"{em('check')}V2ダッシュボードの設置が完了しました。", ephemeral=True)
            
        except Exception as e:
            await interaction.followup.send(f"{em('cross')}ダッシュボードの設置中にエラーが発生しました:\n```py\n{e}\n```", ephemeral=True)

    @app_commands.command(name="vc_setup_recruit_role", description="【管理者】通話募集でメンションするロールを設定します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_recruit_role(self, interaction: discord.Interaction, role: discord.Role):
        config = load_config(); config["recruit_role_id"] = role.id; save_config(config)
        await interaction.response.send_message(f"{em('check')}ロールを {role.mention} に設定しました。", ephemeral=True)

    @app_commands.command(name="vc_setup_recruit_panel", description="【管理者】通話募集パネルを設置します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_recruit_panel(self, interaction: discord.Interaction):
        embed = discord.Embed(title=f"{em('megaphone')}通話メンバー募集中", description="ボタンを押すとタイトルを入力してメンバーを募集します。", color=discord.Color.blue())
        await interaction.channel.send(embed=embed, view=CallRecruitView())
        await interaction.response.send_message(f"{em('check')}募集パネルを設置しました。", ephemeral=True)

    async def get_next_vc_number(self, category, guild):
        used_numbers = set(); channels = category.voice_channels if category else guild.voice_channels
        for vc in channels:
            if "VC" in vc.name:
                try:
                    num_str = vc.name.split(" ")[-1]
                    if num_str.isdigit(): used_numbers.add(int(num_str))
                except: continue
        n = 1
        while n in used_numbers: n += 1
        return n

    async def cleanup_vc(self, vc):
        async with self.lock:
            vid = vc.id
            config = load_config()
            if vid in config["active_sessions"]: 
                config["active_sessions"].remove(vid)
                save_config(config)
            try: await vc.delete()
            except: pass

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if member.bot: return
        
        async with self.lock:
            config = load_config()
            hub_id = config.get("hub_vc_id")
            active_ids = config.get("active_sessions", [])
            save_needed = False

            # --- 退出/移動処理 ---
            if before.channel and before.channel.id in active_ids:
                channel = member.guild.get_channel(before.channel.id)
                if channel and len(channel.members) == 0:
                    try:
                        await channel.delete()
                        active_ids.remove(channel.id)
                        save_needed = True
                    except Exception as e:
                        print(f"VC削除エラー: {e}")
                elif not channel:
                    active_ids.remove(before.channel.id)
                    save_needed = True

            # --- 入室処理 (Hubから新規作成) ---
            if after.channel and after.channel.id == hub_id:
                guild = member.guild
                target_cat_id = config.get("category_id")
                cat = guild.get_channel(target_cat_id) if target_cat_id else after.channel.category
                num = await self.get_next_vc_number(cat, guild)
                vc_name = f"Custom VC {num}"
                
                overwrites = {
                    guild.default_role: discord.PermissionOverwrite(view_channel=True),
                    member: discord.PermissionOverwrite(manage_channels=True, connect=True, view_channel=True)
                }
                
                try:
                    new_vc = await guild.create_voice_channel(name=vc_name, category=cat, overwrites=overwrites)
                    active_ids.append(new_vc.id)
                    save_needed = True
                    await asyncio.sleep(0.5)
                    await member.move_to(new_vc)
                except Exception as e:
                    print(f"VC作成エラー: {e}")
            
            # --- 設定の保存 ---
            if save_needed:
                config["active_sessions"] = active_ids
                save_config(config)

async def setup(bot):
    cog = VCSystem(bot)
    await bot.add_cog(cog)
    bot.add_view(VCAdminDashboard())
    bot.add_view(CallRecruitView())