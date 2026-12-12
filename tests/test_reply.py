import asyncio
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import discord

from economy import reply


class Response:
    def __init__(self, done=False, type_=None):
        self.done, self.type, self.sent = done, type_, []

    def is_done(self):
        return self.done

    async def send_message(self, text, **kwargs):
        self.sent.append((text, kwargs))


class Followup:
    def __init__(self):
        self.sent = []

    async def send(self, text, **kwargs):
        self.sent.append((text, kwargs))


class Interaction:
    def __init__(self, **kwargs):
        self.response, self.followup, self.deleted = Response(**kwargs), Followup(), False

    async def delete_original_response(self):
        self.deleted = True


def test_error_is_only_visible_to_the_user():
    async def run():
        i = Interaction()
        await reply.error(i, "x")
        assert i.response.sent == [("x", {"ephemeral": True})]

        # 全員に見える「考え中…」を出したあとなら、それを消してから本人だけに送る
        i = Interaction(done=True, type_=discord.InteractionResponseType.deferred_channel_message)
        await reply.error(i, "x")
        assert i.deleted and i.followup.sent == [("x", {"ephemeral": True})]

        # ボタンの「更新待ち」などは元のメッセージを消さない
        i = Interaction(done=True, type_=discord.InteractionResponseType.deferred_message_update)
        await reply.error(i, "x")
        assert not i.deleted and i.followup.sent == [("x", {"ephemeral": True})]

    asyncio.run(run())
