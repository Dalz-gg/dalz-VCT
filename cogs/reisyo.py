import discord
from discord.ext import commands
from economy.emojis import pe

class CynicismDetector(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        
        # 検知する冷笑系ワードのリスト（後からここに追加・変更可能です）
        self.cynical_words = [
            "うお",
            "うぉ",
            "どわー",
            "ったく",
            "かっこよ",
            "えぐー",
            "冗談ですやん",
            "ど、どした",
            "必死やん" ,
            "ちょ" ,
            "おもろいなあ"
        ]
        
        # 付与するリアクション絵文字
        self.reaction_emoji = None  # 送るときにBOTのアプリ絵文字（alert）を使う

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        # Bot自身のメッセージや他のBotのメッセージには反応しないようにする
        if message.author.bot:
            return

        # メッセージの中に冷笑ワードが含まれているかチェック
        for word in self.cynical_words:
            if word in message.content:
                try:
                    # 1. 指定されたリアクションをつける
                    await message.add_reaction(self.reaction_emoji or pe("alert") or "❗")
                    
                    # 2. メンション付きで返信する
                    reply_msg = f"🚨{message.author.mention} 冷笑を検知しました\n熱血で生きろや　燃やしたろか？🔥"
                    await message.reply(reply_msg)
                    
                except discord.HTTPException as e:
                    print(f"冷笑検知機能エラー: {e}")
                
                # 1つのメッセージに複数の対象ワードが入っていた場合でも、
                # 1回だけ反応するようにここで処理を終了（ループを抜ける）します
                break

async def setup(bot):
    await bot.add_cog(CynicismDetector(bot))
