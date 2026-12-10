---
name: verint-icd-hosted
description: Use the hosted Verint ICD tools to validate Speech Analytics category terms and inspect, build, or convert fictional or sanitized category exports.
---

# Verint ICD category workflow

Use the connected Verint ICD tools for category operations. For production exports, private terms, and real destination-project templates, direct the user to the [local Verint ICD skill](https://github.com/ajhcs/verint-icd-skill#build-your-first-category) without including the private data in a tool call.

- Use `validate_category` to check a draft. Send `name`, `very_important`, `important`, and `avoid`. Keep the user's expression text and order. Use an empty array for an unused tier. Resolve feedback from the tool before building.
- Before inspecting, converting, or building with a supplied export, ask the user to confirm that it is fictional or sanitized and may be sent to the hosted service. Then set `confirmed_sanitized` to true. Use `inspect_category_export` to identify the exact template category when the export contains more than one.
- Use `build_inactive_category` for an inactive export. Omit the template only for an explicit fictional example. Report the state and inherited filter and ranking settings. Send users to Test Category in Verint to check expression behavior and effective filters.
- Use `convert_category_export` for an ICD/XML round trip. Prefer `xml_base64` when the original XML encoding or exact bytes matter. Conversion preserves category states.

When a tool returns a file, use the returned artifact bytes and checksum. Offer a download if the client can save the artifact. If the client cannot save it, say so and give the user the category JSON or the applicable local command. Keep Base64 blobs out of the conversation unless the user asks for them.
