from __future__ import annotations

import struct
from typing import Any

WT_VARINT = 0
WT_FIXED64 = 1
WT_LEN = 2
WT_FIXED32 = 5


def encode_varint(value: int) -> bytes:
    if value < 0:
        raise ValueError("varint must be non-negative")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _tag(field_no: int, wire_type: int) -> bytes:
    return encode_varint((field_no << 3) | wire_type)


def encode_string(field_no: int, text: str) -> bytes:
    raw = text.encode("utf-8")
    return _tag(field_no, WT_LEN) + encode_varint(len(raw)) + raw


def encode_bytes(field_no: int, raw: bytes) -> bytes:
    return _tag(field_no, WT_LEN) + encode_varint(len(raw)) + raw


def encode_varint_field(field_no: int, value: int) -> bytes:
    return _tag(field_no, WT_VARINT) + encode_varint(value)


def encode_message(fields: list[tuple[int, str]]) -> bytes:
    return b"".join(encode_string(field_no, value) for field_no, value in fields)


def _read_varint(data: bytes, offset: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if offset >= len(data):
            raise ValueError("truncated varint")
        byte = data[offset]
        offset += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, offset
        shift += 7
        if shift > 63:
            raise ValueError("varint is too long")


def _take(data: bytes, offset: int, length: int, label: str) -> tuple[bytes, int]:
    end = offset + length
    if end > len(data):
        raise ValueError(f"truncated {label}")
    return data[offset:end], end


def decode_message(data: bytes) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    offset = 0
    while offset < len(data):
        tag, offset = _read_varint(data, offset)
        field_no = tag >> 3
        wire_type = tag & 0x07
        if wire_type == WT_VARINT:
            value, offset = _read_varint(data, offset)
            fields.append({"field": field_no, "type": "varint", "value": value})
        elif wire_type == WT_FIXED64:
            chunk, offset = _take(data, offset, 8, "fixed64")
            fields.append({
                "field": field_no,
                "type": "fixed64",
                "double": struct.unpack("<d", chunk)[0],
                "hex": chunk.hex(),
            })
        elif wire_type == WT_LEN:
            length, offset = _read_varint(data, offset)
            chunk, offset = _take(data, offset, length, "length-delimited field")
            try:
                text = chunk.decode("utf-8")
            except UnicodeDecodeError:
                text = ""
            if text and text.isprintable():
                fields.append({"field": field_no, "type": "string", "value": text})
            else:
                fields.append({"field": field_no, "type": "bytes", "hex": chunk.hex(), "len": length})
        elif wire_type == WT_FIXED32:
            chunk, offset = _take(data, offset, 4, "fixed32")
            fields.append({
                "field": field_no,
                "type": "fixed32",
                "float": struct.unpack("<f", chunk)[0],
                "uint": struct.unpack("<I", chunk)[0],
                "hex": chunk.hex(),
            })
        else:
            raise ValueError(f"unsupported wire type {wire_type} at offset {offset}")
    return fields


def frame_request(message: bytes) -> bytes:
    return b"\x00" + struct.pack(">I", len(message)) + message


def parse_response(body: bytes) -> dict[str, Any]:
    messages: list[list[dict[str, Any]]] = []
    trailers: dict[str, str] = {}
    offset = 0
    while offset < len(body):
        if len(body) - offset < 5:
            raise ValueError("truncated gRPC-web frame header")
        flag = body[offset]
        length = struct.unpack(">I", body[offset + 1:offset + 5])[0]
        payload, offset = _take(body, offset + 5, length, "gRPC-web frame")
        if flag & 0x80:
            for line in payload.decode("utf-8", "replace").split("\r\n"):
                if ":" in line:
                    key, value = line.split(":", 1)
                    trailers[key.strip().lower()] = value.strip()
        else:
            messages.append(decode_message(payload))
    raw_status = trailers.get("grpc-status")
    grpc_status = int(raw_status) if raw_status is not None else None
    return {"messages": messages, "trailers": trailers, "grpc_status": grpc_status}
