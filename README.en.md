<p align="center"><a href="README.md">中文</a> · <strong>English</strong></p>

<h1 align="center"><img src="docs/public/seal.svg" width="40" alt="Zhupi seal" align="top"> Marglot · 朱批</h1>

<p align="center">A local workbench where people and AI write LaTeX papers together. The author reads, comments, and sets direction. AI revises, compiles, and replies through the CLI and MCP.</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MPL--2.0-a83226" alt="License MPL-2.0"></a>
  <img src="https://img.shields.io/badge/Python-%E2%89%A53.11-385c7d" alt="Python ≥3.11">
</p>

<p align="center">
  <a href="#try-a-review-round">Demo</a> ·
  <a href="#use-your-own-manuscript">Your paper</a> ·
  <a href="docs/guide/workflow.md">Guide (中文)</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/public/review-dark.webp">
  <img src="docs/public/review-light.webp" width="2304" alt="A fictional paper on urban heat with a chapter outline, edits in both languages, and a comment and reply below the paragraph">
</picture>

The comment on the second paragraph asks for the size of the error. Red strikethrough marks the old wording. Both drafts now show **1.8 °C** in blue.

## Goal

Marglot helps a person and an AI write one LaTeX paper together. The author makes the judgment calls. The AI drafts, revises, and checks. Marglot connects both sides to the same manuscript so that each round trip is faster and nothing gets lost:

- **For the author**: read, comment, see this round's edits, and check the argument skeleton on one page. You can see at a glance what the AI changed and whether it followed your comments.
- **For the AI**: anything the web page can do, the CLI and MCP can do too. This includes exporting comments, revising, compiling, replying to each comment, leaving AI comments, and jumping the author's page to a given sentence.
- **Shared ground**: paragraph IDs, round snapshots, the argument skeleton, and the story file let both sides point at the same paragraph, sentence, or claim.

## Try a review round

Use Python 3.11+, Git, and pipx to open the [fictional sample paper](examples/demo-paper/manuscript/). Reading and commenting require no TeX installation.

```bash
git clone https://github.com/yangtaihong59/marglot.git
pipx install ./marglot
marglot serve --config marglot/config.toml --paper example --next-free
```

Open the local URL printed in the terminal (default port `8790`). Choose **双** for both languages and find the equation in the second paragraph.

1. **Leave a comment.** Select “the formula” in the English column, click **＋ 批注**, type “Do the exponents match in both versions?” and press Enter.
2. **Submit the round.** Click **提交批注** and confirm. Marglot saves a local snapshot of the manuscript. New comments go into the next round.
3. **Respond to comments.** You or a coauthor can export the round from the command line, revise the paper as needed, and reply to each comment.

<details>
<summary>Reply from a second terminal</summary>

Run these commands in the directory where you ran `git clone`. The first lists the latest submitted comments. If your comment has a different ID, replace `1` in the second command.

```bash
marglot export --config marglot/config.toml --paper example --print md
marglot reply --config marglot/config.toml --paper example --id 1 --status replied --reply "Yes, all three exponents are 2 in both versions."
```

This reply leaves the equation unchanged. If you edit the `.tex` files, run `marglot rebuild --config marglot/config.toml --paper example` to refresh the text. An AI assistant can also read and reply to comments via [MCP](docs/guide/mcp.md).

</details>

**Once you get a reply**, expand **历史批注** and click **改前 / 改后** to compare the paragraph with its snapshot. Choose **接受** to accept the reply or **再改** to follow up. Here are two rounds of comments on the same paragraph.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/public/readme/notes-dark.webp">
  <img src="docs/public/readme/notes-light.webp" width="1564" alt="Two rounds of comments on intro-02. One checks the exponents, the other asks whether to name the theorem. Each reply has buttons to accept or follow up.">
</picture>

## Use your own manuscript

Marglot pairs paragraphs in the Chinese original and the English translation by ID. For example, put `%%¶ intro-02` on its own line above the corresponding paragraph in [Chinese](examples/demo-paper/manuscript/zh/sections/introduction.tex) and [English](examples/demo-paper/manuscript/sections/introduction.tex). Keep the ID when moving a paragraph so its comments follow it. Edited paragraphs return to unread.

Click **读后有改动** to compare a paragraph with the version you last read. Press `r` or click **重新标为已读** at the top right of the paragraph to mark it as read again.

Marglot can discover `my-paper` automatically in a Git repository with this layout.

```text
my-papers/
└── my-paper/manuscript/
    ├── zh/main.tex    # Chinese
    └── main.tex       # English
```

<details>
<summary>Install Marglot without the demo</summary>

With Python 3.11+, Git, and pipx, run the command below. [Other installation options](docs/guide/quick-start.md)

```bash
pipx install "git+https://github.com/yangtaihong59/marglot.git"
```

</details>

From the root of your paper repository, run `marglot init-config --preset author` to preview a setup with compilation, block editing, evidence checks, and writing preferences. Add `--write` to create `marglot.toml`. Choose `basic` to start with reading and comments. For a guided tour, ask your AI assistant to follow [marglot-tutor](skills/marglot-tutor/SKILL.md).

If the demo is running, stop it with Ctrl+C. From `my-papers/`, check your environment, list the papers Marglot found, and start the server.

```bash
marglot doctor
marglot list
marglot serve --paper my-paper --next-free
```

Run `marglot init-docs --paper my-paper` to preview the detected PDF directory and build commands for each language. Review them, add `--write` to save the manifest, then run `marglot doctor` to check the configuration.

Marglot stores comments, reading progress, and review rounds in `my-paper/paper-session/review/`. Add `paper-session/` to your repository’s `.gitignore`.

<details>
<summary>Set the paper directory and compare with the last round</summary>

To compare against the last submitted round by default, create `config.local.toml` in `my-papers/`. Marglot resolves `repo` relative to the config file and `dir` relative to the repository.

```toml
repo = "."

[[papers]]
id = "my-paper"
dir = "my-paper"
manuscript = "manuscript"
default_base = "last-round"
```

```bash
marglot serve --config config.local.toml --paper my-paper --next-free
```

With `default_base` unset, Marglot chooses a sync point or falls back to Git HEAD. To include supplements or responses to reviewers, list each document in `my-paper/paper-review.toml`.

[Configuration](docs/guide/configuration.md) · [Paragraph IDs and manifests](docs/guide/manuscript.md) · [Onboarding script](skills/marglot/scripts/onboard_paper.py) · [Marglot skill](skills/marglot/SKILL.md)

</details>

## More review tools

<table>
  <tr>
    <td width="33%" valign="top">
      <a href="docs/public/readme/skeleton.webp"><img src="docs/public/readme/skeleton.webp" width="272" alt="A red line on the argument map marks a gap between heating the sample and measuring it again"></a><br>
      <strong>Argu&shy;ment map</strong><br>
      Expand a section to see gaps flagged during a <a href="docs/skeleton.md">blind reading</a>.
    </td>
    <td width="33%" valign="top">
      <a href="docs/public/readme/pdf-synctex.webp" title="Compile with -synctex=1"><img src="docs/public/readme/pdf-synctex.webp" width="272" alt="The first sentence of the introduction highlighted in both the web view and the compiled PDF"></a><br>
      <strong>PDF and SyncTeX</strong><br>
      Alt-click a sentence in the text or PDF to find it in the other view.
    </td>
    <td width="33%" valign="top">
      <a href="docs/public/readme/workspaces.webp"><img src="docs/public/readme/workspaces.webp" width="272" alt="The sample paper’s outline, text, and first-round comments tiled side by side"></a><br>
      <strong>Tiled windows and work&shy;spaces</strong><br>
      Tile the outline, text, and notes, then click a note to jump to its passage.
    </td>
  </tr>
</table>

On tablets, the bottom bar shows your reading progress. Use the two buttons on the right to jump to the previous or next unread paragraph.

On desktop, use the two split buttons to open a window to the right or below. Open ⋯ for window commands at the top and settings for this window below. In a document, this is where you choose what to display and filter. Click × to close the window. If you have unsaved edits to the source or the paper’s main argument, Marglot asks for confirmation before closing the window.

The document footer shows word and character counts for the text and your selection. You can turn counts off in Settings under Document. With the [evidence plugin](docs/guide/mcp.md#data) enabled, click a linked number in the text or a table to inspect its source and see the recalculated value.

With ⋯ in focus, press Enter or Space to open the menu. Use ↑ and ↓ to move between items. Press Esc to close the menu and return focus to ⋯.

Enable the [`block-edit` plugin](docs/guide/block-edit.md) to edit and preview LaTeX one block at a time and save changes to the `.tex` file.

<details>
<summary>Local setup and remote access</summary>

The server listens on loopback by default. KaTeX and the PDF reader come with the package. No frontend build is required. Use SSH port forwarding for remote access. To compile from the browser, enable the `builds` plugin.

[Security and access](docs/guide/security.md)

</details>

<details>
<summary>Extensions and development</summary>

Plugins can add UI, commands, and review event handlers. Plugin commands are also available through MCP. The `author` preset groups actions into nine tools. Use `action="help"` to check parameters and follow `nextSteps` to explore review rounds, evidence, and the argument outline.

- [Plugin overview](docs/plugins/index.md) · [Development guide](PLUGINS.md) · [Minimal plugin](examples/marglot-hello/) · [Window design guidelines](skills/marglot-ui-design/SKILL.md)
- [CLI and MCP](docs/guide/mcp.md) · [LaTeX rendering rules](docs/guide/render-rules.md)
- [Upgrade from paper-review](docs/guide/upgrade.md) · [Changelog](CHANGELOG.md)

</details>

<details>
<summary>Run tests</summary>

Run these commands in a virtual environment from the Marglot source directory.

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
