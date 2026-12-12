import discord  
from discord import app_commands  
from discord.ext import commands  
import json  
import os  
  
# 保存先パス  
THREAD_DATA_PATH = "data/thread_channels.json"  
  
class ThreadCog(commands.Cog):  
    def __init__(self, bot):  
        self.bot = bot  
        self.configs = self.load_data()  
  
    def save_data(self):  
        os.makedirs(os.path.dirname(THREAD_DATA_PATH), exist_ok=True)  
        with open(THREAD_DATA_PATH, "w", encoding="utf-8") as f:  
            json.dump(self.configs, f, indent=4, ensure_ascii=False)  
  
    def load_data(self):  
        if not os.path.exists(THREAD_DATA_PATH):  
            return {}  
        try:  
            with open(THREAD_DATA_PATH, "r", encoding="utf-8") as f:  
                return json.load(f)  
        except:  
            return {}  
  
    # --- 自動スレッド作成イベント ---  
    @commands.Cog.listener()  
    async def on_message(self, message):  
        # サーバー外メッセージは無視  
        if not message.guild:  
            return  
          
        # 監視対象のチャンネルかチェック  
        cid = str(message.channel.id)  
        if cid in self.configs:  
            # すでにスレッドが作成されているメッセージ（返信など）や、スレッド内メッセージは無視  
            if isinstance(message.channel, discord.Thread):  
                return  
              
            thread_name = self.configs[cid]  
            try:  
                # メッセージに対してスレッドを作成  
                await message.create_thread(name=thread_name)  
            except Exception as e:  
                print(f"[Thread] スレッド作成失敗: {e}")  
  
    # --- 設定コマンド ---  
    @app_commands.command(name="thread_setup", description="指定したチャンネルを自動スレッドチャンネルに設定します")  
    @app_commands.describe(channel="対象チャンネル", name="作成されるスレッドの名前")  
    @app_commands.default_permissions(administrator=True)  
    async def thread_setup(self, interaction: discord.Interaction, channel: discord.TextChannel, name: str):  
        self.configs[str(channel.id)] = name  
        self.save_data()  
          
        embed = discord.Embed(  
            title="✅ 自動スレッド設定完了",  
            description=f"チャンネル: {channel.mention}\nスレッド名: **{name}**\n\n以後、このチャンネルの全メッセージに自動でスレッドが作成されます。",  
            color=0x2ecc71  
        )  
        await interaction.response.send_message(embed=embed)  
  
    # --- 解除コマンド ---  
    @app_commands.command(name="thread_delete", description="自動スレッド設定を解除します")  
    @app_commands.describe(channel="解除するチャンネル")  
    @app_commands.default_permissions(administrator=True)  
    async def thread_delete(self, interaction: discord.Interaction, channel: discord.TextChannel):  
        cid = str(channel.id)  
        if cid in self.configs:  
            del self.configs[cid]  
            self.save_data()  
            await interaction.response.send_message(f"✅ {channel.mention} の自動スレッド設定を解除しました。")  
        else:  
            await interaction.response.send_message(f"❌ {channel.mention} は設定されていません。", ephemeral=True)  
  
    # --- リスト表示コマンド ---  
    @app_commands.command(name="thread_list", description="自動スレッド設定されているチャンネル一覧を表示します")  
    async def thread_list(self, interaction: discord.Interaction):  
        if not self.configs:  
            return await interaction.response.send_message("現在、自動スレッド設定されているチャンネルはありません。", ephemeral=True)  
  
        lines = []  
        for cid, tname in self.configs.items():  
            channel = self.bot.get_channel(int(cid))  
            channel_name = channel.mention if channel else f"不明なチャンネル(`{cid}`)"  
            lines.append(f"{channel_name} → 名前: **{tname}**")  
  
        embed = discord.Embed(  
            title="📋 自動スレッド設定リスト",  
            description="\n".join(lines),  
            color=0x3498db  
        )  
        await interaction.response.send_message(embed=embed)  
  
async def setup(bot):  
    await bot.add_cog(ThreadCog(bot))  
