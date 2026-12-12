<p align="center"><a href="README.md">中文</a> | <strong>English</strong></p>

<p align="center">
  <img src="docs/public/seal.svg" width="72" height="72" alt="Zhupi seal">
</p>

<h1 align="center">Marglot · 朱批</h1>

<p align="center">Review Chinese and English LaTeX manuscripts locally, with side-by-side paragraphs, annotations, and round-by-round diffs.</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MPL--2.0-a83226" alt="License MPL-2.0"></a>
  <img src="https://img.shields.io/badge/Python-%E2%89%A53.11-385c7d" alt="Python ≥3.11">
  <img src="https://img.shields.io/badge/frontend-no%20build%20step-57606a" alt="Frontend requires no build step">
</p>

## Quick start

With Python 3.11+, Git, and pipx, run these commands from your manuscript repository:

```bash
pipx install "git+https://github.com/yangtaihong59/marglot.git"
marglot doctor
marglot serve
```

Open [127.0.0.1:8790](http://127.0.0.1:8790/). Switch to the dual-language view (双) and select text to leave your first annotation. [Installation guide](docs/guide/quick-start.md)

<details>
<summary>Run the fictional demo from source</summary>

```bash
git clone https://github.com/yangtaihong59/marglot.git
cd marglot
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m marglot serve --paper example
```

</details>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/public/review-dark.webp">
  <img src="docs/public/review-light.webp" width="2304" alt="A fictional manuscript in Marglot with a table of contents, bilingual text, inline diffs, and annotations">
</picture>

## Features

<table>
  <tr>
    <td width="50%">
      <img src="docs/public/readme/bilingual.webp" width="400" alt="Parallel Chinese and English text with a note below the highlighted quote"><br>
      <strong>Bilingual reading and annotations</strong><br>
      Read aligned paragraphs and leave notes next to the quoted text.
    </td>
    <td width="50%">
      <img src="docs/public/readme/round-diff.webp" width="400" alt="Inline additions and deletions compared with the previous round"><br>
      <strong>Round diffs</strong><br>
      Compare against the previous round’s snapshot to see edits in context.
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/public/readme/pdf-synctex.webp" width="400" alt="The same sentence is highlighted in the text and the PDF"><br>
      <strong>PDF and SyncTeX</strong><br>
      Jump to the same sentence in the web text and the compiled PDF.
    </td>
    <td width="50%">
      <img src="docs/public/readme/skeleton.webp" width="400" alt="Argument map with blind-reading flags and a red line connecting two sentences"><br>
      <strong>Argument map and blind reading</strong><br>
      Expand the argument down to each sentence and overlay gaps a blind reader flagged.
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/public/readme/workspaces.webp" width="400" alt="Workspace numbers, a close button, and the undo prompt"><br>
      <strong>Tiled windows and workspaces</strong><br>
      Arrange the outline, text, PDF, and notes around the task at hand.
    </td>
    <td width="50%">
      <img src="docs/public/readme/block-edit.webp" width="400" alt="A LaTeX editor with live preview inside a manuscript paragraph"><br>
      <strong>Block editing</strong><br>
      Enable the plugin to edit and preview a block of LaTeX in place.
    </td>
  </tr>
</table>

## A review round

```mermaid
flowchart LR
  A["Annotate"] --> B["Submit round and snapshot"]
  B --> C["Revise / AI replies via MCP"]
  C --> D["Compare and verify"]
  D --> E["Next round"]
```

[Review workflow](docs/guide/workflow.md) · [CLI and MCP](docs/guide/mcp.md)

## Use your own manuscript

Save the following as `config.local.toml` to load `../my-papers/my-paper/manuscript/`:

```toml
repo = "../my-papers"

[[papers]]
id = "my-paper"
dir = "my-paper"
manuscript = "manuscript"
```

```bash
marglot serve --config config.local.toml --paper my-paper
```

Use the same `%%¶` ID for matching paragraphs. For a paper with several documents, list the main text, supplements, and reviewer responses in `paper-review.toml`.

[Configuration](docs/guide/configuration.md) · [Paragraph IDs and document manifests](docs/guide/manuscript.md) · [Marglot skill](skills/marglot/SKILL.md) · [Manuscript onboarding script](skills/marglot/scripts/onboard_paper.py)

<details>
<summary>Local deployment and data</summary>

The server listens on loopback by default. KaTeX and the PDF reader come with the package. Notes, read status, and round records live in each paper’s `paper-session/review/` directory. Use SSH port forwarding for remote access. Source editing and manuscript compilation require their respective plugins.

[Security and access](docs/guide/security.md) · [Block editing](docs/guide/block-edit.md)

</details>

<details>
<summary>Extensions and development</summary>

Plugins can add UI, commands, and review event handlers. Plugin commands are also available through MCP.

- [Plugin overview](docs/plugins/index.md) · [Development guide](PLUGINS.md) · [Minimal plugin](examples/marglot-hello/)
- [Argument skeleton](docs/skeleton.md) · [LaTeX rendering rules](docs/guide/render-rules.md)
- [Upgrade from paper-review](docs/guide/upgrade.md) · [Changelog](CHANGELOG.md)

</details>

<details>
<summary>Run tests</summary>

In a virtual environment, run:

```bash
python -m pip install -e ".[dev]"
python -m playwright install chromium
python -m pytest
ruff check .
```

</details>

<details>
<summary>License</summary>

Marglot uses the [Mozilla Public License 2.0](LICENSE). Bundled [KaTeX](static/vendor/katex/LICENSE) and [CodeMirror 6](static/vendor/codemirror/LICENSE) use the MIT License. [PDF.js](static/vendor/pdfjs/LICENSE) uses Apache-2.0.

</details>
