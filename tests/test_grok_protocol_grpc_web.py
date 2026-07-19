from __future__ import annotations

import struct

import pytest

from platforms.grok.protocol_signup import grpc_web


def test_encode_varint_rejects_negative_values():
    with pytest.raises(ValueError, match="non-negative"):
        grpc_web.encode_varint(-1)


def test_encode_string_preserves_field_order_and_utf8():
    encoded = grpc_web.encode_message([(1, "a@example.com"), (2, "ABC123")])

    assert grpc_web.decode_message(encoded) == [
        {"field": 1, "type": "string", "value": "a@example.com"},
        {"field": 2, "type": "string", "value": "ABC123"},
    ]


def test_frame_request_uses_grpc_web_data_frame():
    message = b"payload"

    assert grpc_web.frame_request(message) == b"\x00" + struct.pack(">I", 7) + message


def test_parse_response_decodes_messages_and_trailers():
    message = grpc_web.encode_string(1, "session")
    trailers = b"grpc-status:0\r\ngrpc-message:OK\r\n"
    body = (
        grpc_web.frame_request(message)
        + b"\x80"
        + struct.pack(">I", len(trailers))
        + trailers
    )

    parsed = grpc_web.parse_response(body)

    assert parsed["grpc_status"] == 0
    assert parsed["trailers"] == {"grpc-status": "0", "grpc-message": "OK"}
    assert parsed["messages"] == [[{"field": 1, "type": "string", "value": "session"}]]


def test_parse_response_rejects_truncated_frame():
    body = b"\x00" + struct.pack(">I", 10) + b"short"

    with pytest.raises(ValueError, match="truncated"):
        grpc_web.parse_response(body)


def test_decode_message_rejects_truncated_varint():
    with pytest.raises(ValueError, match="truncated"):
        grpc_web.decode_message(b"\x80")
