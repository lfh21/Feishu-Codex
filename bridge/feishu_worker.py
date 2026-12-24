"""Isolate the Lark SDK's blocking event loop. Only JSON frames go to the parent."""

import json
import os
import sys
import threading
import time
import uuid

if __name__ == "__main__":
    pipe = sys.stdout.buffer
    sys.stdout = sys.stderr
import lark_oapi as lark
from lark_oapi.api.im.v1 import (
    CreateMessageRequest,
    CreateMessageRequestBody,
    PatchMessageRequest,
    PatchMessageRequestBody,
)
from lark_oapi.event.callback.model.p2_card_action_trigger import (
    P2CardActionTriggerResponse,
)


def emit(**data):
    pipe.write(json.dumps(data).encode() + b"\n")
    pipe.flush()


def received(data):
    event = data.event
    msg = event.message
    if (
        msg.chat_type != "p2p"
        or event.sender.sender_type != "user"
        or msg.message_type != "text"
    ):
        return
    emit(
        kind="message",
        sender=event.sender.sender_id.open_id,
        mid=msg.message_id,
        at=msg.create_time,
        text=json.loads(msg.content).get("text", ""),
    )


def clicked(data):
    values = data.event.action.value or {}
    if values.get("menu") and values.get("choice"):
        emit(
            kind="choice",
            sender=data.event.operator.open_id,
            mid=data.header.event_id,
            at=data.header.create_time,
            nonce=values["menu"],
            key=values["choice"],
        )
        return P2CardActionTriggerResponse(
            {"toast": {"type": "info", "content": "已收到点击"}}
        )
    return P2CardActionTriggerResponse({})


class Socket(lark.ws.Client):
    async def _connect(self):
        await super()._connect()
        emit(kind="online")


def send_one(client, to, kind, content):
    body = (
        CreateMessageRequestBody.builder()
        .receive_id(to)
        .msg_type(kind)
        .uuid(str(uuid.uuid4()))
        .content(json.dumps(content, ensure_ascii=False))
        .build()
    )
    req = (
        CreateMessageRequest.builder()
        .receive_id_type("open_id")
        .request_body(body)
        .build()
    )
    return client.im.v1.message.create(req)


def update_card(client, message_id, card):
    body = (
        PatchMessageRequestBody.builder()
        .content(json.dumps(card, ensure_ascii=False))
        .build()
    )
    request = (
        PatchMessageRequest.builder().message_id(message_id).request_body(body).build()
    )
    return client.im.v1.message.patch(request).success()


def sender(client):
    last_card = None
    for line in sys.stdin.buffer:
        try:
            item = json.loads(line)
            if item.get("card"):
                if item.get("patch") and last_card and last_card[0] == item["to"]:
                    try:
                        if update_card(client, last_card[1], item["card"]):
                            time.sleep(0.35)
                            continue
                    except Exception:  # noqa: BLE001 - fall back to sending a fresh card
                        last_card = None
                last_card = None
                result = send_one(client, item["to"], "interactive", item["card"])
                time.sleep(0.35)
                if result.success():
                    if getattr(getattr(result, "data", None), "message_id", None):
                        last_card = (item["to"], result.data.message_id)
                    continue
            text = item["text"]
            for i in range(0, len(text), 2500):
                result = send_one(
                    client, item["to"], "text", {"text": text[i : i + 2500]}
                )
                if not result.success():
                    emit(kind="send_failed", code=result.code)
                    break
                time.sleep(0.35)
        except Exception:  # noqa: BLE001 - SDK errors may include sensitive URLs
            emit(kind="send_failed", code=0)
    # Parent exited. Do not leave an unattended bot subscribed.
    os._exit(0)


if __name__ == "__main__":
    config = json.loads(sys.stdin.buffer.readline())
    client = (
        lark.Client.builder()
        .app_id(config["app"])
        .app_secret(config["secret"])
        .timeout(12)
        .log_level(lark.LogLevel.ERROR)
        .build()
    )
    handler = (
        lark.EventDispatcherHandler.builder("", "")
        .register_p2_im_message_receive_v1(received)
        .register_p2_card_action_trigger(clicked)
        .build()
    )
    socket = Socket(
        config["app"],
        config["secret"],
        event_handler=handler,
        log_level=lark.LogLevel.ERROR,
    )
    socket.on_reconnecting = lambda: emit(kind="retry")
    threading.Thread(target=sender, args=(client,), daemon=True).start()
    socket.start()
