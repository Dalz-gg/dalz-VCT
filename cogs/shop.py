import discord
from discord import app_commands
from discord.ext import commands

from economy import config, shop_admin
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
                disabled=not item or owned or not self.stats["wallet"] or self.stats["dp"] < item["price"]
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
        if self.stats["wallet"]:
            lines.append(f"**所持FP** : {self.stats['dp']:,} {P}")
        else:
            lines.append(f"{e('alert')}財布を作成すると購入できるようになります。")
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
            elif self.stats["wallet"] and self.stats["dp"] < item["price"]:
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
        result = await EconomyDB.purchase(interaction.guild_id, interaction.user.id, item["id"])
        if result.ok:
            interaction.client.dispatch("economy_activity", interaction.user, interaction.channel, True)
        await self.reload_state()
        note = f"{e('check')}**{item['name']}** を購入しました！「装備する」でカードに反映できます。" if result.ok else f"{e('cross')}{result.message}"
        await self.refresh(interaction, preview=True, note=note)

    async def on_equip(self, interaction: discord.Interaction):
        item_id = None if self.selected == "default" else self.selected
        if item_id is not None and item_id not in self.owned:
            return await interaction.response.send_message(f"{e('cross')}このアイテムを所持していません。", ephemeral=True)
        await EconomyDB.equip(interaction.guild_id, interaction.user.id, self.kind, item_id)
        interaction.client.dispatch("economy_activity", interaction.user, interaction.channel, True)
        interaction.client.dispatch("profile_updated", interaction.guild, interaction.user.id)  # 自己紹介カードも着せ替え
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

    admin = app_commands.Group(name="shop_admin", description="管理者用: ショップ商品の管理", default_permissions=discord.Permissions(administrator=True))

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

    # --- 管理者: 商品登録 ---
    async def item_autocomplete(self, interaction: discord.Interaction, current: str):
        items = await EconomyDB.list_items(interaction.guild_id, active_only=False)
        choices = []
        for item in items:
            label = f"#{item['id']} {item_label(item, icon=False)} ({item['price']} FP){'' if item['active'] else ' [販売停止]'}"
            if current.lower() in label.lower():
                choices.append(app_commands.Choice(name=label[:100], value=str(item["id"])))
        return choices[:25]

    @admin.command(name="add_background", description="背景画像を商品として登録します（1200x640に自動で切り抜き）")
    @app_commands.describe(name="商品名", price="価格(FP)", image="背景画像", description="説明（任意）")
    async def add_background(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 50],
                             price: app_commands.Range[int, 0], image: discord.Attachment, description: app_commands.Range[str, 0, 80] = None):
        if not (image.content_type or "").startswith("image/"):
            return await interaction.response.send_message(f"{e('cross')}画像ファイルを添付してください。", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        try:
            item_id = await shop_admin.add_background(interaction.guild_id, name, price, description, await image.read())
        except shop_admin.ShopError as err:
            return await interaction.followup.send(f"{e('cross')}{err}", ephemeral=True)
        await interaction.followup.send(f"{e('check')}背景 **{name}**（#{item_id} / {price:,} FP）を登録しました。", ephemeral=True)

    @admin.command(name="add_font", description="フォントファイル(.ttf/.otf)を商品として登録します")
    @app_commands.describe(name="商品名", price="価格(FP)", font_file="フォントファイル", description="説明（任意）")
    async def add_font(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 50],
                       price: app_commands.Range[int, 0], font_file: discord.Attachment, description: app_commands.Range[str, 0, 80] = None):
        await interaction.response.defer(ephemeral=True)
        try:
            item_id, has_japanese = await shop_admin.add_font(interaction.guild_id, name, price, description,
                                                               font_file.filename, await font_file.read())
        except shop_admin.ShopError as err:
            return await interaction.followup.send(f"{e('cross')}{err}", ephemeral=True)
        warn = "" if has_japanese else f"\n{e('alert')}このフォントは日本語（かな・漢字）を含まないため、日本語部分はデフォルトフォントで表示されます。"
        await interaction.followup.send(f"{e('check')}フォント **{name}**（#{item_id} / {price:,} FP）を登録しました。{warn}\n-# フォントのライセンスが再配布・商用利用に問題ないか確認してください。", ephemeral=True)

    @admin.command(name="add_title", description="称号を商品として登録します")
    @app_commands.describe(text="カードに表示する称号", price="価格(FP)", description="説明（任意）")
    async def add_title(self, interaction: discord.Interaction, text: app_commands.Range[str, 1, 30],
                        price: app_commands.Range[int, 0], description: app_commands.Range[str, 0, 80] = None):
        item_id = await shop_admin.add_title(interaction.guild_id, text, price, description)
        await interaction.response.send_message(f"{e('check')}称号 **{text}**（#{item_id} / {price:,} FP）を登録しました。", ephemeral=True)

    @admin.command(name="add_color", description="テーマカラー（リング・バー・称号の色）を商品として登録します")
    @app_commands.describe(name="商品名", price="価格(FP)", color="カラーコード（例: #5DE2FF）", description="説明（任意）")
    async def add_color(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 50],
                        price: app_commands.Range[int, 0], color: str, description: app_commands.Range[str, 0, 80] = None):
        try:
            value = shop_admin.normalize_color(color)
        except shop_admin.ShopError as err:
            return await interaction.response.send_message(f"{e('cross')}{err}", ephemeral=True)
        item_id = await EconomyDB.add_item(interaction.guild_id, "color", name, price, description, value=value)
        await interaction.response.send_message(f"{e('check')}テーマカラー **{name}** `{value}`（#{item_id} / {price:,} FP）を登録しました。", ephemeral=True)

    @admin.command(name="edit", description="商品の価格・名前・説明・販売状態を変更します")
    @app_commands.describe(item="対象の商品", price="新しい価格", name="新しい名前", description="新しい説明", on_sale="販売中にするか")
    @app_commands.autocomplete(item=item_autocomplete)
    async def edit_item(self, interaction: discord.Interaction, item: str, price: app_commands.Range[int, 0] = None,
                        name: app_commands.Range[str, 1, 50] = None, description: app_commands.Range[str, 0, 80] = None, on_sale: bool = None):
        target = await EconomyDB.get_item(interaction.guild_id, int(item)) if item.isdigit() else None
        if not target:
            return await interaction.response.send_message(f"{e('cross')}商品が見つかりません。", ephemeral=True)
        fields = {"price": price, "name": name, "description": description, "active": None if on_sale is None else int(on_sale)}
        if target["kind"] == "title" and name:
            fields["value"] = name
        await EconomyDB.update_item(interaction.guild_id, target["id"], **fields)
        await interaction.response.send_message(f"{e('check')}#{target['id']} {item_label(target)} を更新しました。", ephemeral=True)

    @admin.command(name="give", description="商品をメンバーにプレゼントします（イベント報酬など）")
    @app_commands.describe(item="プレゼントする商品", member="受け取るメンバー")
    @app_commands.autocomplete(item=item_autocomplete)
    async def give_item(self, interaction: discord.Interaction, item: str, member: discord.Member):
        target = await EconomyDB.get_item(interaction.guild_id, int(item)) if item.isdigit() else None
        if not target:
            return await interaction.response.send_message(f"{e('cross')}商品が見つかりません。", ephemeral=True)
        added = await EconomyDB.give_item(interaction.guild_id, member.id, target["id"])
        if added:
            await EconomyDB.log_admin(interaction.guild_id, interaction.user.id, member.id, "アイテム", f"アイテム「{target['name']}」をプレゼント")
        msg = f"{e('gift')}{member.mention} に {item_label(target)} をプレゼントしました。" if added else f"{e('alert')}すでに所持しています。"
        await interaction.response.send_message(msg, ephemeral=True)

    @admin.command(name="list", description="登録済みの商品一覧（販売停止中も含む）")
    async def list_items(self, interaction: discord.Interaction):
        items = await EconomyDB.list_items(interaction.guild_id, active_only=False)
        if not items:
            return await interaction.response.send_message("商品がありません。`/shop_admin seed` でスターター商品を登録できます。", ephemeral=True)
        lines = [
            f"`#{i['id']}` {item_label(i)} — {i['price']:,} FP{'' if i['active'] else ' ~~販売停止~~'}"
            for i in items
        ]
        text = "\n".join(lines)
        if len(text) > 4000:
            text = text[:3990] + "\n…"
        await interaction.response.send_message(embed=discord.Embed(title=f"{e('cart')}商品一覧", description=text, color=0xFF4655), ephemeral=True)

    @admin.command(name="seed", description="スターター商品（背景5・称号6・カラー5）をまとめて登録します")
    async def seed(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        added = await shop_admin.seed_starter_items(interaction.guild_id)
        await interaction.followup.send(
            f"{e('check')}スターター商品を {added} 個登録しました。\nフォントは `/shop_admin add_font` でフォントファイルを添付して登録してください。",
            ephemeral=True
        )


async def setup(bot):
    await bot.add_cog(ShopCog(bot))
