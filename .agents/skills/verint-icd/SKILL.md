---
name: verint-icd
description: Build an inactive Verint Speech Analytics category from an ICD or XML export and a JSON term list. Use for category definition tasks that require inspecting an export, replacing its terms, or converting between ICD and XML.
license: MIT
---

# Verint Speech Analytics ICD

Use [scripts/verint_icd.py](scripts/verint_icd.py) with Python 3.9 or later. Resolve the script relative to this skill folder and pass the user's actual file paths. The CLI reads and writes local files.

## Build a category

1. Use an ICD exported for future import, or its decoded XML, from the destination Verint project. Select a template with the intended scope and ranking settings. If the export contains several categories, run `inspect` and use `--template-category` with the exact name. Ask for an export if the user requests an ICD and supplies only terms.
2. Write UTF-8 JSON with `name`, `very_important`, `important`, and `avoid`. Always include all three tier arrays, using `[]` for an empty tier. Each array replaces the corresponding term list in the template.

   ```json
   {
     "name": "Delivery Status",
     "very_important": ["delivery NEAR delayed", "\"where is my order\""],
     "important": ["\"tracking number\""],
     "avoid": ["\"delivery confirmation\""]
   }
   ```

3. Preserve the user's term order, quotes, speaker prefixes, and operators. Use one expression per entry, with no literal commas or line breaks. Keep the name within 54 characters and the combined list within 30 entries, including Avoid entries. Require at least one Very Important or Important term. If the user supplies too many entries, report the count and confirm which terms to keep unless they delegated prioritization.
4. Run the build command with a new output path, then inspect the generated ICD. These examples use paths relative to the skill folder. Use `py -3` on Windows if it is the available launcher.

   ```sh
   python3 scripts/verint_icd.py build template.icd category.json output.icd
   python3 scripts/verint_icd.py inspect output.icd
   ```

5. Verify one `INACTIVE` category with the expected name and exact terms in all three tiers. Compare the filter values and ranking attributes with the selected template. Return the ICD file and report the results of local inspection. Treat import and activation in Verint as separate actions that require user authorization.

## Inspect or convert an export

```sh
python3 scripts/verint_icd.py inspect export.icd
python3 scripts/verint_icd.py decode export.icd category.xml
python3 scripts/verint_icd.py encode category.xml rebuilt.icd
```

Use `inspect` for term lists, attributes, and filters. Report raw ranking values as stored. Use `encode` for intentional XML edits, then inspect the output. The CLI checks structure and term-list limits when encoding. Verint evaluates query semantics and resolves effective filters during import and testing.

If shell access or file output is unavailable, provide the proposed JSON and build command for a category request, or the relevant inspect, decode, or encode command for an export request.
