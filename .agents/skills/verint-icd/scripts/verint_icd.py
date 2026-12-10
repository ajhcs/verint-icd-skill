#!/usr/bin/env python3
"""Build, inspect, decode, and encode Verint Speech Analytics category files."""

import argparse
import json
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as XML


TERM_FIELDS = {
    "very_important": "key-terms",
    "important": "support-terms",
    "avoid": "avoid-terms",
}
MAX_TERMS = 30
MAX_NAME_LENGTH = 54
INVALID_XML_CHARACTER = re.compile(r"[^ \t\r\n\u0021-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]")


def apply_mask(data: bytes) -> bytes:
    """Apply the repeating XOR mask recovered from the Version 10 XML export."""
    state = 0x577A76
    mask = bytearray()
    for _ in range(1000):
        state = (state * 0x5DEECE66D + 0xB) & 0xFFFFFF
        mask.append(state >> 16)
    return bytes(value ^ mask[index % len(mask)] for index, value in enumerate(data))


class CategoryTree(XML.TreeBuilder):
    def doctype(self, name, public_id, system_id):
        raise ValueError("Expected a Verint category export without a document type declaration.")


def parse_xml(data: bytes) -> XML.Element:
    parser = XML.XMLParser(target=CategoryTree(insert_comments=True, insert_pis=True))
    root = XML.fromstring(data, parser=parser)
    if root.tag != "categories":
        raise ValueError("Expected a <categories> root in the Verint category XML.")
    return root


def decode_icd(data: bytes) -> bytes:
    xml = apply_mask(data)
    try:
        parse_xml(xml)
    except (XML.ParseError, ValueError, LookupError) as exc:
        raise ValueError(
            "Could not decode this file as a supported Verint Speech Analytics ICD export."
        ) from exc
    return xml


def term_elements(category: XML.Element) -> dict:
    elements = {}
    for field, tag in TERM_FIELDS.items():
        matches = category.findall(tag)
        if len(matches) != 1 or len(matches[0]):
            raise ValueError(f"Expected a single text-only <{tag}> in each category.")
        elements[field] = matches[0]
    return elements


def get_terms(category: XML.Element) -> dict:
    return {
        field: element.text.split(",") if element.text else []
        for field, element in term_elements(category).items()
    }


def unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = {}
    for name, value in pairs:
        if name in fields:
            raise ValueError(f"Duplicate JSON field {name!r}. Define each field only once.")
        fields[name] = value
    return fields


def validate_definition(spec: dict) -> dict:
    expected = {"name", *TERM_FIELDS}
    if not isinstance(spec, dict) or set(spec) != expected:
        raise ValueError("The category must have name, very_important, important, and avoid fields.")

    name = spec["name"]
    if not isinstance(name, str) or not name.strip() or len(name) > MAX_NAME_LENGTH:
        raise ValueError(f"Set a category name of 1–{MAX_NAME_LENGTH} characters.")
    if any(character in name for character in "\r\n\t"):
        raise ValueError("Use a single-line category name.")
    if INVALID_XML_CHARACTER.search(name):
        raise ValueError("The category name contains a character that XML cannot represent.")

    for field in TERM_FIELDS:
        terms = spec[field]
        if not isinstance(terms, list):
            raise ValueError(f"{field} must be a JSON array.")
        for index, term in enumerate(terms, start=1):
            if not isinstance(term, str) or not term.strip():
                raise ValueError(f"{field} entry {index} must be a nonempty string.")
            if any(character in term for character in ",\r\n"):
                raise ValueError(f"{field} entry {index} must be one line without commas.")
            if INVALID_XML_CHARACTER.search(term):
                raise ValueError(f"{field} entry {index} contains a character that XML cannot represent.")
    count = sum(len(spec[field]) for field in TERM_FIELDS)
    if count > MAX_TERMS:
        raise ValueError(f"The category has {count} terms. The maximum is {MAX_TERMS}.")
    if not (spec["very_important"] or spec["important"]):
        raise ValueError("Include at least one Very Important or Important term.")
    return spec


def template_category(root: XML.Element, name: str = None) -> XML.Element:
    categories = root.findall("category")
    if name is None and len(categories) == 1:
        return categories[0]
    matches = [category for category in categories if category.get("name") == name]
    if name is not None and len(matches) == 1:
        return matches[0]
    available = ", ".join(repr(category.get("name")) for category in categories)
    raise ValueError(
        f"Use --template-category to select one category by its exact name. "
        f"Available categories: {available or '(none)'}."
    )


def build_xml(source: bytes, spec: dict, base_name: str = None) -> bytes:
    definition = validate_definition(spec)
    root = parse_xml(source)
    category = template_category(root, base_name)

    for field, element in term_elements(category).items():
        element.text = ",".join(definition[field])
    category.set("name", definition["name"])
    category.set("state", "INACTIVE")

    category.tail = root[-1].tail
    root[:] = [category]
    # Preserve carriage returns decoded from character references in element text.
    xml = XML.tostring(root, encoding="utf-8").replace(b"\r", b"&#13;")
    if b"\r\n" in source:
        xml = xml.replace(b"\n", b"\r\n")
    whitespace = b" \t\r\n"
    start = source[: len(source) - len(source.lstrip(whitespace))]
    end = source[len(source.rstrip(whitespace)) :]
    return start + xml + end


def inspect_xml(xml: bytes) -> dict:
    root = parse_xml(xml)
    categories = []
    for category in root.findall("category"):
        terms = get_terms(category)
        filters = []
        for parameter in category.findall("meta-data/Param"):
            filters.append({
                "name": parameter.findtext("Name"),
                "operator": parameter.findtext("Operator"),
                "values": [
                    {"value": value.text, "display": value.get("DisplayString")}
                    for value in parameter.findall("Value")
                ],
            })
        categories.append({
            "name": category.get("name"),
            "attributes": category.attrib,
            "script_type": category.findtext("ScriptType"),
            "term_counts": {field: len(entries) for field, entries in terms.items()},
            "total_terms": sum(map(len, terms.values())),
            "terms": terms,
            "filters": filters,
        })
    return {"xml_version": root.get("Version"), "categories": categories}


def read_category_file(path: Path) -> bytes:
    if path.suffix.lower() == ".icd":
        return decode_icd(path.read_bytes())
    if path.suffix.lower() == ".xml":
        return path.read_bytes()
    raise ValueError("Use a Verint .icd or decoded .xml file.")


def encode_icd(xml: bytes) -> bytes:
    root = parse_xml(xml)
    categories = root.findall("category")
    if not categories:
        raise ValueError("Expected at least one <category> element in the XML.")
    for category in categories:
        validate_definition({"name": category.get("name"), **get_terms(category)})
    return apply_mask(xml)


def write_new(path: Path, data: bytes) -> None:
    with path.open("xb") as output:
        output.write(data)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="print category names, terms, counts, filters, and settings")
    inspect.add_argument("source", type=Path, help="ICD or XML category file")
    decode = commands.add_parser("decode", help="save the raw XML inside an ICD export")
    decode.add_argument("source", type=Path)
    decode.add_argument("output", type=Path)
    encode = commands.add_parser("encode", help="wrap category XML in the observed ICD format")
    encode.add_argument("source", type=Path)
    encode.add_argument("output", type=Path)
    build = commands.add_parser("build", help="make one inactive category from a template and term list")
    build.add_argument("template", type=Path, help="ICD or XML export with a compatible category")
    build.add_argument("spec", type=Path, help="UTF-8 JSON file listing the category name and term tiers")
    build.add_argument("output", type=Path, help="new ICD filename")
    build.add_argument("--template-category", help="exact category name in a multi-category template")
    args = parser.parse_args(argv)

    try:
        if args.command == "inspect":
            print(json.dumps(inspect_xml(read_category_file(args.source)), indent=2))
            return 0
        if args.command == "decode":
            data = decode_icd(args.source.read_bytes())
        elif args.command == "encode":
            data = encode_icd(args.source.read_bytes())
        else:
            source = read_category_file(args.template)
            spec = json.loads(
                args.spec.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_json_object
            )
            data = encode_icd(build_xml(source, spec, args.template_category))

        write_new(args.output, data)
        print(f"Wrote {args.output} ({len(data)} bytes).")
        return 0
    except FileExistsError:
        parser.exit(2, f"Error: {args.output} already exists. Choose a new output path.\n")
    except (OSError, ValueError, XML.ParseError, LookupError) as exc:
        parser.exit(2, f"Error: {exc}\n")


if __name__ == "__main__":
    # A redirected console may use an encoding that cannot display every output path.
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
