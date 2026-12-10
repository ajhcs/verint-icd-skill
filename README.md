# Verint ICD Category Skill

Build an inactive Verint Speech Analytics category from a project export and a JSON list of terms. The tool also lets you inspect existing `.icd` files, decode them to XML, and encode edited XML back to `.icd`. It runs locally with Python 3.9 or later and uses only the standard library.

## Hosted MCP

The Cloudflare Worker exposes term-list validation, inspection, inactive category builds, and ICD/XML conversion over Streamable HTTP. Use fictional or sanitized inputs with the hosted service. Use the local workflow below for production exports, private category terms, and destination-project templates.

See the [hosted MCP guide](hosted/README.md) for the connection, a fictional example, and the checks for deploying and listing a release.

## Build your first category

1. Create a `local/` folder in the repository root. Git ignores it.
2. In the destination Verint project, open **Speech Analytics → Design → Categories**. Select a category with the filter and ranking settings you want to reuse. Under **Additional Actions → Export Category Definitions**, choose **Export to file for future import** and save the selected category as `local/template.icd`. [Verint export instructions](https://wfo.mon2.verintcloudservices.com/onlinehelp/en_us/Speech/Export_Category_Definitions.htm)
3. Copy [examples/category.json](examples/category.json) to `local/category.json`. Edit the category name and include every term you want in the new category. The new term lists replace all three lists from the template.
4. Run these commands from the repository root. On Windows, substitute `py -3` for `python3` if you use the Python launcher.

```sh
python3 .agents/skills/verint-icd/scripts/verint_icd.py inspect local/template.icd
python3 .agents/skills/verint-icd/scripts/verint_icd.py build local/template.icd local/category.json local/new-category.icd
python3 .agents/skills/verint-icd/scripts/verint_icd.py inspect local/new-category.icd
```

If the export contains several categories, add `--template-category "Existing Category Name"` to the build command, using the exact name from `inspect`.

The result contains one category with state `INACTIVE`. The tool carries over the selected category's filters, ranking attributes, internal IDs, and script type. Compare the output's name, all three term lists, and filter values with what you intended. Give the new category a distinct name if you plan to keep both categories in Verint.

## Category JSON

```json
{
  "name": "Delivery Status",
  "very_important": ["delivery NEAR delayed", "\"where is my order\""],
  "important": ["\"tracking number\""],
  "avoid": ["\"delivery confirmation\""]
}
```

Use all four fields, with an empty array (`[]`) for any unused tier. Verint documents a 54-character name limit, at least one Very Important or Important term, and a maximum of 30 terms or phrases per category. Include Avoid entries in the total. [Category properties](https://wfo.mon2.verintcloudservices.com/onlinehelp/en_us/Speech/anl_SAUg/anl_SAUg_cat_define_properties.htm) · [Category terms](https://wfo.mon2.verintcloudservices.com/onlinehelp/en_us/Speech/anl_SAUg/anl_SAUg_cat_terms_in_definition.htm)

Put one expression per array entry. Escape straight double quotes as `\"` inside a JSON string. The observed format uses commas to separate entries, so individual expressions must be single-line strings without literal commas. The CLI preserves the decoded term text and checks the file structure. Use Verint to check which operators are valid in a category definition and how the terms rank interactions. [Verint search operators](https://wfo.mon2.verintcloudservices.com/onlinehelp/en_us/Speech/anl_SAUg/anl_SAUg_operators.htm)

## Use the agent skill

In Codex, open the repository and invoke `$verint-icd`. Other clients that support Agent Skills can use the entire `verint-icd` folder under their documented skills directory. A terminal-capable agent can also follow [SKILL.md](.agents/skills/verint-icd/SKILL.md) directly. [Codex skill discovery](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills) · [Agent Skills specification](https://agentskills.io/specification)

> Use $verint-icd to build an inactive Delivery Status category from local/template.icd and local/category.json. Save it as local/delivery-status.icd and check the three term tiers and the inherited filters.

With text chat, ask for the four-field JSON and run the build command locally. Use fictional terms in shared examples. Production exports and decoded reports may contain employee names, group IDs, project filters, and internal metadata. Keep them outside the repository or under the ignored `local/` directory.

## CLI reference

Run `python3 .agents/skills/verint-icd/scripts/verint_icd.py --help` for command options. File-writing commands require a new output path.

| Command | Input | Result |
| --- | --- | --- |
| `inspect INPUT` | ICD or decoded XML | JSON with category attributes, terms, counts, and filter values |
| `build TEMPLATE SPEC OUTPUT` | ICD or decoded XML template plus a JSON specification | One inactive category as an ICD |
| `decode INPUT OUTPUT` | ICD | The original XML bytes |
| `encode INPUT OUTPUT` | Category XML | The validated XML bytes wrapped in the observed ICD format |

For intentional XML edits, decode the ICD to a new file, edit the XML, then encode it to a new ICD and inspect the result.

```sh
python3 .agents/skills/verint-icd/scripts/verint_icd.py decode local/template.icd local/category.xml
python3 .agents/skills/verint-icd/scripts/verint_icd.py encode local/category.xml local/re-encoded.icd
python3 .agents/skills/verint-icd/scripts/verint_icd.py inspect local/re-encoded.icd
```

For supported exports that pass encoding validation, decoding and re-encoding unchanged XML reproduces the original ICD bytes. Encoding preserves the XML's existing category states. Build explicitly sets the state to `INACTIVE`.

## Import and test in Verint

1. In **Design → Categories**, open **Additional Actions → Import Category Definitions**. Select the generated ICD, choose **Categories**, and continue. [Verint import instructions](https://wfo.mon2.verintcloudservices.com/onlinehelp/en_us/Speech/Import_Category_Definitions.htm)
2. If Verint reports a duplicate name, choose **Rename imported categories** to keep a separate copy. Choose **Overwrite existing categories** only when you intend to replace the existing category.
3. After import, open the category and verify its term tiers, minimum ranking, and effective filters. Some filters depend on the source and destination systems. Run **Test Category** before activating or publishing the category. [Filter behavior across systems](https://wfo.mon2.verintcloudservices.com/onlinehelp/en_us/Speech/anl_SAUg/anl_SAUg_cat_definition_export.htm) · [Verint category testing](https://wfo.mon2.verintcloudservices.com/onlinehelp/en_us/Speech/anl_SAUg/anl_SAUg_cat_test_save_activate.htm)

## Compatibility and tests

The CLI targets ordinary Speech Analytics category exports with the observed `<categories Version="10.0.0.0">` XML structure and repeating XOR wrapper. The XML version identifies the observed file structure. Compatibility with other formats, including Emotions and real-time definitions, is unverified.

The test suite uses synthetic XML and exercises the build, inspection, and round-trip commands without a Verint account. A local pass verifies file handling. Import and category testing in your project verify the effective filters and term behavior.

```sh
python3 -m unittest discover -s tests -v
```

| If you see | Check |
| --- | --- |
| `Could not decode this file` | Use a Speech Analytics category definition exported **for future import**. The category definition report is a PDF. |
| `Use --template-category` | Run `inspect` and pass the exact name of one category. |
| `Expected a single text-only element` | Check that the category has all three term buckets, including empty ones. |
| `Output already exists` | Choose a new output filename. |

## License

Distributed under the [MIT License](LICENSE).
