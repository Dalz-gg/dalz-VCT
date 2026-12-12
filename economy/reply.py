"""コマンドの返事の共通処理"""
import discord


async def error(interaction: discord.Interaction, text: str):
    """エラーや「まだ何もありません」は、その人だけに見えるメッセージで返す。
    すでに全員に見える「考え中…」（defer）を出していたら、それを消してから送る"""
    if not interaction.response.is_done():
        return await interaction.response.send_message(text, ephemeral=True)
    if interaction.response.type == discord.InteractionResponseType.deferred_channel_message:
        try:
            await interaction.delete_original_response()
        except discord.HTTPException:
            pass
    await interaction.followup.send(text, ephemeral=True)
