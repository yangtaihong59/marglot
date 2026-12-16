# PDF 批注与 Agent 回填

论文构建 PDF 和文献原件共享选字划线、批注、翻译、解释、判断与追问。批注和回复保存在论文自己的 `<state>/pdf-evidence/reader.sqlite`，不会嵌入下载的 PDF。关闭窗口后可继续处理任务。重新打开相同文档即可查看回复。

## 论文 PDF

在 PDF 窗口选择文档和语言。主文、补充材料、其他已登记文档及各语言分别保存，内容相同也不会互相显示。普通 PDF 不读取文献证据，不生成文献摘要。命令沿用 `pdf-evidence`，用 `--lang en` 或 `--lang zh` 选择论文 PDF，`--doc` 默认 `main`。按清单选取实际文档编号，不能传入任意路径。

```sh
marglot pdf-evidence tasks --paper demo
marglot pdf-evidence show --paper demo --lang en --doc main --page 1
marglot pdf-evidence annotate --paper demo --lang en --doc main --fingerprint SHA --data '{"original":"Our method compares multiple samples.","page":1,"text":"这里需要说明样本数量。"}'
marglot pdf-evidence reply --paper demo --lang en --doc main --fingerprint SHA --data '{"id":"ITEM","task":"TASK","translation":"本方法比较多个样本。"}'
```

`tasks` 默认汇总本论文两类 PDF 的待办。含 `lang` 和 `doc` 的条目来自构建文件，含 `bib` 的来自文献。可按 `--lang en --doc main` 或 `--bib sample` 筛选。先用 `show` 核对当前版本和原句，SHA、ITEM、TASK 分别取当前 fingerprint、任务 item 和任务 id。每条请求分别回复。

`GET /api/papers/{pid}/pdf` 返回 `annotations: true` 和构建文件清单。对 `/api/papers/{pid}/pdf/{lang}/annotations?doc=main` 发 GET 或 POST，使用下方相同的动作、坐标和版本校验，普通批注类型限 note、translate、judge、explain。响应含 doc、lang、version、fingerprint、pages、items、tasks 和 warnings。version 对应清单中的版本，fingerprint 是 PDF 内容的 SHA-256。

同一构建路径重新编译后，原文、讨论串和任务继续保留。旧页码和坐标不直接套到新文件上。旧注带有 `from_previous_build`，可由全篇唯一原句或相邻文字重新定位。缺字、歧义和缺少上下文的极短词保留待定位，可重新选字定位。更改登记的文件路径视为另一份文件，恢复原路径后可重新读取原注。暂不可访问的文件不向 Agent 派发任务。

## 文献原件

打开本地文献阅读窗后，阅读器按论文、文献键和原件 SHA-256 建立独立记录。首次读取提取原文候选句，保留页码和原文，并自动登记一条摘要待办。空白项表示尚无依据。缺少 pdftotext、扫描件没有文字层或读取失败时，不猜测内容。Agent 需要主动领取任务，不会自动调用付费服务或发送论文。原件更换后旧任务不能写到新版本。

文献位置来自原有本地清单、论文的 `paper-session/evidence/pdfs/` 或已启用插件登记的论文内 PDF。状态保存在每篇论文 `<state>/pdf-evidence/reader.sqlite`，不修改原稿、主张文件、原证据签名或作者确认。选字添加证据建立旁注关联。框选和评价都属于当前原件。单条支持程度与整体核实分开。

## 查任务和原文

MCP 的 system.plugins 动作传 `id="pdf-view"` 可发现 CLI。以下命令在与网页相同的配置和状态目录下运行。使用服务指定的 `--config` 和 `--state-dir`。将 demo、sample、SHA、ITEM 换为实际编号，先查全篇待办，无需预先知道文献键。

```sh
marglot pdf-evidence tasks --paper demo
marglot pdf-evidence show --paper demo --bib sample --page 2
marglot pdf-evidence annotate --paper demo --bib sample --fingerprint SHA --data '{"original":"Our method compares multiple samples.","page":2,"translation":"本方法比较多个样本。"}'
marglot pdf-evidence reply --paper demo --bib sample --fingerprint SHA --data '{"id":"ITEM","text":"已核对。","verdict":"partial","reason":"只比较了部分样本。","suggestion":"补充范围。"}'
marglot pdf-evidence summary --paper demo --bib sample --fingerprint SHA --data '{"question":"研究问题","method":"比较样本","conclusion":"待核实","limitations":"样本数少","relation":"只涉及部分条件","sources":[{"field":"method","page":2,"quote":"Our method compares multiple samples."}]}'
```

文献的 `show` 给出 fingerprint、items、tasks、summary。摘录页码按原件物理页计算，重复句可用 prefix、suffix 消歧，找不到时保留待定位状态。回复用任务的 item 作为 id。如有多个匹配待办，另传 `task` 指明任务 ID。翻译传 translation，解释传 text，判断传 verdict 与 reason，可补 suggestion。评价可选 direct、partial、contradiction、background、pending。Agent 摘要请尽量附页码和原文，提交的引文会在对应页核对。操作后用 show 复查。超长结果请重定向到本机受控文件。

## 网页请求

实际打开后读取 `GET /api/papers/{pid}/pdf/reference/evidence?bib=sample&doc=main&para=intro-01&claim=c0001`。仅 bib 必填。当前引用由 claim 优先、其次为 doc 和 para 选中。POST 同路径须带原件 fingerprint 和站内写请求头。create 操作提供 original、page、kind（note、evidence、translate、judge、explain），可选 text、claim、prefix、suffix 和逐行 rects。每行含 page、x、y、w、h，左上为原点，按页宽高归一化。已有记录可按 id 发起 request、agree、question 或 locate。版本变化时返回 409，请重新加载原件。

## 完结和撤回

使用 `close` 或 `reopen`，请求带当前 fingerprint 和批注 id。每条记录返回 closed 与 actions。认可只记录意见。完结暂停派发该条未完成任务，撤回后恢复。详见 [共用批注接口](common-notes.md)。

## 搜索尚未批注的 PDF

显式重建本地索引时，pdf-view 按文档与语言读取已登记的稿件构建文件，同时查询 materials/references/manifest.json、约定的 paper-session/evidence/pdfs 目录，以及实现 doc.reference_keys 并通过 doc.reference_pdf 校验的来源。原件始终通过现有论文内安全查找。每个可提取文字的物理页登记为 pdf-page，附页码、文献键或稿件语言、内容 SHA-256。清单别名指向同一文件时只索引一次。

通过 pages 的 pdftotext 文字层服务离线提取，不运行 OCR，不联网，不创建 PDF 阅读记录、摘要或 Agent 待办。损坏、无文字层、越界或不可读文件会跳过。查询逐页结果只复核文件指纹和物理页数，使用 pdfinfo，不重新提取全文。旧指纹不会打开新版同页。换版后请重建索引以搜索新内容。已有批注、摘录或主张的精确解析仍可按需读取文字坐标。停用 pdf-view 后相关来源不可见。
