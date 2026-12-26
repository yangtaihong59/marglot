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

This reply leaves the equation unchanged. If you edit the `.tex` files, run `marglot rebuild --config marglot/config.toml --paper example` to check the result, then run `marglot sync-reader --config marglot/config.toml --paper example` to update open reading windows. An AI assistant can also read and reply to comments via [MCP](docs/guide/mcp.md).

</details>

**Once you get a reply**, expand **历史批注** and click **改前 / 改后** to compare the paragraph with its snapshot. Choose **接受** to accept the reply or **再改** to follow up. Here are two rounds of comments on the same paragraph.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/public/readme/notes-dark.webp">
  <img src="docs/public/readme/notes-light.webp" width="1564" alt="Two rounds of comments on intro-02. One checks the exponents, the other asks whether to name the theorem. Each reply has buttons to accept or follow up.">
</picture>

## Use your own manuscript

Marglot pairs paragraphs in different language versions by ID. For example, put `%%¶ intro-02` on its own line above the corresponding paragraph in [Chinese](examples/demo-paper/manuscript/langs/zh/sections/introduction.tex) and [English](examples/demo-paper/manuscript/langs/en/sections/introduction.tex). Keep the ID when moving a paragraph so its comments follow it. Edited paragraphs return to unread.

Click **读后有改动** to compare a paragraph with the version you last read. Press `r` or `→`, or click **重新标为已读** at the top right of the paragraph to mark it as read again. When focus is in a reader window (outside editable fields, menus, and dialogs), you can also use `↓` / `u` and `↑` / `p` for next/previous unread paragraph, `←` / `d` to toggle the current paragraph’s diff, and `→` / `r` to toggle read status. To mark all unread paragraphs in the current language view, choose **⋯ → 全部标为已读** and confirm. This includes paragraphs hidden by filters. Click **撤销** in the notification to undo.

If you delete a paragraph or heading with comments, open **批注列表** or click **待确认** in the top bar to jump to **原段落已删除的批注** at the end of the document. You can still accept replies or ask follow-up questions there.

Marglot can discover `my-paper` automatically in a Git repository with this layout.

See the [example manifest](examples/demo-paper/paper-review.toml). Before upgrading, back up your papers and review database, remove the old sync plugin from your configuration and follow the [migration guide](docs/guide/migration.md).

```text
my-papers/
└── my-paper/
    ├── paper-review.toml
    └── manuscript/langs/
        ├── zh/main.tex    # Chinese
        └── en/main.tex       # English
```

<details>
<summary>Install Marglot without the demo</summary>

With Python 3.11+, Git, and pipx, run the command below. [Other installation options](docs/guide/quick-start.md)

```bash
pipx install "git+https://github.com/yangtaihong59/marglot.git"
```

</details>

Run `marglot init-config` in the paper repository to preview the `default` preset. Add `--write` to create `marglot.toml`. Omitting `enable` turns on [nine official extension plugins](docs/plugins/index.md), including the argument skeleton, compilation, block editing, and evidence checks. Bilingual manuscripts use the bundled sync script automatically. For the basics, run `marglot init-config --preset minimal --write` or set `enable = []` under `[plugins]` in an existing file. For a guided tour, ask your AI assistant to follow [marglot-tutor](skills/marglot-tutor/SKILL.md).

Open **设置 → 插件** to browse, search, and toggle plugins across **官方 · 基础** (official base), **官方 · 扩展** (official extensions), and **第三方** (third-party) sections, or run `marglot plugins` and use `marglot plugins enable NAME` / `disable NAME`. In the web UI, toggles are staged as a draft with live dependency hints and applied automatically when you leave the plugin tab or close settings (preserving workspaces and scroll positions). Marglot saves overrides in your user configuration directory for each repository and configuration file. They take precedence over the main configuration. Run `marglot doctor` to find the file.

**Check the manuscript and its build commands first.** Saving source edits writes to the original `.tex` file. If `paper-review.toml` declares a `build` command, Marglot runs it by default after saving.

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

## Briefs

AI sessions can write experiment results, overnight progress, and items awaiting decisions to the global briefs store (`$XDG_DATA_HOME/marglot/briefs/` by default, or `[briefs] dir` in your main config). Open **简报** (Briefs) in the web UI to review items grouped by state (`waiting` pinned at the top, `done` collapsed) and leave inline comments. Sessions check pending comments with `marglot brief inbox --session exp-agent` and reply with `note show` / `reply --paper _briefs`.

When briefs are waiting for a decision or have pending replies, a compact pill appears in the top bar (or in the ⋯ menu on narrow screens). Opening **简报** from the launcher, clicking the top-bar pill, or running `marglot ui briefs` (MCP `ui(action="briefs")`) opens the briefs list on the left and the first waiting brief on the right (or just the list if none are waiting). Briefs support internal `marglot:` links (generated and verified with `marglot brief link`) and read-only migration from an existing board directory via `marglot brief import-board ~/board --dry-run` and `marglot brief import-board ~/board`. See the [briefs guide](docs/guide/briefs.md).

## Upgrade

If your version lacks `upgrade` and you installed from a local clone with pipx, update manually once. Check that your original Marglot clone has a clean working tree, then run these commands from that directory.

```bash
git pull --ff-only
pipx install --force .
```

For later updates, run `marglot upgrade --check` to see what changed, `marglot upgrade` and enter `y` to confirm, or `marglot --version` to print the current commit date and short hash. Restart the service with your usual command. See the [upgrade guide](docs/guide/quick-start.md#upgrade-faq) for other installation methods.

### Automatic update checks

When `marglot serve` runs, a background thread performs a read-only check against upstream every 6 hours without sending any local data, caching the result in `$XDG_CACHE_HOME/marglot/update.json`. If a newer commit is found, the top bar shows an update notice panel where local users can click **升级并重启** to upgrade in the background and restart the server in place. Interactive CLI commands print at most one reminder line per day on stderr (`--json`, MCP, and non-TTY runs are unaffected).

To disable automatic update checks, turn off **自动检查更新** under **设置 → 常规**, or set the environment variable `MARGLOT_NO_UPDATE_CHECK=1`.

## More review tools

Open **阅读** (Reader), **批注列表** (Comments), or **帮助** (Help) from the launcher. Window titles show the app and current item, such as **阅读 · 补充材料**.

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

The document footer shows word and character counts for the text and your selection. You can turn counts off in **设置 → 常规 → 文档显示**. With the [evidence plugin](docs/guide/mcp.md#data) enabled, click a linked number in the text or a table to inspect its source and see the recalculated value. Claims can also reference sections, tables, figures, or paragraphs across documents via [`kind="xref"`](docs/guide/mcp.md#xref) with click-to-jump cards, and `marglot evidence xref-orphans` finds labeled items not yet referenced.

With ⋯ in focus, press Enter or Space to open the menu. Use ↑ and ↓ to move between items. Press Esc to close the menu and return focus to ⋯.

The [`block-edit` plugin](docs/guide/block-edit.md) lets you edit and preview one LaTeX block at a time. The reader keeps your place when you save, and the PDF keeps its page and scroll position after recompilation.

<details>
<summary>Local setup and remote access</summary>

The server listens on loopback by default. KaTeX and the PDF reader come with the package. No frontend build is required. Use SSH port forwarding for remote access.

[Security and access](docs/guide/security.md)

</details>

<details>
<summary>Extensions and development</summary>

Plugins can add UI, commands, and review event handlers. MCP supports manuscript commands and read-only access to plugin settings. The `default` preset groups actions into ten tools. Use `action="help"` to check parameters and follow `nextSteps` to explore review rounds, evidence, and the argument outline.

- [Plugin overview](docs/plugins/index.md) · [Development guide](PLUGINS.md) · [Minimal plugin](examples/marglot-hello/) · [Window design guidelines](skills/marglot-ui-design/SKILL.md)
- [CLI and MCP](docs/guide/mcp.md) · [Briefs](docs/guide/briefs.md) · [LaTeX rendering rules](docs/guide/render-rules.md)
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

## Shared review and local search

Document, PDF, video and optional image review share note cards, history and actions. Registered objects use reusable links. Local search is enabled by default; explicitly build its derived index in the search window. Existing indexes may require one update after upgrading. Formal tasks are available in Briefs; the SDK and task APIs remain available without separate developer or task windows. See [search](docs/search.md), [tasks](docs/tasks.md), and [plugin SDK](docs/plugins/sdk.md).

## Development

Use `main` for stable releases and target `dev` for contributions. See the [branch and release workflow](CONTRIBUTING.md).
