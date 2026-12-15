import discord
from discord import app_commands, ui
from discord.ext import commands, tasks
import io
import json
import os
import base64

# 保存先パス
PIN_DATA_PATH = "data/pins.json"

@app_commands.default_permissions(administrator=True)
class PinCog(commands.GroupCog, name="pin", group_description="【管理者】メッセージを常にチャンネルの一番下に固定する"):
    def __init__(self, bot):
        self.bot = bot
        # 構造: { チャンネルID: { "msg_id": ID, "txt": 本文, "title": 題名, "desc": 説明, "color": 色, "img": bytes, "thumb": URL, "btn_l": 文字, "btn_u": URL } }
        self.pins = self.load_data()
        self.check_loop.start()

    def cog_unload(self):
        self.check_loop.cancel()

    # --- データの保存と読み込み ---
    def save_data(self):
        os.makedirs(os.path.dirname(PIN_DATA_PATH), exist_ok=True)
        save_dict = {}
        for cid, data in self.pins.items():
            copy_data = data.copy()
            # bytesデータをBase64テキストに変換
            if copy_data["img"]:
                copy_data["img"] = base64.b64encode(copy_data["img"]).decode('utf-8')
            save_dict[str(cid)] = copy_data
        
        with open(PIN_DATA_PATH, "w", encoding="utf-8") as f:
            json.dump(save_dict, f, indent=4, ensure_ascii=False)

    def load_data(self):
        if not os.path.exists(PIN_DATA_PATH):
            return {}
        try:
            with open(PIN_DATA_PATH, "r", encoding="utf-8") as f:
                raw = json.load(f)
            loaded = {}
            for cid_str, data in raw.items():
                if data["img"]:
                    data["img"] = base64.b64decode(data["img"])
                loaded[int(cid_str)] = data
            return loaded
        except:
            return {}

    async def republish(self, channel_id):
        if channel_id not in self.pins:
            return

        data = self.pins[channel_id]
        channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
        if not channel:
            return

        # 1. 旧メッセージ削除
        if data["msg_id"]:
            try:
                old_msg = await channel.fetch_message(data["msg_id"])
                await old_msg.delete()
            except:
                pass

        # 2. Embedの組み立て (embed.py のロジックを流用)
        try:
            color_val = int(data["color"].replace("#", ""), 16)
        except:
            color_val = 0x5865F2

        embed = discord.Embed(
            title=data["title"] if data["title"] else "",
            description=data["desc"].replace("^n", "\n") if data["desc"] else "",
            color=color_val
        )
        
        if data["thumb"] and data["thumb"].startswith("http"):
            embed.set_thumbnail(url=data["thumb"])

        # 3. 画像の準備
        file = None
        if data["img"]:
            file = discord.File(io.BytesIO(data["img"]), filename="pin.png")
            embed.set_image(url="attachment://pin.png")

        # 4. ボタンの準備
        view = None
        if data["btn_l"] and data["btn_u"]:
            view = ui.View()
            view.add_item(ui.Button(label=data["btn_l"], url=data["btn_u"]))

        # 5. 送信
        try:
            new_msg = await channel.send(
                content=data["txt"] if data["txt"] else None,
                embed=embed if (data["title"] or data["desc"] or data["img"]) else None,
                file=file,
                view=view,
                silent=True
            )
            self.pins[channel_id]["msg_id"] = new_msg.id
            self.save_data()
        except Exception as e:
            print(f"❌ Pin送信エラー: {e}")

    @tasks.loop(seconds=5.0)
    async def check_loop(self):
        for cid in list(self.pins.keys()):
            try:
                channel = self.bot.get_channel(cid) or await self.bot.fetch_channel(cid)
                if not channel: continue
                async for m in channel.history(limit=1):
                    if m.id != self.pins[cid]["msg_id"]:
                        await self.republish(cid)
            except:
                pass

    @check_loop.before_loop
    async def before_check_loop(self):
        await self.bot.wait_until_ready()

    # --- コマンド: embed.py の tweet と同じ引数構成 ---
    @app_commands.command(name="set", description="【管理者】リッチな内容でメッセージを最下部に固定します")
    @app_commands.describe(
        content="本文（テキスト）",
        title="タイトル",
        description="Embedの説明文（^n で改行）",
        color="カラーコード（例: 1DA1F2）",
        image="添付画像",
        thumb="サムネイルURL",
        btn_label="ボタンの文字",
        btn_url="ボタンのURL"
    )
    async def set_pin(self, interaction: discord.Interaction, 
                      content: str = None, 
                      title: str = None, 
                      description: str = None, 
                      color: str = "5865F2", 
                      image: discord.Attachment = None, 
                      thumb: str = None, 
                      btn_label: str = None, 
                      btn_url: str = None):
        
        await interaction.response.defer(ephemeral=True)
        
        if not any([content, title, description, image]):
            return await interaction.followup.send("❌ 固定する内容がありません。")

        img_bytes = await image.read() if image else None
        
        self.pins[interaction.channel_id] = {
            "msg_id": None,
            "txt": content,
            "title": title,
            "desc": description,
            "color": color,
            "img": img_bytes,
            "thumb": thumb,
            "btn_l": btn_label,
            "btn_u": btn_url
        }

        self.save_data()
        await self.republish(interaction.channel_id)
        await interaction.followup.send(f"✅ {interaction.channel.mention} でリッチピン固定を開始しました。")

    @app_commands.command(name="list", description="【管理者】固定中のチャンネル一覧を表示します")
    async def list_pins(self, interaction: discord.Interaction):
        sticky = self.bot.get_cog("StickyCog")
        panels = sticky.panels_in(interaction.guild_id) if sticky else []  # 自己紹介パネルなどBOTのパネル
        if not self.pins and not panels:
            return await interaction.response.send_message("現在固定中のメッセージはありません。", ephemeral=True)

        lines = [f"・<#{cid}>" for cid in self.pins.keys()] + [f"・<#{cid}>（{label}）" for cid, label in panels]
        embed = discord.Embed(title="📌 固定中リスト", description="\n".join(lines), color=0x5865F2)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="remove", description="【管理者】指定したチャンネルの固定を解除します")
    async def remove_pin(self, interaction: discord.Interaction, channel: discord.TextChannel):
        if channel.id not in self.pins:
            sticky = self.bot.get_cog("StickyCog")
            if sticky and await sticky.unpin(channel.id):
                return await interaction.response.send_message(f"✅ {channel.mention} のパネルのピン止めを解除しました。", ephemeral=True)
            return await interaction.response.send_message("そのチャンネルは固定されていません。", ephemeral=True)
        
        data = self.pins[channel.id]
        if data["msg_id"]:
            try:
                msg = await channel.fetch_message(data["msg_id"])
                await msg.delete()
            except: pass
        
        del self.pins[channel.id]
        self.save_data()
        await interaction.response.send_message(f"✅ {channel.mention} の固定を解除しました。", ephemeral=True)

async def setup(bot):
    await bot.add_cog(PinCog(bot))