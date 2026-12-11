import discord
from discord.ext import commands
import asyncio
import os

from dotenv import load_dotenv

load_dotenv()  # .env のトークンなどを読み込む（Cogより先）

from economy import emojis

class MyBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True

        super().__init__(
            command_prefix="!",
            intents=intents
        )

    async def setup_hook(self):
        # BOT専用のカスタム絵文字を先に読み込む（パネルやボタンを作るときに使うため、Cogより先）
        try:
            await emojis.sync(self)
            print("成功: カスタム絵文字を読み込みました")
        except discord.DiscordException as e:
            print(f"失敗: カスタム絵文字の登録に失敗しました（絵文字なしで動きます）\n{e}")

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
