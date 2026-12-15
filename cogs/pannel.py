import discord
from discord import app_commands, ui
from discord.ext import commands
import io
import json
import os
import base64
from typing import Optional

# 保存先パス
PANEL_DATA_PATH = "data/panels.json"

# --- 永続的なロール付与ボタンクラス ---
class RoleButton(ui.Button):
    def __init__(self, label, role_id):
        # custom_idを固定して再起動に対応
        super().__init__(
            label=label, 
            style=discord.ButtonStyle.secondary, # 灰色
            custom_id=f"role_btn:{role_id}"
        )
        self.role_id = int(role_id)

    async def callback(self, interaction: discord.Interaction):
        role = interaction.guild.get_role(self.role_id)
        if not role:
            return await interaction.response.send_message("❌ ロールが見つかりません。", ephemeral=True)

        try:
            if role in interaction.user.roles:
                await interaction.user.remove_roles(role)
                await interaction.response.send_message(f"❌ **{role.name}** を解除しました。", ephemeral=True)
            else:
                await interaction.user.add_roles(role)
                await interaction.response.send_message(f"✅ **{role.name}** を付与しました。", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message("❌ BOTの権限不足です。BOTの役職を対象ロールより上に移動させてください。", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ エラーが発生しました: {e}", ephemeral=True)

# --- 役職確認ボタンクラス (🔍 調べる ボタン) ---
class CheckRoleButton(ui.Button):
    def __init__(self, cog):
        super().__init__(
            label="調べる",
            emoji="🔍",
            style=discord.ButtonStyle.primary, # 青色
            custom_id="check_role_status_btn"
        )
        self.cog = cog

    async def callback(self, interaction: discord.Interaction):
        # 保存された設定からこのメッセージの情報を取得
        conf = self.cog.panel_configs.get(str(interaction.message.id))
        if not conf:
            return await interaction.response.send_message("❌ パネルデータが見つかりません。", ephemeral=True)

        buttons = conf.get("buttons", [])
        lines = []
        for btn in buttons:
            role = interaction.guild.get_role(btn["role_id"])
            if not role:
                lines.append(f"不明な役職 ({btn['label']}): ❓")
                continue
            
            # 所持状況に応じて絵文字を変更
            status = "✅ 持っています" if role in interaction.user.roles else "❌ 持っていません"
            lines.append(f"{role.mention}: {status}")

        embed = discord.Embed(
            title="🔍 あなたの役職所持状況",
            description="\n".join(lines),
            color=0x3498db
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

class PanelCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        # 構造: { メッセージID: { config } }
        self.panel_configs = self.load_data()

    def save_data(self):
        os.makedirs(os.path.dirname(PANEL_DATA_PATH), exist_ok=True)
        with open(PANEL_DATA_PATH, "w", encoding="utf-8") as f:
            json.dump(self.panel_configs, f, indent=4, ensure_ascii=False)

    def load_data(self):
        if not os.path.exists(PANEL_DATA_PATH):
            return {}
        try:
            with open(PANEL_DATA_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            return {}

    @commands.Cog.listener()
    async def on_ready(self):
        """起動時に保存された全てのパネルのViewを再登録する"""
        count = 0
        for msg_id, config in self.panel_configs.items():
            buttons = config.get("buttons", [])
            view = ui.View(timeout=None)
            for btn in buttons:
                view.add_item(RoleButton(label=btn["label"], role_id=btn["role_id"]))
            
            # 🔍ボタンが必要な設定なら追加
            if config.get("help", False):
                view.add_item(CheckRoleButton(self))
            
            self.bot.add_view(view)
            count += 1
        print(f"[Panel] {count} 個のパネルを復旧しました。")

    # --- パネル作成コマンド ---
    @app_commands.command(name="panel_create", description="【管理者】再起動しても使えるロールパネルを作成します")
    @app_commands.describe(
        title="タイトル", description="本文（/n で改行）", 
        role_ids="ロールID/メンション（カンマ区切り）", labels="ボタン文字（カンマ区切り）",
        color="カラーコード", help="役職確認ボタン（🔍）を追加するか", image="添付画像"
    )
    @app_commands.default_permissions(administrator=True)
    async def panel_create(self, interaction: discord.Interaction, 
                           title: str, description: str, role_ids: str, labels: str, 
                           color: str = "5865F2", help: bool = False, image: discord.Attachment = None):
        
        await interaction.response.defer(ephemeral=True)

        try:
            raw_roles = [r.strip() for r in role_ids.replace("<@&", "").replace(">", "").split(",")]
            raw_labels = [l.strip() for l in labels.split(",")]

            if len(raw_roles) != len(raw_labels):
                raise ValueError(f"ロールの数({len(raw_roles)})とラベルの数({len(raw_labels)})が一致しません。")

            try:
                color_val = int(color.replace("#", ""), 16)
            except:
                color_val = 0x5865F2

            embed = discord.Embed(title=title, description=description.replace("/n", "\n"), color=color_val)
            
            img_payload = None
            file = None
            if image:
                img_payload = base64.b64encode(await image.read()).decode('utf-8')
                file = discord.File(io.BytesIO(base64.b64decode(img_payload)), filename="panel.png")
                embed.set_image(url="attachment://panel.png")

            view = ui.View(timeout=None)
            btn_data = []
            for r_id, label in zip(raw_roles, raw_labels):
                try:
                    rid = int(r_id)
                    view.add_item(RoleButton(label=label, role_id=rid))
                    btn_data.append({"label": label, "role_id": rid})
                except: continue

            if not btn_data:
                raise ValueError("有効なロールIDが1つもありませんでした。")

            # ヘルプボタンの追加
            if help:
                view.add_item(CheckRoleButton(self))

            msg = await interaction.channel.send(embed=embed, file=file if file else None, view=view)

            self.panel_configs[str(msg.id)] = {
                "title": title, "desc": description, "color": color,
                "buttons": btn_data, "help": help, "img_b64": img_payload
            }
            self.save_data()
            await interaction.followup.send(f"✅ パネルを作成しました。(ID: `{msg.id}`)", ephemeral=True)

        except Exception as e:
            await interaction.followup.send(f"❌ エラーが発生しました: {e}", ephemeral=True)

    # --- パネル編集コマンド ---
    @app_commands.command(name="panel_edit", description="【管理者】既存のロールパネルの内容やボタンを編集します")
    @app_commands.describe(message_id="編集したいパネルのメッセージID", title="タイトル", description="本文", 
                           role_ids="ロールID列", labels="ラベル列", color="色", help="役職確認ボタン（🔍）の有無", image="画像")
    @app_commands.default_permissions(administrator=True)
    async def panel_edit(self, interaction: discord.Interaction, message_id: str, 
                         title: Optional[str] = None, description: Optional[str] = None, 
                         role_ids: Optional[str] = None, labels: Optional[str] = None, 
                         color: Optional[str] = None, help: Optional[bool] = None, image: Optional[discord.Attachment] = None):
        
        await interaction.response.defer(ephemeral=True)

        try:
            if message_id not in self.panel_configs:
                raise ValueError("保存されたデータにそのメッセージIDが見つかりません。")

            conf = self.panel_configs[message_id]
            msg = await interaction.channel.fetch_message(int(message_id))

            # 値の更新
            if title: conf["title"] = title
            if description: conf["desc"] = description
            if color: conf["color"] = color
            if help is not None: conf["help"] = help

            # ボタンの更新
            if role_ids and labels:
                raw_roles = [r.strip() for r in role_ids.replace("<@&", "").replace(">", "").split(",")]
                raw_labels = [l.strip() for l in labels.split(",")]
                if len(raw_roles) != len(raw_labels):
                    raise ValueError("ロールとラベルの数が一致しません。")
                conf["buttons"] = [{"label": lb, "role_id": int(rid)} for rid, lb in zip(raw_roles, raw_labels) if rid.isdigit()]

            # Embed再構築
            color_val = int(conf["color"].replace("#", ""), 16)
            embed = discord.Embed(title=conf["title"], description=conf["desc"].replace("/n", "\n"), color=color_val)
            
            file = None
            if image:
                conf["img_b64"] = base64.b64encode(await image.read()).decode('utf-8')
                file = discord.File(io.BytesIO(base64.b64decode(conf["img_b64"])), filename="panel_edit.png")
                embed.set_image(url="attachment://panel_edit.png")
            elif conf.get("img_b64"):
                file = discord.File(io.BytesIO(base64.b64decode(conf["img_b64"])), filename="panel_old.png")
                embed.set_image(url="attachment://panel_old.png")

            view = ui.View(timeout=None)
            for btn in conf["buttons"]:
                view.add_item(RoleButton(label=btn["label"], role_id=btn["role_id"]))
            
            # ヘルプボタンの再構築
            if conf.get("help", False):
                view.add_item(CheckRoleButton(self))

            # 編集実行
            await msg.edit(embed=embed, attachments=[file] if file else [], view=view)
            
            self.save_data()
            self.bot.add_view(view) # 新しいViewを登録
            await interaction.followup.send("✅ パネルを更新しました。", ephemeral=True)

        except Exception as e:
            await interaction.followup.send(f"❌ 編集に失敗しました: {e}", ephemeral=True)

async def setup(bot):
    await bot.add_cog(PanelCog(bot))
