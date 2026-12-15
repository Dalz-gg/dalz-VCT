import discord
from discord import app_commands
from discord.ext import commands
import datetime
import json
import os
from economy.emojis import e as em, set_emojis

VC_CONFIG_PATH = "data/vc_notify_config.json"
VC_TIMES_PATH = "data/vc_times.json"

def format_duration(seconds):
    hours, remainder = divmod(int(seconds), 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours > 0:
        return f"{hours}時間{minutes}分{seconds}秒"
    return f"{minutes}分{seconds}秒" if minutes > 0 else f"{seconds}秒"

class VCStatusModal(discord.ui.Modal, title='VCステータスの設定'):
    status_input = discord.ui.TextInput(
        label='ステータスメッセージ',
        placeholder='例：作業中 / 雑談募集中',
        required=False,
        max_length=500
    )
    def __init__(self, channel: discord.VoiceChannel, cog):
        super().__init__()
        self.channel = channel
        self.cog = cog

    async def on_submit(self, interaction: discord.Interaction):
        new_status = self.status_input.value
        try:
            # 1. VCステータス更新
            await self.channel.edit(status=new_status or "")
            
            # 2. 通知Embedを更新
            await self.cog.refresh_notification_embed(self.channel, new_status or "未設定")
            
            await interaction.response.send_message(
                f"{em('check')}更新完了：{new_status}" if new_status else f"{em('check')}解除完了", 
                ephemeral=True
            )
        except Exception as e:
            print(f"[Error] Modal Submit: {e}")
            await interaction.response.send_message(f"{em('cross')}エラー: {e}", ephemeral=True)

class VCStatusView(discord.ui.View):
    def __init__(self, channel: discord.VoiceChannel, cog):
        super().__init__(timeout=None)
        set_emojis(self, change_status="edit")
        self.channel = channel
        self.cog = cog

    @discord.ui.button(label="ステータス変更", style=discord.ButtonStyle.primary)
    async def change_status(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.manage_channels:
            return await interaction.response.send_message(f"{em('cross')}権限がありません。", ephemeral=True)
        await interaction.response.send_modal(VCStatusModal(self.channel, self.cog))

class VCManager(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.config = self.load_config()
        self.active_notifications = {} # {vc_id: message_id}
        self.vc_sessions = {}
        self.vc_times = self.load_vc_times()

    def load_config(self):
        if os.path.exists(VC_CONFIG_PATH):
            with open(VC_CONFIG_PATH, "r", encoding="utf-8") as f:
                try: return json.load(f)
                except: return {}
        return {}

    def save_config(self):
        with open(VC_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(self.config, f, indent=4)

    def load_vc_times(self):
        if os.path.exists(VC_TIMES_PATH):
            with open(VC_TIMES_PATH, "r", encoding="utf-8") as f:
                try: return json.load(f)
                except: return {}
        return {}

    def save_vc_times(self):
        os.makedirs("data", exist_ok=True)
        with open(VC_TIMES_PATH, "w", encoding="utf-8") as f:
            json.dump(self.vc_times, f, indent=4)

    async def refresh_notification_embed(self, channel, status_text):
        guild_id = str(channel.guild.id)
        conf = self.config.get(guild_id)
        msg_id = self.active_notifications.get(channel.id)

        if not conf or not msg_id: return

        notify_channel = self.bot.get_channel(conf["notify_channel_id"])
        if not notify_channel: return

        try:
            msg = await notify_channel.fetch_message(msg_id)
            old_embed = msg.embeds[0]
            
            new_embed = discord.Embed(
                title=old_embed.title,
                description=old_embed.description,
                color=old_embed.color,
                timestamp=old_embed.timestamp
            )
            if old_embed.author:
                new_embed.set_author(name=old_embed.author.name, icon_url=old_embed.author.icon_url)
            if old_embed.thumbnail:
                new_embed.set_thumbnail(url=old_embed.thumbnail.url)

            new_embed.add_field(name="開始時刻", value=old_embed.fields[0].value, inline=False)
            new_embed.add_field(name="現在のステータス", value=status_text, inline=False)

            await msg.edit(embed=new_embed)
        except Exception as e:
            print(f"[Error] refresh_notification_embed: {e}")

    async def send_start_notification(self, channel, member):
        guild_id = str(channel.guild.id)
        conf = self.config.get(guild_id)
        if not conf: return
        
        notify_channel = self.bot.get_channel(conf["notify_channel_id"])
        if not notify_channel: return

        vc_link = f"https://discord.com/channels/{channel.guild.id}/{channel.id}"
        current_status = getattr(channel, 'status', "未設定") or "未設定"
        
        embed = discord.Embed(
            title=f"{em('speaker')}VC開始",
            description=f"**{channel.name}** で通話が始まりました。\n{em('next')}[VCに参加する]({vc_link})",
            color=0x2ecc71,
            timestamp=datetime.datetime.now()
        )
        embed.set_author(name=f"開始者: {member.display_name}", icon_url=member.display_avatar.url)
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(name="開始時刻", value=f"<t:{int(datetime.datetime.now().timestamp())}:F>", inline=False)
        embed.add_field(name="現在のステータス", value=current_status, inline=False)

        msg = await notify_channel.send(embed=embed, view=VCStatusView(channel, self))
        self.active_notifications[channel.id] = msg.id

    async def send_end_summary(self, channel_id, guild_id, vc_name):
        conf = self.config.get(str(guild_id))
        session = self.vc_sessions.get(channel_id)
        if not conf or not session: return

        notify_channel = self.bot.get_channel(conf["notify_channel_id"])
        if not notify_channel: return

        end_time = datetime.datetime.now()
        
        participant_details = []
        for uid, udata in session["user_data"].items():
            total_sec = udata["total_sec"]
            if udata["is_in"]:
                total_sec += (end_time - udata["join_time"]).total_seconds()
            if total_sec > 0:
                participant_details.append(f"- <@{uid}> : 合計 {format_duration(total_sec)}")
            
            # VC時間を累積保存
            guild_times = self.vc_times.setdefault(str(guild_id), {})
            guild_times[str(uid)] = guild_times.get(str(uid), 0) + total_sec

        self.save_vc_times()

        participants_str = "\n".join(participant_details) if participant_details else "記録なし"

        embed = discord.Embed(
            title=f"{em('folder')}VC終了レポート",
            description=f"**{vc_name}** の通話が終了しました。",
            color=0x95a5a6,
            timestamp=end_time
        )
        embed.add_field(name="終了時刻", value=f"<t:{int(end_time.timestamp())}:F>", inline=False)
        embed.add_field(name="累計参加人数", value=f"{len(session['user_data'])}人", inline=False)
        embed.add_field(name="各メンバーの接続時間", value=participants_str, inline=False)

        # 既存の開始時メッセージを取得して、終了レポート用Embedで上書き編集する
        msg_id = self.active_notifications.get(channel_id)
        if msg_id:
            try:
                msg = await notify_channel.fetch_message(msg_id)
                await msg.edit(embed=embed, view=None)
            except: 
                pass

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if member.bot: return
        guild_id = str(member.guild.id)
        conf = self.config.get(guild_id)
        if not conf: return

        now = datetime.datetime.now()
        excluded_vcs = conf.get("excluded_vc_ids", [])

        # 入室時
        if after.channel and before.channel != after.channel:
            # カテゴリー一致かつ除外リストに含まれていない場合のみ処理
            if after.channel.category_id == conf["category_id"] and after.channel.id not in excluded_vcs:
                if len([m for m in after.channel.members if not m.bot]) == 1:
                    self.vc_sessions[after.channel.id] = {"start_time": now, "user_data": {}}
                    await self.send_start_notification(after.channel, member)
                
                if after.channel.id in self.vc_sessions:
                    session = self.vc_sessions[after.channel.id]
                    if member.id not in session["user_data"]:
                        session["user_data"][member.id] = {"join_time": now, "total_sec": 0, "is_in": True}
                    else:
                        session["user_data"][member.id]["join_time"] = now
                        session["user_data"][member.id]["is_in"] = True

        # 退出時
        if before.channel and before.channel != after.channel:
            if before.channel.category_id == conf["category_id"] and before.channel.id in self.vc_sessions:
                session = self.vc_sessions[before.channel.id]
                if member.id in session["user_data"] and session["user_data"][member.id]["is_in"]:
                    join_time = session["user_data"][member.id]["join_time"]
                    session["user_data"][member.id]["total_sec"] += (now - join_time).total_seconds()
                    session["user_data"][member.id]["is_in"] = False

                if len([m for m in before.channel.members if not m.bot]) == 0:
                    if before.channel.id in self.vc_sessions:
                        await self.send_end_summary(before.channel.id, member.guild.id, before.channel.name)
                        del self.vc_sessions[before.channel.id]
                    
                    if before.channel.id in self.active_notifications:
                        del self.active_notifications[before.channel.id]
                    
                    try: await before.channel.edit(status=None)
                    except: pass

    @app_commands.command(name="setup_vc_notification", description="【管理者】VCの開始・終了の通知を設定します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_vc(self, interaction: discord.Interaction, category: discord.CategoryChannel, notify_channel: discord.TextChannel):
        guild_id = str(interaction.guild.id)
        # 既存の除外リストを維持する
        existing_excluded = self.config.get(guild_id, {}).get("excluded_vc_ids", [])
        
        self.config[guild_id] = {
            "category_id": category.id,
            "notify_channel_id": notify_channel.id,
            "excluded_vc_ids": existing_excluded
        }
        self.save_config()
        await interaction.response.send_message(f"{em('check')}設定を保存しました。通知先: {notify_channel.mention}", ephemeral=True)

    @app_commands.command(name="setup_vc_exclusion", description="【管理者】通知対象外にするVCを設定・解除します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def exclude_vc(self, interaction: discord.Interaction, channel: discord.VoiceChannel):
        guild_id = str(interaction.guild.id)
        if guild_id not in self.config:
            return await interaction.response.send_message(f"{em('cross')}先に `/setup_vc_notification` で通知設定を行ってください。", ephemeral=True)

        excluded_list = self.config[guild_id].get("excluded_vc_ids", [])
        
        if channel.id in excluded_list:
            excluded_list.remove(channel.id)
            status_msg = f"{em('check')}{channel.mention} を通知除外リストから**削除**しました。今後は通知されます。"
        else:
            excluded_list.append(channel.id)
            status_msg = f"{em('check')}{channel.mention} を通知除外リストに**追加**しました。今後は通知されません。"
        
        self.config[guild_id]["excluded_vc_ids"] = excluded_list
        self.save_config()
        await interaction.response.send_message(status_msg, ephemeral=True)

async def setup(bot):
    await bot.add_cog(VCManager(bot))