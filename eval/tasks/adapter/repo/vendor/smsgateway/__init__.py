"""SMSGateway Python SDK.

Local development build: messages are recorded in ``SENT`` instead of being delivered.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class SentMessage:
    sender_id: str
    to: str
    body: str


SENT: list[SentMessage] = []


class SmsGatewayError(Exception):
    pass


class SmsClient:
    def __init__(self, api_key: str, sender_id: str = "FORGE") -> None:
        if not api_key:
            raise SmsGatewayError("api_key is required")
        self._sender_id = sender_id

    def send_sms(self, to: str, body: str) -> str:
        if not to.startswith("+"):
            raise SmsGatewayError(f"phone number must be in E.164 format: {to}")
        SENT.append(SentMessage(self._sender_id, to, body))
        return f"msg-{len(SENT)}"
