"""Apex のランダム（レジェンド・武器・マップをランダムに選ぶ）。

名前はゲームの日本語版の正式な名前（訳さない）。英語名は小さく添える。
画像はリンクで出す（リポジトリには入れない）:
- レジェンド・マップ: EA の公式サイト（ea.com/ja のキャラクター・マップのページ）の画像
- 武器: Apex Legends Wiki（apexlegends.fandom.com）の標準の見た目の画像
新しいレジェンド・武器・マップが出たら、下の一覧に足す（名前は公式サイト・ゲーム内の表記に合わせる）。
"""
from __future__ import annotations

import random
from typing import NamedTuple


class Pick(NamedTuple):
    ja: str        # 日本語版の名前
    en: str        # 英語版の名前
    kind: str      # レジェンドのクラス・武器の種類・モード
    image: str     # 画像の URL


LEGENDS = [
    Pick("バリスティック", "Ballistic", "アサルト", "https://drop-assets.ea.com/images/2GzrmZx2WNaOzbrdvxf1XB/f7d4fe018c53977c08347bb4f8d92e0d/apex-grid-tile-legends-Ballistic.jpg"),
    Pick("バンガロール", "Bangalore", "アサルト", "https://drop-assets.ea.com/images/59uaaKwAaQVFS2Z5o6JPoM/788687f62d13fdfd3afd71639dcea271/apex-grid-tile-legends-Bangalore.jpg"),
    Pick("ヒューズ", "Fuse", "アサルト", "https://drop-assets.ea.com/images/1ed5jzmnEE2F3VYADHiAb1/e2a5e038f7fe26d8cd1b6eab882e5247/apex-grid-tile-legends-Fuse.jpg"),
    Pick("マッドマギー", "Mad Maggie", "アサルト", "https://drop-assets.ea.com/images/4X6EN7HLCByvyHbSVi5I6C/c881852cfd2ca864f578134212a23d55/apex-grid-tile-legends-MadMaggie.jpg"),
    Pick("レヴナント", "Revenant", "アサルト", "https://drop-assets.ea.com/images/40px8AHVKdZDFzG0v2IHSl/ae12ef0b2b3aa82d113d06f78885b345/apex-grid-tile-legends-Revenant.jpg"),
    Pick("オルター", "Alter", "スカーミッシャー", "https://drop-assets.ea.com/images/2IfZi30O5KjeTbAHqMGPys/dbd942301f0b723e4f3e30ce27569824/apex-grid-tile-legends-Alter.jpg"),
    Pick("アッシュ", "Ash", "スカーミッシャー", "https://drop-assets.ea.com/images/4WVk1SMnlzgjk2E3T7f7HC/2db236ad12e23d7a953fa5278b641d5d/apex-grid-tile-legends-Ash.jpg"),
    Pick("アクセル", "Axle", "スカーミッシャー", "https://drop-assets.ea.com/images/6qfSn0cTb5QKHs9YnQEvXI/e4dcb18fd400ea18b7e0cb3ccfba02e0/apex-grid-tile-legends-Axle.jpg"),
    Pick("ホライゾン", "Horizon", "スカーミッシャー", "https://drop-assets.ea.com/images/3wEl6hnRZRfE0kpIhHe16Y/3dc98b90c70516c9a3ee563586c28d63/apex-grid-tile-legends-Horizon.jpg"),
    Pick("オクタン", "Octane", "スカーミッシャー", "https://drop-assets.ea.com/images/15R4OhvkVEF8UgnM2x6iGO/cbfbadf786010c548a900b7cb2cc5960/apex-grid-tile-legends-Octane.jpg"),
    Pick("パスファインダー", "Pathfinder", "スカーミッシャー", "https://drop-assets.ea.com/images/6zanV6x46IQntfmXVJuxWs/08090312744a04dc243b138d0e8fe72a/apex-grid-tile-legends-Pathfinder.jpg"),
    Pick("レイス", "Wraith", "スカーミッシャー", "https://drop-assets.ea.com/images/4J0UloeNHP6KD21QNrgMcj/cec0cb8949bb3cfe2149a6ca7c2d8a5d/apex-grid-tile-legends-Wraith.jpg"),
    Pick("ブラッドハウンド", "Bloodhound", "リコン", "https://drop-assets.ea.com/images/57Lw4lAodWsiNYTO1zvT6I/ec740d776b1d24172f5c9ed65f6d71af/apex-grid-tile-legends-Bloodhound.jpg"),
    Pick("クリプト", "Crypto", "リコン", "https://drop-assets.ea.com/images/xnWqynrhqueemWjVw44E9/a39d43a0bf4d58a040f3d1a51815f899/apex-grid-tile-legends-Crypto.jpg"),
    Pick("シア", "Seer", "リコン", "https://drop-assets.ea.com/images/4Lv7MVV4qMAK4elah1iZoz/10466b756099f26a00aff51cf23bd2f0/apex-grid-tile-legends-Seer.jpg"),
    Pick("スパロー", "Sparrow", "リコン", "https://drop-assets.ea.com/images/ZpRorS2mnGb98mIt53sy9/0962732ad880c5f42754776e035316cc/apex-grid-tile-legends-sparrow.jpg"),
    Pick("ヴァルキリー", "Valkyrie", "リコン", "https://drop-assets.ea.com/images/4FPEvAK1WOqJbMeQhaaGkq/cf3a24ed788f219b79974f20c1ef84f8/apex-grid-tile-legends-Valkyrie.jpg"),
    Pick("ヴァンテージ", "Vantage", "リコン", "https://drop-assets.ea.com/images/6wNJrehz7BfFeKFwWINpCD/e25ce64fad589ca8fee6e4024119cd92/apex-grid-tile-legends-Vantage.jpg"),
    Pick("コンジット", "Conduit", "サポート", "https://drop-assets.ea.com/images/4Ksr2ZX6ImduJHxxeYONtU/277537c176c74b951319f92d86f4698e/apex-grid-tile-legends-Conduit.jpg"),
    Pick("ジブラルタル", "Gibraltar", "サポート", "https://drop-assets.ea.com/images/2uZ8i6QAJcG0twyVOIjC5S/80185d7d5cd8373684bf268c13f07fe0/apex-grid-tile-legends-Gibraltar.jpg"),
    Pick("ライフライン", "Lifeline", "サポート", "https://drop-assets.ea.com/images/2CB26KqVrs5AahlXuSCSgl/c1b815b029a81b654a1ea34497cf8926/apex-grid-tile-legends-Lifeline.jpg"),
    Pick("ローバ", "Loba", "サポート", "https://drop-assets.ea.com/images/5sYrsr2r1tJSjCGM9nwODq/40d430203a315af1900431e26a288619/apex-grid-tile-legends-Loba.jpg"),
    Pick("ミラージュ", "Mirage", "サポート", "https://drop-assets.ea.com/images/JVVgPeCz9D5hCuzdltvTW/8de2e63ef240ab578ff2cab7905918c9/apex-grid-tile-legends-Mirage.jpg"),
    Pick("ニューキャッスル", "Newcastle", "サポート", "https://drop-assets.ea.com/images/2aqce7tHWCzjdVxcHl0iaS/dd4e76b7c8b007d5bcde01d4e4cae00f/apex-grid-tile-legends-Newcastle.jpg"),
    Pick("カタリスト", "Catalyst", "コントローラー", "https://drop-assets.ea.com/images/I01amfukfvzrqbSSg1xQB/6147400ff2102b3ddd5f5c931a374be8/apex-grid-tile-legends-Catalyst.jpg"),
    Pick("コースティック", "Caustic", "コントローラー", "https://drop-assets.ea.com/images/30vsaqTmflB9MEo7GTcgXB/96eb6e78a15a275cd7e85040986985f8/apex-grid-tile-legends-Caustic.jpg"),
    Pick("ランパート", "Rampart", "コントローラー", "https://drop-assets.ea.com/images/21QdZAxCn7qZWCLNPR4X3C/ec7c5e4cbf7a2aad48702b4fb4103878/apex-grid-tile-legends-Rampart.jpg"),
    Pick("ワットソン", "Wattson", "コントローラー", "https://drop-assets.ea.com/images/35A7Ebi3AQ5jtXhZlXcgfm/ddc8902fd90e0cf669e9ce4182ab8e1f/apex-grid-tile-legends-Wattson.jpg"),
]

WEAPONS = [
    Pick("R-301カービン", "R-301 Carbine", "アサルトライフル", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/f/f1/R-301_Carbine.png/revision/latest/scale-to-width-down/800?cb=20220604191827"),
    Pick("VK-47フラットライン", "VK-47 Flatline", "アサルトライフル", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/f/f1/VK-47_Flatline.png/revision/latest/scale-to-width-down/800?cb=20220511040308"),
    Pick("ヘムロックバーストAR", "Hemlok Burst AR", "アサルトライフル", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/7/74/Hemlok_Burst_AR.png/revision/latest/scale-to-width-down/800?cb=20220617000007"),
    Pick("ハボックライフル", "HAVOC Rifle", "アサルトライフル", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/e/ec/HAVOC_Rifle.png/revision/latest/scale-to-width-down/800?cb=20220616154439"),
    Pick("ネメシスバーストAR", "Nemesis Burst AR", "アサルトライフル", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/b/b8/Nemesis_Burst_AR.png/revision/latest/scale-to-width-down/800?cb=20230215125901"),
    Pick("オルタネーターSMG", "Alternator SMG", "サブマシンガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/e/e9/Alternator_SMG.png/revision/latest/scale-to-width-down/800?cb=20220513124637"),
    Pick("プラウラーバーストPDW", "Prowler Burst PDW", "サブマシンガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/b/bf/Prowler_Burst_PDW.png/revision/latest/scale-to-width-down/800?cb=20220829140000"),
    Pick("R-99 SMG", "R-99 SMG", "サブマシンガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/d/d5/R-99_SMG.png/revision/latest/scale-to-width-down/800?cb=20220829171808"),
    Pick("ボルトSMG", "Volt SMG", "サブマシンガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/6/60/Volt_SMG.png/revision/latest/scale-to-width-down/800?cb=20210717062422"),
    Pick("C.A.R. SMG", "C.A.R. SMG", "サブマシンガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/1/13/C.A.R._SMG.png/revision/latest/scale-to-width-down/800?cb=20211104170312"),
    Pick("ディヴォーションLMG", "Devotion LMG", "ライトマシンガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/8/8c/Devotion_LMG.png/revision/latest/scale-to-width-down/800?cb=20220917210303"),
    Pick("L-STAR EMG", "L-STAR EMG", "ライトマシンガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/0/01/L-STAR_EMG.png/revision/latest/scale-to-width-down/800?cb=20220915044251"),
    Pick("M600スピットファイア", "M600 Spitfire", "ライトマシンガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/f/f2/M600_Spitfire.png/revision/latest/scale-to-width-down/800?cb=20220919090724"),
    Pick("ランページLMG", "Rampage LMG", "ライトマシンガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/2/20/Rampage_LMG.png/revision/latest/scale-to-width-down/800?cb=20210807042402"),
    Pick("G7スカウト", "G7 Scout", "マークスマン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/e/eb/G7_Scout.png/revision/latest/scale-to-width-down/800?cb=20220830141535"),
    Pick("30-30リピーター", "30-30 Repeater", "マークスマン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/8/86/30-30_Repeater.png/revision/latest/scale-to-width-down/800?cb=20220911173300"),
    Pick("ボセックコンパウンドボウ", "Bocek Compound Bow", "マークスマン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/0/02/Bocek_Compound_Bow.png/revision/latest/scale-to-width-down/800?cb=20230205215552"),
    Pick("トリプルテイク", "Triple Take", "マークスマン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/d/d9/Triple_Take.png/revision/latest/scale-to-width-down/800?cb=20210823030642"),
    Pick("チャージライフル", "Charge Rifle", "スナイパー", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/2/2b/Charge_Rifle.png/revision/latest/scale-to-width-down/800?cb=20221009165709"),
    Pick("ロングボウDMR", "Longbow DMR", "スナイパー", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/4/46/Longbow_DMR.png/revision/latest/scale-to-width-down/800?cb=20220906141950"),
    Pick("クレーバー.50口径スナイパー", "Kraber .50-Cal Sniper", "スナイパー", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/f/f5/Kraber_.50-Cal_Sniper.png/revision/latest/scale-to-width-down/800?cb=20220903210502"),
    Pick("センチネル", "Sentinel", "スナイパー", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/9/91/Sentinel.png/revision/latest/scale-to-width-down/800?cb=20220515012656"),
    Pick("EVA-8オート", "EVA-8 Auto", "ショットガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/9/97/EVA-8_Auto.png/revision/latest/scale-to-width-down/800?cb=20210817041450"),
    Pick("マスティフショットガン", "Mastiff Shotgun", "ショットガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/c/c9/Mastiff_Shotgun.png/revision/latest/scale-to-width-down/800?cb=20210818084651"),
    Pick("ピースキーパー", "Peacekeeper", "ショットガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/6/64/Peacekeeper.png/revision/latest/scale-to-width-down/800?cb=20210814095843"),
    Pick("モザンビークショットガン", "Mozambique Shotgun", "ショットガン", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/a/ae/Mozambique_Shotgun.png/revision/latest/scale-to-width-down/800?cb=20210813094328"),
    Pick("P2020", "P2020", "ピストル", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/c/c1/P2020.png/revision/latest/scale-to-width-down/800?cb=20210815055000"),
    Pick("RE-45オート", "RE-45 Auto", "ピストル", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/2/25/RE-45_Auto.png/revision/latest/scale-to-width-down/800?cb=20210816090119"),
    Pick("ウィングマン", "Wingman", "ピストル", "https://static.wikia.nocookie.net/apexlegends_gamepedia_en/images/0/09/Wingman.png/revision/latest/scale-to-width-down/800?cb=20210813090820"),
]

MAPS = [
    Pick("キングスキャニオン", "Kings Canyon", "バトルロイヤル", "https://drop-assets.ea.com/images/2106fDsHrzPvx15EpUCHSe/fff15d2bdc1d278fe8b762ec81db10f6/apex-media-maps-kings-canyon-xl-l-m1.jpg?im=AspectCrop=(16,9),xPosition=0.5,yPosition=0.5;Resize=(960)"),
    Pick("ワールズエッジ", "World's Edge", "バトルロイヤル", "https://drop-assets.ea.com/images/4suIbEk14qVTpGEOh0Zt9Q/72c2062cd32f22447beff2b5ed4ed58f/apex-media-maps-worlds-edge-xl-l-m.jpg?im=AspectCrop=(16,9),xPosition=0.5,yPosition=0.5;Resize=(960)"),
    Pick("オリンパス", "Olympus", "バトルロイヤル", "https://drop-assets.ea.com/images/1nbiZcYKD5exXWgecxZWNf/8af1c5a04b16e7c4e169dd421ada34ad/Apex_Maps-Olympus-1x1.jpg?im=AspectCrop=(16,9),xPosition=0.5,yPosition=0.5;Resize=(960)"),
    Pick("ストームポイント", "Storm Point", "バトルロイヤル", "https://drop-assets.ea.com/images/1ZnzgvuwhHfVgbNGphL7OR/0e76b2875665ffc375f2d95e28dafd44/apex-media-maps-storm-point-xl-l-m.jpg?im=AspectCrop=(16,9),xPosition=0.5,yPosition=0.5;Resize=(960)"),
    Pick("ブロークンムーン", "Broken Moon", "バトルロイヤル", "https://drop-assets.ea.com/images/3L05Q850J60jdpnzaMqi6n/b6ab5093e5bff08a84327e929b4ca2e0/apex-media-maps-broken-moon-xl-l-m.jpg?im=AspectCrop=(16,9),xPosition=0.5,yPosition=0.5;Resize=(960)"),
    Pick("E地区", "E-District", "バトルロイヤル", "https://drop-assets.ea.com/images/6NXmn5uRFXPffRFWd64YjD/808cd2ad017acdf363b16274357d11df/apex-media-maps-e-district-xl.jpg?im=AspectCrop=(16,9),xPosition=0.5,yPosition=0.5;Resize=(960)"),
]

CATEGORIES = {"legend": LEGENDS, "weapon": WEAPONS, "map": MAPS}
CREDIT = {
    "legend": "画像: EA（ea.com）",
    "weapon": "画像: Apex Legends Wiki（apexlegends.fandom.com）",
    "map": "画像: EA（ea.com）",
}


def pick(category: str, rng: random.Random | None = None) -> Pick:
    return (rng or random).choice(CATEGORIES[category])


def loadout(rng: random.Random | None = None) -> dict:
    """レジェンド 1 人・武器 2 つ（別の武器）・マップ 1 つ"""
    rng = rng or random
    return {"legend": rng.choice(LEGENDS), "weapons": rng.sample(WEAPONS, 2), "map": rng.choice(MAPS)}
