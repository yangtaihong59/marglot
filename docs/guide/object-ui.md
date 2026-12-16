# 对象定位与前端入口

插件沿用 `Tiling.registerLink(kind, async ({env, link, from}) => ...)`，注册时检查自身是否启用。后端提供类型及版本解析，前端仅负责在原工作区复用或打开窗口。处理器可返回窗口编号；返回 false 会阻止更新浏览器历史。不要让链接执行命令。

```js
const { objects } = Tiling.env;
const directory = await objects.describe();
const result = await objects.resolve('marglot:pdf/demo/main?lang=en&page=2');
if (result.ok) {
  await objects.open(result.ref);
  await objects.copy(result.ref, 'markdown', result.title);
}
```

`describe()` 列出当前可用的对象。`resolve(短链、同源网页地址或 ref)` 返回结构化预览与关联对象，不打开窗口。`open` 和 `copy` 接受原有链接字段、地址或 ref。`copyMenu(button, ref, title)` 在触发按钮旁提供网页、短链接及 Markdown 三种复制方式。

- 在正文子追问点击「复制回复链接」可定位到该回复。旧的整串链接仍定位根批注。
- 稿件和文献 PDF 从窗口菜单复制当前页，从卡片复制摘录或批注。复制的地址含文件指纹，版本变化时提示失效。省略指纹的页链接指向最新版。待定位的摘录需要先标定。
- 视频「复制视频链接」可填写起止秒数，到达结束点自动暂停。拖动进度条退出区间。指定批注时优先定位批注。
- 骨架和证据窗口保留自己的展示方式。简报内链接可悬停预览，点击走统一导航。外站链接继续使用浏览器默认行为。
