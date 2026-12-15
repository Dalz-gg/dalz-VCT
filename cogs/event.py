import json
import discord
from discord import app_commands
from discord.ext import commands, tasks
from discord.flags import MessageFlags
from discord.http import MultipartParameters
from banner_util import BannerImageUtil
import datetime
import asyncio
import re

from economy import settings

# チャンネル・ロールは Web ダッシュボードの「BOTの設定」で変えられる（event_role / event_daily_channel / event_role_channel）

# --- 1. 通知ボタンの処理クラス ---
class EventNotificationView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None) # 永続的なボタン

    @discord.ui.button(
        label="クリックしてイベント通知を受け取る", 
        style=discord.ButtonStyle.primary, 
        custom_id="event_notification_button"
    )
    async def notify_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        role = await settings.role(interaction.guild, "event_role")
        
        if not role:
            return await interaction.response.send_message("❌ エラー: ロールが見つかりません。", ephemeral=True)

        if role in interaction.user.roles:
            # すでにロールを持っている場合
            cleanup = await settings.channel_link(interaction.guild, "event_role_channel")
            msg = (
                "🔔イベント通知を受け取る設定になっています！\n"
                "イベントが開始したらお知らせしますー！\n"
                + (f"通知解除は {cleanup} からできます\n" if cleanup else "")
                + "イベントの開始時間になったら、気軽にVCに参加してみよう！"
            )
            await interaction.response.send_message(msg, ephemeral=True)
        else:
            # ロールを持っていない場合、付与してメッセージを送信
            try:
                await interaction.user.add_roles(role)
                await interaction.response.send_message(f"✅ {role.mention} を付与しました！本日のイベント開始前にお知らせします。", ephemeral=True)
            except Exception as e:
                await interaction.response.send_message(f"❌ ロールの付与に失敗しました: {e}", ephemeral=True)

class ProEventManager(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="event_announce_pro", description="【管理者】プロ仕様レイアウトで週刊イベントを告知します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(start_day="開始日 (例: 04/12)")
    async def announce_pro(self, interaction: discord.Interaction, start_day: str):
        await interaction.response.defer(ephemeral=True)

        try:
            # 日付パース
            match = re.search(r"(\d{1,2})/(\d{1,2})", start_day)
            if not match:
                return await interaction.followup.send("❌ 日付は「04/12」形式で入力してください。")
            
            month, day = int(match.group(1)), int(match.group(2))
            now = datetime.datetime.now()
            
            # 入力された日付を基準に、その週の月曜日をスタート日として計算
            input_date = datetime.datetime(now.year, month, day, tzinfo=datetime.timezone(datetime.timedelta(hours=9)))
            start = input_date - datetime.timedelta(days=input_date.weekday())
            end = start + datetime.timedelta(days=7)

            # サーバーイベント取得 (start_timeでソート)
            events = sorted(interaction.guild.scheduled_events, key=lambda e: e.start_time)
            
            attachments = []
            components = []
            loop = asyncio.get_event_loop()
            
            # --- ID重複防止用のカウンター ---
            comp_id = 1

            # --- 文字リンク化用のイベントリンク抽出と関数定義 ---
            target_event_links = []
            for event in events:
                e_jst = event.start_time + datetime.timedelta(hours=9)
                if start.date() <= e_jst.date() < end.date():
                    target_event_links.append(f"https://discord.com/events/{interaction.guild.id}/{event.id}")

            def format_text_with_links(text, links):
                """1文字ずつリンク化する。URLによる4000文字制限対策として短いテキスト用"""
                if not links: return text
                res = ""
                link_idx = 0
                for char in text:
                    if char in [" ", "\n", "\u3000"]:
                        res += char
                        continue
                    res += f"[{char}]({links[link_idx]})"
                    link_idx = (link_idx + 1) % len(links)
                return res

            # 0. トップバナー
            banner_fname = "event.jpeg"
            attachments.append(discord.File("data/images/event.jpeg", filename=banner_fname))
            components.append({
                "type": 12, "id": comp_id,
                "items": [{"media": {"url": f"attachment://{banner_fname}", "description": "イベントバナー", "spoiler": False}}]
            })
            comp_id += 1

            # 1. ヘッドライン
            intro_title = "今週のイベント！"
            intro_body1 = "VCにてVALORANTやMinecraft等様々なゲームで遊びます！"
            intro_body2 = "新規も大歓迎です。いきなりVCに入って🆗なので、ぜひご参加ください！"

            event_role_id = await settings.get_id(interaction.guild.id, "event_role")
            header_text = (
                (f"<@&{event_role_id}>\n" if event_role_id else "")
                + f"## 🎮 {format_text_with_links(intro_title, target_event_links)}🏁\n"
                f"{intro_body1}\n"
                f"{intro_body2}\n"
                f"### <t:{int(start.timestamp())}:D> 〜 <t:{int(end.timestamp())}:D> の予定一覧\n"
                f"-# ※主催者の都合で予定が変わることがあります"
            )
            components.append({"type": 10, "id": comp_id, "content": header_text})
            comp_id += 1
            components.append({"type": 14, "id": comp_id, "divider": True, "spacing": 2})
            comp_id += 1

            # 2. イベント一覧セクション
            count = 0
            for event in events:
                e_jst = event.start_time + datetime.timedelta(hours=9)
                if start.date() <= e_jst.date() < end.date():
                    cover_url = event.cover_image.url if event.cover_image else None
                    avatar_url = event.creator.display_avatar.url if event.creator else None
                    img_buf = await BannerImageUtil.process_image(loop, cover_url, event.name, avatar_url)
                    fname = f"event_{count}.png"
                    attachments.append(discord.File(img_buf, filename=fname))

                    # イベントリンクの作成
                    event_url = f"https://discord.com/events/{interaction.guild.id}/{event.id}"
                    time_text = "" if e_jst.hour == 21 and e_jst.minute == 0 else f"{e_jst.hour}:{e_jst.minute:02d}～"
                    
                    components.append({
                        "type": 17, "id": comp_id, "spoiler": False,
                        "components": [
                            {"type": 12, "id": comp_id + 1, "items": [{"media": {"url": f"attachment://{fname}", "description": event.name, "spoiler": False}}]},
                            {"type": 10, "id": comp_id + 2, "content": (
                                f"### {e_jst.strftime('%m/%d')}({['月','火','水','木','金','土','日'][e_jst.weekday()]}){time_text}: [{event.name}]({event_url})"
                                f" (<@{event.creator_id}>主催)\n{event.description or '詳細なし'}"
                            )}
                        ]
                    })
                    comp_id += 3
                    count += 1

            # 4. フッター
            cleanup = await settings.channel_link(interaction.guild, "event_role_channel")
            if cleanup:
                components.append({"type": 14, "id": comp_id, "divider": True, "spacing": 2})
                comp_id += 1
                components.append({
                    "type": 10, "id": comp_id,
                    "content": f"### 📧通知ロールについて\n通知解除などは {cleanup} から"
                })

            # ペイロード送信
            payload = {
                "content": "",
                "flags": MessageFlags(components_v2=True).value,
                "components": components,
            }
            if attachments:
                payload["attachments"] = [{"id": str(i), "filename": f.filename} for i, f in enumerate(attachments)]
                multipart = [{"name": "payload_json", "value": json.dumps(payload, ensure_ascii=False)}]
                for i, f in enumerate(attachments):
                    multipart.append({"name": f"files[{i}]", "value": f.fp, "filename": f.filename, "content_type": "application/octet-stream"})
                params = MultipartParameters(payload=None, multipart=multipart, files=attachments)
            else:
                params = MultipartParameters(payload=payload, multipart=None, files=None)

            await self.bot.http.send_message(interaction.channel.id, params=params)
            await interaction.followup.send("✅ プロ仕様で公開しました！", ephemeral=True)

        except Exception as e:
            await interaction.followup.send(f"❌ エラー発生: {e}", ephemeral=True)


class DailyEventAnnouncer(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.announce_daily_events.start()

    def cog_unload(self):
        self.announce_daily_events.cancel()

    async def _send_daily_event_message(self, guild):
        if not guild: return False
        channel = await settings.channel(guild, "event_daily_channel")
        if not channel: return False
        
        jst = datetime.timezone(datetime.timedelta(hours=9))
        now = datetime.datetime.now(jst)
        today = now.date()
        
        events = sorted(guild.scheduled_events, key=lambda e: e.start_time)
        today_events = [e for e in events if (e.start_time + datetime.timedelta(hours=9)).date() == today]
        
        try:
            async for msg in channel.history(limit=10):
                if msg.author == self.bot.user and ":calendar:" in msg.content:
                    await msg.delete()
                    break
        except: pass
        
        if today_events:
            weekday = ['月', '火', '水', '木', '金', '土', '日'][today.weekday()]
            msg_text = f"# :calendar: 本日 {today.month:02d}/{today.day:02d}({weekday}) のイベント予定！\n"
            for e in today_events:
                t = e.start_time + datetime.timedelta(hours=9)
                msg_text += f"**- {t.hour}:{t.minute:02d} [{e.name}](https://discord.com/events/{guild.id}/{e.id}) (主催者: <@{e.creator_id}>)\n**"
            msg_text += "\n新規の方も大歓迎です！だれでも参加できるので、ぜひ遊びに来てください！ :sparkles:"
            
            await channel.send(msg_text, view=EventNotificationView())
            return True
        return False

    @app_commands.command(name="event_announce_daily", description="【管理者】本日のイベント予定を投稿します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def announce_daily(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        success = await self._send_daily_event_message(interaction.guild)
        await interaction.followup.send("✅ 送信完了" if success else "⚠️ 予定なし", ephemeral=True)

    @tasks.loop(hours=24)
    async def announce_daily_events(self):
        jst = datetime.timezone(datetime.timedelta(hours=9))
        now = datetime.datetime.now(jst)
        target = now.replace(hour=9, minute=0, second=0, microsecond=0)
        if now > target: target += datetime.timedelta(days=1)
        await asyncio.sleep((target - now).total_seconds())
        for guild in self.bot.guilds:
            try:
                await self._send_daily_event_message(guild)
            except Exception as e:
                print(f"[event] {guild.id} の今日の予定を送れませんでした: {e}")

    @announce_daily_events.before_loop
    async def before_announce_daily_events(self):
        await self.bot.wait_until_ready()

async def setup(bot):
    bot.add_view(EventNotificationView())
    await bot.add_cog(ProEventManager(bot))
    await bot.add_cog(DailyEventAnnouncer(bot))
