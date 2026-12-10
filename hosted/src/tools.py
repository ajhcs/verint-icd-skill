"""Read-only MCP tools backed by the same converter as the local skill."""

import base64
from binascii import Error as Base64Error
import hashlib
import json
import re
from typing import Annotated, Literal, TypedDict

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import BlobResourceContents, CallToolResult, EmbeddedResource, TextContent, ToolAnnotations
from pydantic import ConfigDict, Field

import verint_icd as icd
from release_data import EXAMPLE_XML, SERVER_NAME, SERVER_TITLE, SERVICE_URL, VERSION


MAX_FILE_BYTES = 24 * 1024
MAX_REPORT_BYTES = 64 * 1024
MAX_BASE64_LENGTH = 4 * ((MAX_FILE_BYTES + 2) // 3)
XML_ENCODING = re.compile(r"""^\ufeff?<\?xml\s+[^?]*\bencoding\s*=\s*["']([^"']+)["']""")
LOCAL_GUIDANCE = "Use the local CLI for production exports, private data, or larger files."
SENSITIVE_DATA = "Use fictional or sanitized category data only. Keep production exports, personal data, and private project identifiers in the local CLI."
CONFIRMATION = (
    "Set true only after the user confirms this export is fictional or sanitized and may be "
    "sent to the hosted service. Exclude production exports, personal data, and internal identifiers."
)
READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)

server = MCPServer(
    SERVER_NAME,
    title=SERVER_TITLE,
    version=VERSION,
    website_url=SERVICE_URL,
    instructions=(
        f"{SENSITIVE_DATA} Use validate_category for term-list checks. "
        "Use the built-in fictional template only when the user requests an example. "
        "For real imports, use a destination-project template locally and run Test Category in Verint. "
        "The server checks file structure and term limits. Verint evaluates operators and effective filters."
    ),
    log_level="CRITICAL",
    subscriptions=False,
)


class Definition(TypedDict):
    __pydantic_config__ = ConfigDict(extra="forbid")
    name: Annotated[str, Field(description="A single-line category name of 1 to 54 characters.")]
    very_important: Annotated[list[str], Field(description="Very Important expressions, or [].")]
    important: Annotated[list[str], Field(description="Important expressions, or [].")]
    avoid: Annotated[list[str], Field(description="Avoid expressions, or []. Count them in the 30-term limit.")]


class Document(TypedDict):
    __pydantic_config__ = ConfigDict(extra="forbid")
    format: Literal["xml", "xml_base64", "icd_base64"]
    data: Annotated[str, Field(description="UTF-8 XML text or standard padded Base64, matching format. Up to 24 KiB decoded.")]


class DefinitionReport(TypedDict):
    definition: Definition
    term_counts: dict[str, int]
    total_terms: int


class Filter(TypedDict):
    name: str | None
    operator: str | None
    values: list[dict[str, str | None]]


class CategoryReport(TypedDict):
    name: str | None
    attributes: dict[str, str]
    script_type: str | None
    term_counts: dict[str, int]
    total_terms: int
    terms: dict[str, list[str]]
    filters: list[Filter]


class InspectionReport(TypedDict):
    xml_version: str
    categories: list[CategoryReport]


class Artifact(TypedDict):
    filename: str
    base64: str
    sha256: str
    bytes: int


class BuildReport(DefinitionReport):
    state: Literal["INACTIVE"]
    attributes: dict[str, str]
    filters: list[Filter]
    template_source: Literal["fictional_example", "provided"]
    artifact: Artifact


class ConversionReport(TypedDict):
    format: Literal["icd", "xml"]
    artifact: Artifact


def checked_definition(definition: Definition) -> DefinitionReport:
    try:
        icd.validate_definition(definition)
    except ValueError as exc:
        raise ToolError(str(exc)) from None
    if len(json.dumps(definition, ensure_ascii=False).encode("utf-8")) > MAX_FILE_BYTES:
        raise ToolError(f"The category definition exceeds 24 KiB. {LOCAL_GUIDANCE}")
    counts = {field: len(definition[field]) for field in icd.TERM_FIELDS}
    return {"definition": definition, "term_counts": counts, "total_terms": sum(counts.values())}


def export_xml(document: Document, confirmed_sanitized: bool) -> bytes:
    if not confirmed_sanitized:
        raise ToolError(f"Confirm that this export is safe to send to the public service. {LOCAL_GUIDANCE}")

    text = document["data"]
    file_format = document["format"]
    if len(text) > (MAX_FILE_BYTES if file_format == "xml" else MAX_BASE64_LENGTH):
        raise ToolError(f"The decoded file must be at most 24 KiB. {LOCAL_GUIDANCE}")
    if file_format == "xml":
        declaration = XML_ENCODING.match(text)
        if declaration and declaration[1].lower() not in ("utf-8", "utf8", "us-ascii", "ascii"):
            raise ToolError("Use xml_base64 to preserve an XML file with a non-UTF-8 encoding.")
        encoding = "ascii" if declaration and declaration[1].lower() in ("us-ascii", "ascii") else "utf-8"
        try:
            data = text.encode(encoding)
        except UnicodeError:
            raise ToolError("The XML text does not match its declared encoding. Use xml_base64 for exact bytes.") from None
    else:
        try:
            data = base64.b64decode(text, validate=True)
        except (Base64Error, ValueError):
            raise ToolError("Use standard padded Base64 without spaces or line breaks.") from None
    if len(data) > MAX_FILE_BYTES:
        raise ToolError(f"The decoded file must be at most 24 KiB. {LOCAL_GUIDANCE}")

    try:
        if file_format == "icd_base64":
            data = icd.decode_icd(data)
        root = icd.parse_xml(data)
    except (ValueError, icd.XML.ParseError, LookupError):
        raise ToolError("Use a Verint Speech Analytics category export saved for future import, or its decoded XML.") from None
    if root.get("Version") != "10.0.0.0" or not root.findall("category"):
        raise ToolError("Use a Version 10.0.0.0 Speech Analytics export with at least one category.")
    return data


def artifact_result(message: str, filename: str, data: bytes, report: dict) -> CallToolResult:
    if len(data) > MAX_FILE_BYTES:
        raise ToolError(f"The result exceeds 24 KiB. {LOCAL_GUIDANCE}")
    encoded = base64.b64encode(data).decode("ascii")
    digest = hashlib.sha256(data).hexdigest()
    artifact = {"filename": filename, "base64": encoded, "sha256": digest, "bytes": len(data)}
    mime_type = "application/octet-stream"
    return CallToolResult(
        content=[
            TextContent(type="text", text=message),
            EmbeddedResource(
                type="resource",
                resource=BlobResourceContents(
                    uri=f"verint-icd://result/{digest}/{filename}", mime_type=mime_type, blob=encoded
                ),
            ),
        ],
        structured_content={**report, "artifact": artifact},
    )


@server.tool(title="Validate category terms", annotations=READ_ONLY)
def validate_category(definition: Definition) -> DefinitionReport:
    """Check a fictional or sanitized category name and three term tiers. Return the definition unchanged and count all terms. This checks file structure rules. Evaluate operator behavior in Verint."""
    return checked_definition(definition)


@server.tool(title="Inspect a category export", annotations=READ_ONLY)
def inspect_category_export(
    document: Document, confirmed_sanitized: Annotated[bool, Field(strict=True, description=CONFIRMATION)]
) -> InspectionReport:
    """Read the category names, states, raw ranking attributes, exact terms, and filters in a sanitized export. Request confirmation before sending a document. Use the local CLI for production exports."""
    xml = export_xml(document, confirmed_sanitized)
    try:
        report = icd.inspect_xml(xml)
    except ValueError as exc:
        raise ToolError(str(exc)) from None
    if len(json.dumps(report, ensure_ascii=False).encode("utf-8")) > MAX_REPORT_BYTES:
        raise ToolError(f"The inspection report is too large. {LOCAL_GUIDANCE}")
    return report


@server.tool(title="Build an inactive category", annotations=READ_ONLY)
def build_inactive_category(
    definition: Definition,
    template: Document | None = None,
    template_category: Annotated[str | None, Field(description="Exact category name for multi-category templates.")] = None,
    confirmed_sanitized: Annotated[bool, Field(strict=True, description=CONFIRMATION)] = False,
) -> Annotated[CallToolResult, BuildReport]:
    """Build one inactive ICD from a sanitized template. Omit template only for a fictional example. Replace all three term tiers and preserve the selected template's filters and ranking settings. Return ICD bytes and their SHA-256. Use the local CLI for a real destination project."""
    report = checked_definition(definition)
    xml = EXAMPLE_XML if template is None else export_xml(template, confirmed_sanitized)
    try:
        # Check the selection before build_xml so a failure need not echo category names.
        icd.template_category(icd.parse_xml(xml), template_category)
    except ValueError:
        raise ToolError("Inspect the template and pass the exact name of one unique category as template_category.") from None
    try:
        built = icd.build_xml(xml, definition, template_category)
        encoded = icd.encode_icd(built)
        category = icd.inspect_xml(built)["categories"][0]
    except (ValueError, icd.XML.ParseError, LookupError):
        raise ToolError(f"Could not build the category. Check the template's three term buckets. {LOCAL_GUIDANCE}") from None
    report.update(
        state=category["attributes"]["state"],
        attributes=category["attributes"],
        filters=category["filters"],
        template_source="fictional_example" if template is None else "provided",
    )
    message = "Built one inactive category. Review the inherited filters and test the result in Verint."
    if template is None:
        message = "Built one inactive category using the fictional example template. Use a destination-project template locally for a real import."
    return artifact_result(message, "category.icd", encoded, report)


@server.tool(title="Convert a category export", annotations=READ_ONLY)
def convert_category_export(
    document: Document, confirmed_sanitized: Annotated[bool, Field(strict=True, description=CONFIRMATION)]
) -> Annotated[CallToolResult, ConversionReport]:
    """Convert a confirmed sanitized ICD to its original XML bytes, or wrap validated XML as an ICD. Preserve category states, and return the exact file bytes and SHA-256. Use the local CLI for production exports."""
    xml = export_xml(document, confirmed_sanitized)
    if document["format"] == "icd_base64":
        return artifact_result("Decoded the original XML bytes.", "category.xml", xml, {"format": "xml"})
    try:
        encoded = icd.encode_icd(xml)
    except (ValueError, icd.XML.ParseError, LookupError):
        raise ToolError("Check each category's name, three term tiers, and term limits before encoding.") from None
    return artifact_result("Encoded the validated XML without changing category states.", "category.icd", encoded, {"format": "icd"})
