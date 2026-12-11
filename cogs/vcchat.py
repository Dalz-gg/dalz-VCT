import discord
from discord.ext import commands, tasks
from discord import app_commands
import datetime
from economy import settings
from economy.emojis import e as em

class VcManagerCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.auto_clear_vcs.start()

    def cog_unload(self):
        self.auto_clear_vcs.cancel()

    # ==========================================
    # 🕒 毎日朝5時の自動削除タスク
    # ==========================================
    # 日本時間（JST）のタイムゾーンを設定
    JST = datetime.timezone(datetime.timedelta(hours=9))
    TARGET_TIME = datetime.time(hour=5, minute=0, tzinfo=JST)

    @tasks.loop(time=TARGET_TIME)
    async def auto_clear_vcs(self):
        # Botが参加している全サーバーのボイスチャンネルを対象にループ（ログはサーバーごとに送る）
        for guild in self.bot.guilds:
            total_deleted = 0
            cleared_channels = []
            for vc in guild.voice_channels:
                try:
                    # パフォーマンスとDiscord APIの制限を考慮し、直近1000件を対象にパージ
                    deleted = await vc.purge(limit=1000)
                    if deleted and len(deleted) > 0:
                        total_deleted += len(deleted)
                        cleared_channels.append(vc.name)
                except discord.Forbidden:
                    print(f"権限不足: {vc.name} のメッセージを削除できませんでした。")
                except Exception as e:
                    print(f"VC削除エラー ({vc.name}): {e}")

            # ログチャンネル（/settings channel の vc_log_channel）が取得できた場合のみEmbedを送信
            log_channel = await settings.channel(guild, "vc_log_channel")
            if not log_channel:
                continue
            embed = discord.Embed(
                title=f"{em('trash')}VCチャット自動削除ログ",
                description="朝5時の自動削除タスクが完了しました。",
                color=discord.Color.green(),
                timestamp=discord.utils.utcnow()
            )

            if total_deleted > 0:
                embed.add_field(name="削除したメッセージ総数", value=f"**{total_deleted}** 件", inline=False)

                # チャンネル名リストがEmbedの文字数制限(1024文字)を超えないように処理
                ch_list = "、".join(cleared_channels)
                if len(ch_list) > 1024:
                    ch_list = ch_list[:1020] + "..."
                embed.add_field(name="対象チャンネル", value=ch_list, inline=False)
            else:
                embed.description = "削除対象のメッセージはありませんでした。"

            try:
                await log_channel.send(embed=embed)
            except Exception as e:
                print(f"VCログ送信エラー ({guild.id}): {e}")

    @auto_clear_vcs.before_loop
    async def before_auto_clear(self):
        # Botの準備が完了するまでタスクの実行を待機
        await self.bot.wait_until_ready()

    # ==========================================
    # 🛠️ 管理者用 手動一括削除コマンド
    # ==========================================
    @app_commands.command(name="clear_vc", description="VCチャンネルのメッセージを一括削除します")
    @app_commands.describe(channel="対象のVCチャンネル (指定しない場合はサーバー内の全VCを対象)")
    @app_commands.default_permissions(administrator=True)
    async def clear_vc_cmd(self, interaction: discord.Interaction, channel: discord.VoiceChannel = None):
        # 削除処理に時間がかかる可能性があるため、deferで待機状態にする
        await interaction.response.defer(ephemeral=True)
        
        total_deleted = 0
        cleared_channels = []

        try:
            # チャンネルが指定されている場合はそのチャンネルのみ削除
            if channel:
                deleted = await channel.purge(limit=1000)
                if deleted:
                    total_deleted += len(deleted)
                    cleared_channels.append(channel.name)
            # 指定されていない場合はサーバー内の全VCを削除
            else:
                for vc in interaction.guild.voice_channels:
                    deleted = await vc.purge(limit=1000)
                    if deleted and len(deleted) > 0:
                        total_deleted += len(deleted)
                        cleared_channels.append(vc.name)
            
            embed = discord.Embed(
                title=f"{em('trash')}VCチャット手動削除完了",
                color=discord.Color.blue()
            )
            
            if total_deleted > 0:
                embed.description = f"**{total_deleted}** 件のメッセージを削除しました。"
                ch_list = "、".join(cleared_channels)
                if len(ch_list) > 1024:
                    ch_list = ch_list[:1020] + "..."
                embed.add_field(name="対象チャンネル", value=ch_list)
            else:
                embed.description = "削除できるメッセージがありませんでした。"
                
            await interaction.followup.send(embed=embed)
            
        except discord.Forbidden:
            await interaction.followup.send(f"{em('cross')}エラー: メッセージを管理する権限がありません。")
        except Exception as e:
            await interaction.followup.send(f"{em('cross')}エラーが発生しました: {e}")


async def setup(bot):
    await bot.add_cog(VcManagerCog(bot))