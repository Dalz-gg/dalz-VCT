import discord
from discord import app_commands
from discord.ext import commands

from economy import config, member_actions
from economy.db import EQUIP_COLUMNS, EconomyDB
from economy.emojis import e, pe
from economy.profile import build_profile_card

P = config.POINT_EMOJI
KIND_ICON = {"background": "image", "font": "font", "title": "tag", "color": "palette"}  # economy/emoji_art.py のキー
PAGE_SIZE = 24  # セレクトメニューは25件まで（着せ替えは「デフォルトに戻す」で1枠使う）


def item_label(item: dict, icon=True) -> str:
    """icon=False は絵文字が表示されない場所（入力候補など）用"""
    return f"{e(KIND_ICON[item['kind']])}{item['name']}" if icon else f"[{config.ITEM_KINDS[item['kind']]}] {item['name']}"


# ==========================================
# 🛒 ショップ / 着せ替え View
# ==========================================
class KindSelect(discord.ui.Select):
    def __init__(self, current):
        options = [
            discord.SelectOption(label=label, value=kind, emoji=pe(KIND_ICON[kind]), default=(kind == current))
            for kind, label in config.ITEM_KINDS.items()
        ]
        super().__init__(placeholder="カテゴリーを選択", options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        self.view.kind = self.values[0]
        self.view.page = 0
        self.view.selected = None
        await self.view.refresh(interaction)


class ItemSelect(discord.ui.Select):
    def __init__(self, view):
        options = []
        items = view.page_items()
        for item in items:
            if view.mode == "shop":
                status = "所持済み" if item["id"] in view.owned else f"{item['price']:,} FP"
            else:
                status = "装備中" if view.equipped_id() == item["id"] else "所持"
            icon = "equipped" if view.equipped_id() == item["id"] else "check" if item["id"] in view.owned else KIND_ICON[item["kind"]]
            options.append(discord.SelectOption(
                label=item["name"][:100], value=str(item["id"]), emoji=pe(icon),
                description=f"{status}｜{item['description'] or ''}"[:100],
                default=(view.selected == item["id"])
            ))
        if view.mode == "closet":
            options.insert(0, discord.SelectOption(label="デフォルトに戻す", value="default", emoji=pe("back"), default=(view.selected == "default")))
        if not options:
            options = [discord.SelectOption(label="アイテムがありません", value="none")]
        super().__init__(placeholder="アイテムを選んでプレビュー", options=options, row=1, disabled=options[0].value == "none")

    async def callback(self, interaction: discord.Interaction):
        value = self.values[0]
        self.view.selected = "default" if value == "default" else int(value)
        await self.view.refresh(interaction, preview=True)


class ShopView(discord.ui.View):
    def __init__(self, member: discord.Member, mode: str, items: list, stats: dict, owned: set):
        super().__init__(timeout=300)
        self.member = member
        self.mode = mode  # "shop" または "closet"
        self.all_items = items
        self.stats = stats
        self.owned = owned
        self.kind = "background"
        self.page = 0
        self.selected = None
        self.rebuild()

    # --- 状態 ---
    def kind_items(self):
        items = [i for i in self.all_items if i["kind"] == self.kind]
        if self.mode == "closet":
            items = [i for i in items if i["id"] in self.owned]
        return items

    def page_items(self):
        return self.kind_items()[self.page * PAGE_SIZE:(self.page + 1) * PAGE_SIZE]

    def equipped_id(self, kind=None):
        return self.stats.get(EQUIP_COLUMNS[kind or self.kind])

    def selected_item(self):
        return next((i for i in self.all_items if i["id"] == self.selected), None)

    # --- 部品の組み立て ---
    def rebuild(self):
        self.clear_items()
        self.add_item(KindSelect(self.kind))
        self.add_item(ItemSelect(self))

        item = self.selected_item()
        if self.mode == "shop":
            owned = item and item["id"] in self.owned
            buy = discord.ui.Button(
                label="購入する" if not owned else "購入済み", emoji=pe("cart"), style=discord.ButtonStyle.success, row=2,
                disabled=not item or owned or self.stats["dp"] < item["price"]
            )
            buy.callback = self.on_buy
            self.add_item(buy)
        equip = discord.ui.Button(
            label="装備する", emoji=pe("equipped"), style=discord.ButtonStyle.primary, row=2,
            disabled=not ((item and item["id"] in self.owned and self.equipped_id() != item["id"])
                          or (self.selected == "default" and self.equipped_id() is not None))
        )
        equip.callback = self.on_equip
        self.add_item(equip)

        pages = max(1, -(-len(self.kind_items()) // PAGE_SIZE))
        if pages > 1:
            prev_btn = discord.ui.Button(emoji=pe("prev") or "◀", style=discord.ButtonStyle.secondary, row=2, disabled=self.page == 0)
            next_btn = discord.ui.Button(emoji=pe("next") or "▶", style=discord.ButtonStyle.secondary, row=2, disabled=self.page >= pages - 1)
            prev_btn.callback = self.on_prev
            next_btn.callback = self.on_next
            self.add_item(prev_btn)
            self.add_item(next_btn)

    def build_embed(self, note: str = None):
        title = f"{e('cart')}DALZ SHOP" if self.mode == "shop" else f"{e('palette')}プロフィール着せ替え"
        lines = []
        lines.append(f"**所持FP** : {self.stats['dp']:,} {P}")
        lines.append(f"**カテゴリー** : {e(KIND_ICON[self.kind])}{config.ITEM_KINDS[self.kind]}")

        item = self.selected_item()
        if item:
            lines.append("")
            lines.append(f"## {item_label(item)}")
            if item["description"]:
                lines.append(f"> {item['description']}")
            lines.append(f"- **価格** : {item['price']:,} {P}")
            if item["id"] in self.owned:
                lines.append("- **状態** : " + (f"{e('equipped')}装備中" if self.equipped_id() == item["id"] else f"{e('check')}所持済み"))
            elif self.stats["dp"] < item["price"]:
                lines.append(f"- **状態** : FPが {item['price'] - self.stats['dp']:,} 足りません")
            lines.append("-# 下の画像は試着プレビューです")
        elif self.selected == "default":
            lines.append(f"\n## {e('back')}デフォルト\n-# 下の画像は試着プレビューです")
        elif not self.kind_items():
            lines.append("\n" + ("このカテゴリーの商品はまだありません。" if self.mode == "shop" else "このカテゴリーのアイテムを持っていません。`/shop` で購入できます。"))
        else:
            lines.append("\n下のメニューからアイテムを選ぶとプレビューできます。")
        if note:
            lines.append(f"\n{note}")

        embed = discord.Embed(title=title, description="\n".join(lines), color=0xFF4655)
        return embed

    async def refresh(self, interaction: discord.Interaction, preview: bool = False, note: str = None):
        self.rebuild()
        embed = self.build_embed(note)
        attachments = []
        if preview and (self.selected_item() or self.selected == "default"):
            await interaction.response.defer()
            override = {self.kind: None if self.selected == "default" else self.selected_item()}
            image = await build_profile_card(self.member, preview=override)
            attachments = [discord.File(image, filename="preview.png")]
            embed.set_image(url="attachment://preview.png")
            await interaction.edit_original_response(embed=embed, attachments=attachments, view=self)
        else:
            await interaction.response.edit_message(embed=embed, attachments=attachments, view=self)

    async def reload_state(self):
        self.stats = await EconomyDB.get_member(self.member.guild.id, self.member.id)
        self.owned = await EconomyDB.owned_item_ids(self.member.guild.id, self.member.id)

    # --- 操作 ---
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.member.id:
            await interaction.response.send_message(f"{e('cross')}これはあなたのメニューではありません。", ephemeral=True)
            return False
        return True

    async def on_buy(self, interaction: discord.Interaction):
        item = self.selected_item()
        result = await member_actions.purchase(interaction.client, interaction.user, item["id"], interaction.channel)
        await self.reload_state()
        note = f"{e('check')}**{item['name']}** を購入しました！「装備する」でカードに反映できます。" if result.ok else f"{e('cross')}{result.message}"
        await self.refresh(interaction, preview=True, note=note)

    async def on_equip(self, interaction: discord.Interaction):
        item_id = None if self.selected == "default" else self.selected
        if item_id is not None and item_id not in self.owned:
            return await interaction.response.send_message(f"{e('cross')}このアイテムを所持していません。", ephemeral=True)
        await member_actions.equip(interaction.client, interaction.user, self.kind, item_id, interaction.channel)
        await self.reload_state()
        await self.refresh(interaction, preview=True, note=f"{e('check')}装備しました！ `/profile` で確認できます。")

    async def on_prev(self, interaction: discord.Interaction):
        self.page -= 1
        self.selected = None
        await self.refresh(interaction)

    async def on_next(self, interaction: discord.Interaction):
        self.page += 1
        self.selected = None
        await self.refresh(interaction)


# ==========================================
# 🛍️ Shop Cog
# ==========================================
class ShopCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def _open(self, interaction: discord.Interaction, mode: str):
        if not interaction.guild:
            return await interaction.response.send_message(f"{e('cross')}サーバー内でのみ使用できます。", ephemeral=True)
        items = await EconomyDB.list_items(interaction.guild.id, active_only=(mode == "shop"))
        stats = await EconomyDB.get_member(interaction.guild.id, interaction.user.id)
        owned = await EconomyDB.owned_item_ids(interaction.guild.id, interaction.user.id)
        view = ShopView(interaction.user, mode, items, stats, owned)
        await interaction.response.send_message(embed=view.build_embed(), view=view, ephemeral=True)

    @app_commands.command(name="shop", description="FPでプロフィールカードの背景・フォント・称号・カラーを購入します")
    async def shop(self, interaction: discord.Interaction):
        await self._open(interaction, "shop")

    @app_commands.command(name="customize", description="持っているアイテムでプロフィールカードを着せ替えます")
    async def customize(self, interaction: discord.Interaction):
        await self._open(interaction, "closet")



async def setup(bot):
    await bot.add_cog(ShopCog(bot))
