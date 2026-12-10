"""Verify the Worker through both generations of the official MCP client."""

import argparse
import asyncio
import base64
import hashlib
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree as XML

from mcp import Client


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / ".agents/skills/verint-icd/scripts"))
import verint_icd as icd

RELEASE = json.loads((REPO / "server.json").read_text(encoding="utf-8"))
EXAMPLE_JSON = (REPO / "examples/category.json").read_bytes()
EXAMPLE_XML = (REPO / "examples/template.xml").read_bytes()
TOOLS = {
    "validate_category", "inspect_category_export", "build_inactive_category", "convert_category_export"
}
HTTP_HEADERS = {"User-Agent": "verint-icd-smoke/0.1"}


async def call(client: Client, name: str, arguments: dict) -> dict:
    result = await client.call_tool(name, arguments)
    assert not result.is_error, (name, result.content)
    assert result.structured_content is not None, name
    data = result.structured_content
    if "artifact" in data:
        artifact = data["artifact"]
        raw = base64.b64decode(artifact["base64"], validate=True)
        assert len(raw) == artifact["bytes"]
        assert hashlib.sha256(raw).hexdigest() == artifact["sha256"]
        embedded = [item.resource for item in result.content if item.type == "resource"]
        assert len(embedded) == 1 and embedded[0].blob == artifact["base64"]
    return data


async def expect_error(client: Client, name: str, arguments: dict, message: str) -> None:
    result = await client.call_tool(name, arguments)
    assert result.is_error, name
    assert result.structured_content is None and all(item.type != "resource" for item in result.content)
    assert any(message in item.text for item in result.content if item.type == "text"), result.content


async def check_tools(endpoint: str, mode: str, protocol: str) -> None:
    async with Client(endpoint, mode=mode, read_timeout_seconds=15) as client:
        assert client.protocol_version == protocol
        assert client.server_info and client.server_info.name == RELEASE["name"]
        assert client.server_info.version == RELEASE["version"]
        tools = (await client.list_tools()).tools
        assert {tool.name for tool in tools} == TOOLS
        for tool in tools:
            assert tool.input_schema and tool.output_schema, tool.name
            annotations = tool.annotations
            assert annotations.read_only_hint is True and annotations.idempotent_hint is True
            assert annotations.destructive_hint is False and annotations.open_world_hint is False

        spec = json.loads(EXAMPLE_JSON)
        spec["name"] = 'Recepción & "Shipping"'
        validated = await call(client, "validate_category", {"definition": spec})
        assert validated == {
            "definition": spec, "term_counts": {"very_important": 2, "important": 1, "avoid": 1}, "total_terms": 4
        }

        demo = await call(client, "build_inactive_category", {"definition": spec})
        assert demo["template_source"] == "fictional_example" and demo["state"] == "INACTIVE"
        expected = icd.encode_icd(icd.build_xml(EXAMPLE_XML, spec))
        assert base64.b64decode(demo["artifact"]["base64"]) == expected
        assert demo["artifact"]["filename"] == "category.icd"

        template = {"format": "xml", "data": EXAMPLE_XML.decode("utf-8")}
        original = {"document": template, "confirmed_sanitized": True}
        original_report = await call(client, "inspect_category_export", original)
        assert original_report == icd.inspect_xml(EXAMPLE_XML)

        non_utf8_xml = (
            b'<?xml version="1.0" encoding="ISO-8859-1"?>\r\n'
            + EXAMPLE_XML.replace(b"Delivery", b"R\xe9ception").replace(b"\n", b"\r\n")
        )
        encoded = await call(client, "convert_category_export", {
            "document": {"format": "xml_base64", "data": base64.b64encode(non_utf8_xml).decode("ascii")},
            "confirmed_sanitized": True,
        })
        assert encoded["format"] == "icd"
        icd_document = {"format": "icd_base64", "data": encoded["artifact"]["base64"]}
        decoded = await call(client, "convert_category_export", {
            "document": icd_document, "confirmed_sanitized": True,
        })
        assert decoded["format"] == "xml" and decoded["artifact"]["filename"] == "category.xml"
        assert base64.b64decode(decoded["artifact"]["base64"]) == non_utf8_xml
        inspected = await call(client, "inspect_category_export", {
            "document": icd_document, "confirmed_sanitized": True,
        })
        assert inspected == icd.inspect_xml(non_utf8_xml)
        assert inspected["categories"][0]["attributes"]["state"] == "ACTIVE"

        root = XML.fromstring(EXAMPLE_XML)
        second = XML.fromstring(EXAMPLE_XML)[0]
        second.set("name", "Alternate")
        second.set("min-cat-rank", "4")
        second.find("meta-data/Param/Value").text = "200"
        root.append(second)
        multi_xml = XML.tostring(root, encoding="utf-8")
        multi = {"format": "xml", "data": multi_xml.decode()}
        multi_args = {"definition": spec, "template": multi, "confirmed_sanitized": True}
        await expect_error(client, "build_inactive_category", multi_args, "exact name")
        built = await call(client, "build_inactive_category", {**multi_args, "template_category": "Alternate"})
        assert built["attributes"]["min-cat-rank"] == "4"
        assert built["filters"][0]["values"][0]["value"] == "200"
        assert base64.b64decode(built["artifact"]["base64"]) == icd.encode_icd(icd.build_xml(multi_xml, spec, "Alternate"))
        await expect_error(client, "build_inactive_category", {**multi_args, "confirmed_sanitized": False}, "safe to send")
        await expect_error(client, "validate_category", {
            "definition": {**spec, "avoid": ["example"] * 28},
        }, "31 terms")
        await expect_error(client, "validate_category", {
            "definition": {**spec, "important": ["illegal \x00 character"]},
        }, "XML cannot represent")
        await expect_error(client, "convert_category_export", {
            "document": {"format": "icd_base64", "data": "%bad"}, "confirmed_sanitized": True,
        }, "Base64")
        await expect_error(client, "inspect_category_export", {
            **original, "document": {"format": "xml", "data": "<!DOCTYPE categories>" + template["data"]},
        }, "future import")
        await expect_error(client, "inspect_category_export", {
            **original, "document": {"format": "xml", "data": template["data"].replace("10.0.0.0", "99.0.0.0")},
        }, "Version 10.0.0.0")
        await expect_error(client, "inspect_category_export", {
            **original, "document": {"format": "xml", "data": " " * (24 * 1024 + 1)},
        }, "24 KiB")
    print(f"{protocol}: all four tools passed, including exact conversion and file-scope errors")


def check_http(endpoint: str) -> None:
    url = urlsplit(endpoint)
    origin = f"{url.scheme}://{url.netloc}"
    for path, expected in (
        ("/healthz", {"status": "ok", "name": RELEASE["name"], "version": RELEASE["version"]}),
        ("/examples/category.json", EXAMPLE_JSON),
        ("/examples/template.xml", EXAMPLE_XML),
        ("/", b"Streamable HTTP"),
        ("/privacy", b"processes arguments and results in memory"),
        ("/terms", b"Test Category"),
    ):
        with urlopen(Request(origin + path, headers=HTTP_HEADERS), timeout=15) as response:
            assert response.status == 200 and response.headers["Cache-Control"] == "no-store", path
            body = response.read()
            if isinstance(expected, dict):
                assert json.loads(body) == expected, path
            elif path.startswith("/examples/"):
                assert body == expected, path
            else:
                assert expected in body, path

    rpc_headers = {
        **HTTP_HEADERS, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"
    }
    for request, status in (
        (Request(endpoint, headers=HTTP_HEADERS), 405),
        (Request(endpoint, data=b"{}", headers={**rpc_headers, "Origin": "https://example.invalid"}), 403),
        (Request(endpoint, data=b"{}", headers={**rpc_headers, "Content-Encoding": "gzip"}), 415),
        (Request(endpoint, data=b" " * (160 * 1024 + 1), headers=rpc_headers), 413),
        (Request(endpoint, data=iter([b" " * (80 * 1024), b" " * (80 * 1024 + 1)]), headers=rpc_headers), 413),
    ):
        try:
            with urlopen(request, timeout=15):
                raise AssertionError(f"Expected HTTP {status}")
        except HTTPError as exc:
            assert exc.code == status, (status, exc.code)
            assert exc.headers["Cache-Control"] == "no-store"
    print("HTTP: health, public documents, origin, method, encoding and request limits passed")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint", help="The /mcp URL on localhost or the deployed Worker")
    args = parser.parse_args()
    check_http(args.endpoint)
    await check_tools(args.endpoint, "legacy", "2025-11-25")
    await check_tools(args.endpoint, "auto", "2026-07-28")


if __name__ == "__main__":
    asyncio.run(main())
