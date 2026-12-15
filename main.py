import discord
from discord import app_commands
from discord.ext import commands
import asyncio
import os

from dotenv import load_dotenv

load_dotenv()  # .env のトークンなどを読み込む（Cogより先）

from economy import emojis, features, shop_admin


class Tree(app_commands.CommandTree):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # ダッシュボードで OFF にした機能のコマンドは、そのサーバーでは使えない
        return not await features.deny(interaction, features.feature_of_command(interaction.command))


class MyBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True

        super().__init__(
            command_prefix="!",
            intents=intents,
            tree_cls=Tree,
        )

    async def setup_hook(self):
        # BOT専用のカスタム絵文字を先に読み込む（パネルやボタンを作るときに使うため、Cogより先）
        try:
            await emojis.sync(self)
            print("成功: カスタム絵文字を読み込みました")
        except discord.DiscordException as e:
            print(f"失敗: カスタム絵文字の登録に失敗しました（絵文字なしで動きます）\n{e}")

        # ショップの画像の場所を、このサーバーで読める形に直す（別のPCから移したデータ向け）
        try:
            r = await shop_admin.repair_assets()
            if any(r.values()):
                print(f"ショップ画像: 場所を直した {r['fixed']} 件・作り直した {r['regenerated']} 件・見つからない {r['missing']} 件")
        except Exception as e:
            print(f"失敗: ショップ画像の確認中にエラーが発生しました\n{e}")

        # cogsディレクトリ内のファイルを走査
        for filename in os.listdir('./cogs'):
            # .pyファイルで、かつアンダースコアで始まらないものを対象にする
            if filename.endswith('.py') and not filename.startswith('_'):
                cog_name = f'cogs.{filename[:-3]}'
                try:
                    await self.load_extension(cog_name)
                    print(f'成功: {cog_name} を読み込みました')
                except Exception as e:
                    print(f'失敗: {cog_name} の読み込み中にエラーが発生しました\n{e}')

        # スラッシュコマンドを同期
        await self.tree.sync()
        print("スラッシュコマンドの同期が完了しました。")

bot = MyBot()

@bot.event
async def on_ready():
    print(f'Logged in as {bot.user} (ID: {bot.user.id})')
    print('------')

async def main():
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise SystemExit("DISCORD_TOKEN が設定されていません。.env.example を見て .env を作ってください。")
    async with bot:
        await bot.start(token)

if __name__ == "__main__":
    asyncio.run(main())
