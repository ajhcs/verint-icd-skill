# Hosted Verint ICD MCP

The Worker is configured for `https://verint-icd.open-informatics.org/mcp` under Open Informatics. It uses the same Python converter as the local skill and serves a public connection without sign-in or access to Verint.

## Connect and try the tools

After the Worker is live, add the URL as a Streamable HTTP connection in your MCP client. Register it in Codex with this command.

```sh
codex mcp add verint-icd --url https://verint-icd.open-informatics.org/mcp
```

Try asking for a fictional Delivery Status category with `delivery NEAR delayed` as a Very Important term, `"tracking number"` as Important, and `"delivery confirmation"` as Avoid. Ask the tool to validate the list and build it using the fictional template. The expected result is three terms and one inactive ICD category with the template's fictional filters.

| Tool | Job |
| --- | --- |
| `validate_category` | Check the category name and all three tiers. Return the original definition and counts. |
| `inspect_category_export` | Report exact terms, category states, raw ranking attributes, and filters from a sanitized export. |
| `build_inactive_category` | Replace all three tiers in one chosen template category. Return the inactive ICD and inherited settings. |
| `convert_category_export` | Turn an ICD into its original XML bytes or wrap validated XML as an ICD. Preserve category states. |

The [fictional definition](../examples/category.json) and [fictional XML](../examples/template.xml) are safe examples. Custom exports use a `document` or `template` object with `format` and `data`. Use `xml` for UTF-8 text, `xml_base64` for exact XML bytes, and `icd_base64` for an ICD. Use standard padded Base64 without line breaks. The limit is 24 KiB per file. Confirm the document is safe to send before invoking a tool with it. For an export containing multiple categories, inspect it and select an exact, unique `template_category` for the build.

Build and conversion results return an embedded MCP resource and an `artifact` object with the filename, Base64 bytes and SHA-256. Use the client's resource-saving support or decode the bytes programmatically and compare the checksum. Save the result to a new file. File presentation varies by MCP client.

Use the [local workflow](../README.md#build-your-first-category) with confidential data or a real destination-project template. A structural check preserves ranking settings and filter values. Use **Test Category** in the destination Verint project to verify query behavior and effective filters.

## Build and qualify the Worker

Use Node.js 22.12 or later, [uv](https://docs.astral.sh/uv/), and Python 3.14 for the Worker project. The original CLI only requires Python 3.9 or later.

```sh
python3 -m unittest discover -s tests -v
cd hosted
npm ci
uv sync --locked
uv run pywrangler dev --local --ip 127.0.0.1
```

Run the smoke test and dry-run build from `hosted/` in a second terminal.

```sh
uv run python smoke.py http://127.0.0.1:8787/mcp
uv run pywrangler deploy --dry-run --outdir ../local/worker-bundle
```

Wrangler stages the original CLI, release identity and fictional examples into the Worker at build time. The lockfiles pin Wrangler and the Python environments. The smoke test checks legacy and stateless MCP connections, output checksums, exact round trips, required confirmation, health, and the HTTP limits.

## Release on Cloudflare

1. Build from the reviewed commit. Set `CLOUDFLARE_ACCOUNT_ID` to the account that owns the `open-informatics.org` zone. Check `wrangler whoami` and confirm the Worker name and custom domain in [wrangler.jsonc](wrangler.jsonc).
2. For the approved target, run `uv run pywrangler deploy` from `hosted/`. Record the Cloudflare version and source commit. The Worker has its own custom domain and build. The Open Informatics homepage and existing services have their own releases.
3. Run `uv run python smoke.py https://verint-icd.open-informatics.org/mcp` from an external client. Confirm health and tool identity match [server.json](../server.json). If a later release breaks compatibility, roll the Worker back to its previous verified version and rerun the smoke test.
4. Check Cloudflare request counts, latency, Worker errors, and HTTP 429s after rollout. The public route applies an approximate request limit per connection IP and Cloudflare location. The Worker disables application logs and processes tool payloads in memory.

[Cloudflare custom domains](https://developers.cloudflare.com/workers/configuration/routing/custom-domains/) · [Python Workers](https://developers.cloudflare.com/workers/languages/python/)

## Publish to the MCP Registry

The root [server.json](../server.json) describes the remote endpoint. After the live smoke test passes, use the official publisher from the repository root. Authenticate as `ajhcs` for the `io.github.ajhcs/verint-icd` namespace. Publish with a new version whenever you need to update the listing.

```sh
mcp-publisher validate
mcp-publisher login github
mcp-publisher publish
```

Read the entry back from the registry and compare its endpoint and version with `server.json`. [Official publishing guide](https://github.com/modelcontextprotocol/registry/blob/main/docs/modelcontextprotocol-io/quickstart.mdx) · [Remote-server metadata](https://github.com/modelcontextprotocol/registry/blob/main/docs/modelcontextprotocol-io/remote-servers.mdx)

## Prepare the ChatGPT Directory submission

Build a review ZIP from the repository root. It includes the remote MCP connection, the hosted category skill, an icon, the service URLs, five positive cases, and three negative cases.

```sh
python3 hosted/package_chatgpt.py --output local/verint-icd-0.1.0-chatgpt.zip
```

Review the service's privacy and terms pages before submission. After uploading the ZIP, connect the MCP in the developer dashboard and store the exact challenge value from the dashboard using `wrangler secret put OPENAI_APPS_CHALLENGE` in the selected account. Confirm that `/.well-known/openai-apps-challenge` returns that value as plain text.

Run the [review cases](chatgpt/.codex-plugin/plugin.json) with synthetic inputs in ChatGPT desktop and mobile. Verify how the clients present returned file resources. Record the walkthrough and provide a reviewer-accessible video URL in the dashboard or rebuild with `--demo-url` and a new ZIP path. Submit for review and publish the approved package from the dashboard. [OpenAI submission guide](https://developers.openai.com/plugins/deploy/submission)

### Check the same result on desktop and mobile

Set up the custom MCP connection in [ChatGPT on the web](https://chatgpt.com/plugins) from a workspace that can add an MCP server. Use the installed plugin in a fresh desktop chat and again in the mobile app if the plugin appears there. Record which client selected each tool and whether it could save the returned ICD. [OpenAI custom MCP testing guide](https://developers.openai.com/plugins/deploy/connect-chatgpt)

> Use Verint ICD Category Tools to validate a fictional category named Delivery Status. Its only Very Important term is `delivery NEAR delayed`, its only Important term is `"tracking number"`, and its only Avoid term is `"delivery confirmation"`. Preserve the quotation marks. Build it with the built-in fictional template. Show the term count, state, and SHA-256 and offer the ICD download.

The expected tool calls are `validate_category` and `build_inactive_category`. Check for three terms, state `INACTIVE`, and SHA-256 `b503a68438bc6429dfd7f488929caf2c6baf41284fd90888128660f70a58f548`.
