import discord
from discord import app_commands, ui
from discord.ext import commands
import io
import os
import json

# --- カスタムプロフィール保存用 ---
PROFILES_PATH = "data/tweet_profiles.json"

def load_profiles():
    if os.path.exists(PROFILES_PATH):
        with open(PROFILES_PATH, "r", encoding="utf-8") as f:
            try: return json.load(f)
            except: pass
    return {}

def save_profiles(data):
    os.makedirs("data", exist_ok=True)
    with open(PROFILES_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)


class ConfirmView(ui.View):
    def __init__(self, msg_content, embed, mode, img_bytes=None, btn_label=None, btn_url=None):
        super().__init__(timeout=180)
        self.msg_content = msg_content
        self.embed = embed
        self.mode = mode
        self.img_bytes = img_bytes
        self.btn_label = btn_label
        self.btn_url = btn_url

    @ui.button(label="この内容でツイートする", style=discord.ButtonStyle.success, emoji="🚀")
    async def confirm(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.defer(ephemeral=True)

        view = None
        if self.btn_label and self.btn_url:
            view = ui.View()
            view.add_item(ui.Button(label=self.btn_label, url=self.btn_url))

        try:
            current_file = None
            kwargs = {}

            # 画像の処理
            if self.img_bytes:
                current_file = discord.File(io.BytesIO(self.img_bytes), filename="tweet_img.png")
                if self.embed:
                    self.embed.set_image(url="attachment://tweet_img.png")
                kwargs["file"] = current_file
            
            if self.embed:
                kwargs["embed"] = self.embed
            if self.msg_content:
                kwargs["content"] = self.msg_content
            if view:
                kwargs["view"] = view

            if self.mode == "BOTとして":
                await interaction.channel.send(**kwargs)
            else:
                webhooks = await interaction.channel.webhooks()
                webhook = discord.utils.get(webhooks, name="Tweet-Webhook")
                if not webhook:
                    webhook = await interaction.channel.create_webhook(name="Tweet-Webhook")

                if self.mode == "自分として":
                    kwargs["username"] = interaction.user.display_name
                    kwargs["avatar_url"] = interaction.user.display_avatar.url
                elif self.mode.startswith("custom:"):
                    profile_name = self.mode.split(":", 1)[1]
                    profiles = load_profiles()
                    kwargs["username"] = profile_name
                    if profile_name in profiles:
                        kwargs["avatar_url"] = profiles[profile_name]
                
                await webhook.send(**kwargs)

            await interaction.followup.send("✅ 送信が完了しました！", ephemeral=True)
            self.stop() # ボタンを無効化
        except Exception as e:
            await interaction.followup.send(f"❌ エラーが発生しました: {e}", ephemeral=True)

    @ui.button(label="キャンセル", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.edit_message(content="❌ キャンセルされました。", embed=None, view=None, attachments=[])


class TweetMaker(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # ==========================================
    # プロフィール管理コマンド
    # ==========================================
    tweet_profile = app_commands.Group(name="tweet_profile", description="【管理者】ツイート用のカスタムプロフィール管理",
                                      default_permissions=discord.Permissions(administrator=True))

    @tweet_profile.command(name="add", description="【管理者】ツイート用のカスタムプロフィールを追加します")
    @app_commands.describe(name="送信者として表示する名前", icon_url="アイコンのURL")
    async def add_profile(self, interaction: discord.Interaction, name: str, icon_url: str):
        profiles = load_profiles()
        profiles[name] = icon_url
        save_profiles(profiles)
        await interaction.response.send_message(f"✅ カスタムプロフィール「{name}」を追加・更新しました！", ephemeral=True)

    @tweet_profile.command(name="remove", description="【管理者】ツイート用のカスタムプロフィールを削除します")
    @app_commands.describe(name="削除するプロフィールの名前")
    async def remove_profile(self, interaction: discord.Interaction, name: str):
        profiles = load_profiles()
        if name in profiles:
            del profiles[name]
            save_profiles(profiles)
            await interaction.response.send_message(f"✅ カスタムプロフィール「{name}」を削除しました。", ephemeral=True)
        else:
            await interaction.response.send_message(f"❌ プロフィール「{name}」は見つかりません。", ephemeral=True)

    # modeのオートコンプリート機能
    async def mode_autocomplete(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        profiles = load_profiles()
        choices = [
            app_commands.Choice(name="🤖 BOTとして送信", value="BOTとして"),
            app_commands.Choice(name="👤 自分として送信", value="自分として")
        ]
        for name in profiles.keys():
            choices.append(app_commands.Choice(name=f"🎭 {name} (カスタム)", value=f"custom:{name}"))
        
        return [c for c in choices if current.lower() in c.name.lower()][:25]

    # ==========================================
    # メインコマンド群
    # ==========================================
    @app_commands.command(name="tweet", description="【管理者】ツイート風のメッセージを作成します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(
        mode="送信スタイル",
        msg_content="通常のテキストメッセージ部分（任意 /n で改行）",
        embed_desc="Embed内の本文（任意 /n で改行）",
        title="タイトル",
        url="EmbedのURL",
        color="カラーコード",
        image="添付画像",
        thumb="サムネイルURL",
        btn_label="ボタン文字",
        btn_url="ボタンURL"
    )
    @app_commands.autocomplete(mode=mode_autocomplete)
    async def tweet(self, interaction: discord.Interaction, 
                    mode: str, 
                    msg_content: str = None,
                    embed_desc: str = None, 
                    title: str = None, 
                    url: str = None,
                    color: str = "1DA1F2", 
                    image: discord.Attachment = None, 
                    thumb: str = None, 
                    btn_label: str = None, 
                    btn_url: str = None):
        
        # カラー処理
        try:
            color_val = int(color.replace("#", ""), 16)
        except:
            color_val = 0x1DA1F2

        img_bytes = None
        preview_file = None
        
        if image:
            img_bytes = await image.read()
            preview_file = discord.File(io.BytesIO(img_bytes), filename="tweet_img.png")

        # テキストの改行処理
        fixed_msg = msg_content.replace("/n", "\n") if msg_content else None
        fixed_desc = embed_desc.replace("/n", "\n") if embed_desc else None

        # Embed作成
        embed = None
        if fixed_desc or title or url or thumb or image:
            embed = discord.Embed(title=title, description=fixed_desc, url=url, color=color_val)
            
            if thumb and thumb.startswith("http"):
                embed.set_thumbnail(url=thumb)

            if preview_file:
                embed.set_image(url="attachment://tweet_img.png")

        # プレビュー送信処理
        view = ConfirmView(fixed_msg, embed, mode, img_bytes, btn_label, btn_url)
        
        preview_kwargs = {
            "content": "**【プレビュー】** 内容を確認して送信してください。\n" + (fixed_msg if fixed_msg else ""),
            "view": view,
            "ephemeral": True
        }
        if embed:
            preview_kwargs["embed"] = embed
        if preview_file:
            preview_kwargs["file"] = preview_file

        await interaction.response.send_message(**preview_kwargs)

    @app_commands.command(name="edit_tweet", description="【管理者】送信済みのツイート風メッセージを編集します")
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(
        msg_id="編集するメッセージのID",
        msg_content="通常のテキスト部分 (- で削除)",
        embed_desc="Embed内の本文 (- で削除)",
        title="タイトル (- で削除)",
        url="EmbedのURL (- で削除)",
        color="カラーコード",
        thumb="サムネイルURL (- で削除)",
        btn_label="ボタン文字 (- で削除)",
        btn_url="ボタンURL (- で削除)"
    )
    async def edit_tweet(self, interaction: discord.Interaction, 
                         msg_id: str,
                         msg_content: str = None, 
                         embed_desc: str = None, 
                         title: str = None, 
                         url: str = None,
                         color: str = None, 
                         thumb: str = None, 
                         btn_label: str = None, 
                         btn_url: str = None):
        
        await interaction.response.defer(ephemeral=True)
        
        try:
            msg_id_int = int(msg_id)
            message = None
            webhook = None
            
            try:
                message = await interaction.channel.fetch_message(msg_id_int)
            except discord.NotFound:
                pass

            if message and message.webhook_id:
                webhooks = await interaction.channel.webhooks()
                webhook = discord.utils.get(webhooks, id=message.webhook_id)
                if not webhook:
                    return await interaction.followup.send("❌ 対象のWebhookが見つかりません。")
            elif not message:
                return await interaction.followup.send("❌ メッセージが見つかりません。対象のメッセージと同じチャンネルで実行してください。")

            if message.author != self.bot.user and not webhook:
                return await interaction.followup.send("❌ このBOTが送信したメッセージではありません。")

            edit_kwargs = {}
            
            if msg_content is not None:
                if msg_content == "-":
                    edit_kwargs["content"] = None
                else:
                    edit_kwargs["content"] = msg_content.replace("/n", "\n")

            embed = message.embeds[0] if message.embeds else discord.Embed(color=0x1DA1F2)
            
            if title is not None:
                embed.title = None if title == "-" else title
            if embed_desc is not None:
                embed.description = None if embed_desc == "-" else embed_desc.replace("/n", "\n")
            if url is not None:
                embed.url = None if url == "-" else url
            if color is not None:
                try:
                    embed.color = int(color.replace("#", ""), 16)
                except:
                    pass
            if thumb is not None:
                if thumb == "-":
                    embed.set_thumbnail(url=None)
                else:
                    embed.set_thumbnail(url=thumb)
            
            edit_kwargs["embed"] = embed

            if btn_label or btn_url:
                current_label = btn_label
                current_url = btn_url
                
                if message.components:
                    try:
                        old_btn = message.components[0].children[0]
                        if not current_label: current_label = old_btn.label
                        if not current_url: current_url = old_btn.url
                    except:
                        pass
                
                if current_label == "-" or current_url == "-":
                    edit_kwargs["view"] = None
                elif current_label and current_url:
                    new_view = ui.View()
                    new_view.add_item(ui.Button(label=current_label, url=current_url))
                    edit_kwargs["view"] = new_view

            if webhook:
                await webhook.edit_message(msg_id_int, **edit_kwargs)
            else:
                await message.edit(**edit_kwargs)

            await interaction.followup.send("✅ メッセージを編集しました！", ephemeral=True)
            
        except ValueError:
            await interaction.followup.send("❌ 無効なメッセージIDです。数字のみを入力してください。", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ エラーが発生しました: {e}", ephemeral=True)

async def setup(bot):
    await bot.add_cog(TweetMaker(bot))
