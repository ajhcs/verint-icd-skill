import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / ".agents" / "skills" / "verint-icd" / "scripts" / "verint_icd.py"
sys.path.insert(0, str(SCRIPT.parent))

import verint_icd as icd


TEMPLATE = b"""
<categories Version="10.0.0.0">
  <category name="Fictional Delivery Template" id="8" identity="101"
            state="ACTIVE" min-cat-rank="2" min-export-cat-rank="3">
    <ScriptType>0</ScriptType>
    <key-terms>delivery NEAR address</key-terms>
    <support-terms />
    <avoid-terms />
    <meta-data>
      <Param>
        <Name>GroupsList</Name>
        <Operator>OR</Operator>
        <Value DisplayString="Fictional Dispatch">101</Value>
      </Param>
    </meta-data>
  </category>
</categories>
""".replace(b"\n", b"\r\n")


def example() -> dict:
    return json.loads((REPO / "examples" / "category.json").read_text(encoding="utf-8"))


class FormatTests(unittest.TestCase):
    def test_observed_wrapper_and_exact_round_trip(self):
        data = b"\x00" * 2005
        masked = icd.apply_mask(data)
        self.assertEqual(masked[:12].hex(), "0d17864d23074cfedfc185f1")
        self.assertEqual(masked[:1000], masked[1000:2000])
        encoded = icd.encode_icd(TEMPLATE)
        self.assertEqual(icd.decode_icd(encoded), TEMPLATE)

    def test_build_keeps_filters_and_settings_and_changes_state(self):
        spec = example()
        spec["name"] = 'Entregas & "Status"'
        spec["very_important"].append('C:"recepción demorada"')
        source = TEMPLATE.replace(b">101</Value>", b">101&#13;102</Value>")
        original = icd.inspect_xml(source)["categories"][0]
        result = icd.build_xml(source, spec)
        category = icd.inspect_xml(icd.decode_icd(icd.encode_icd(result)))["categories"][0]
        self.assertEqual(category["attributes"], {
            **original["attributes"], "name": spec["name"], "state": "INACTIVE"
        })
        self.assertEqual(category["filters"], original["filters"])
        self.assertEqual(category["script_type"], original["script_type"])
        self.assertEqual(category["term_counts"], {"very_important": 3, "important": 1, "avoid": 1})
        self.assertEqual(category["total_terms"], 5)
        self.assertEqual(category["terms"], {field: spec[field] for field in icd.TERM_FIELDS})

    def test_choose_one_category_from_multiple(self):
        root = icd.parse_xml(TEMPLATE)
        other = icd.parse_xml(TEMPLATE)[0]
        other.set("name", "Another Template")
        other.set("id", "50")
        root.append(other)
        source = icd.XML.tostring(root)
        with self.assertRaisesRegex(ValueError, "--template-category"):
            icd.build_xml(source, example())
        result = icd.build_xml(source, example(), "Another Template")
        categories = icd.inspect_xml(result)["categories"]
        self.assertEqual(len(categories), 1)
        self.assertEqual(categories[0]["attributes"]["id"], "50")

    def test_limit_counts_all_tiers_including_avoid(self):
        spec = example()
        spec["very_important"] = [f"example {index}" for index in range(28)]
        self.assertEqual(icd.inspect_xml(icd.build_xml(TEMPLATE, spec))["categories"][0]["total_terms"], 30)
        spec["avoid"].append("extra term")
        with self.assertRaisesRegex(ValueError, "31 terms"):
            icd.build_xml(TEMPLATE, spec)

    def test_rejects_unsupported_file_and_ambiguous_term_delimiter(self):
        with self.assertRaisesRegex(ValueError, "supported Verint"):
            icd.decode_icd(b"%PDF")
        spec = example()
        spec["important"].append("a term, with a comma")
        with self.assertRaisesRegex(ValueError, "without commas"):
            icd.build_xml(TEMPLATE, spec)
        with self.assertRaisesRegex(ValueError, "document type"):
            icd.parse_xml(b'<!DOCTYPE categories><categories />')

    def test_rejects_missing_or_duplicate_term_buckets(self):
        for replacement in (b"", b"<avoid-terms /><avoid-terms />"):
            bad_xml = TEMPLATE.replace(b"<avoid-terms />", replacement)
            for operation in (icd.encode_icd, icd.inspect_xml):
                with self.assertRaisesRegex(ValueError, "single text-only <avoid-terms>"):
                    operation(bad_xml)

    def test_rejects_characters_the_xml_cannot_represent(self):
        spec = example()
        spec["name"] = "Delivery \u0000 Status"
        with self.assertRaisesRegex(ValueError, "category name.*XML cannot represent"):
            icd.validate_definition(spec)
        spec = example()
        spec["important"] = ["delivery \ud800"]
        with self.assertRaisesRegex(ValueError, "important entry 1.*XML cannot represent"):
            icd.build_xml(TEMPLATE, spec)

    def test_cli_build_inspect_decode_and_protect_existing_files(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "template.icd"
            source.write_bytes(icd.encode_icd(TEMPLATE))
            target = base / "generated.icd"
            cli = [sys.executable, str(SCRIPT)]
            command = cli + ["build", str(source), str(REPO / "examples" / "category.json"), str(target)]
            subprocess.run(command, check=True, capture_output=True)
            data = target.read_bytes()
            report = json.loads(subprocess.check_output(cli + ["inspect", str(target)]))
            self.assertEqual(report["categories"][0]["total_terms"], 4)

            decoded = base / "decoded.xml"
            subprocess.run(cli + ["decode", str(target), str(decoded)], check=True, capture_output=True)
            rebuilt = base / "rebuilt.icd"
            subprocess.run(cli + ["encode", str(decoded), str(rebuilt)], check=True, capture_output=True)
            self.assertEqual(rebuilt.read_bytes(), data)

            duplicate = subprocess.run(command, capture_output=True)
            self.assertEqual(duplicate.returncode, 2)
            self.assertIn(b"already exists", duplicate.stderr)
            self.assertEqual(target.read_bytes(), data)
            self.assertEqual(source.read_bytes(), icd.encode_icd(TEMPLATE))

    def test_cli_rejects_duplicate_json_fields_before_writing(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "template.xml"
            source.write_bytes(TEMPLATE)
            spec = base / "category.json"
            spec.write_text(
                '{"name": "Delivery Status", "very_important": [], '
                '"important": ["first"], "important": ["second"], "avoid": []}',
                encoding="utf-8",
            )
            target = base / "generated.icd"
            command = [sys.executable, str(SCRIPT), "build", str(source), str(spec), str(target)]

            result = subprocess.run(command, capture_output=True)

            self.assertEqual(result.returncode, 2)
            self.assertIn(b"Duplicate JSON field 'important'", result.stderr)
            self.assertFalse(target.exists())

    def test_cli_writes_unicode_filename_with_legacy_output_encoding(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "template.xml"
            source.write_bytes(TEMPLATE)
            spec = REPO / "examples" / "category.json"
            target = base / "\u914d\u9001.icd"
            command = [sys.executable, str(SCRIPT), "build", str(source), str(spec), str(target)]

            result = subprocess.run(
                command, env={**os.environ, "PYTHONIOENCODING": "cp1252"}, capture_output=True
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            category = icd.inspect_xml(icd.decode_icd(target.read_bytes()))["categories"][0]
            self.assertEqual(category["name"], "Delivery Status")


if __name__ == "__main__":
    unittest.main()
