# 公共界面 v1

窗口的 `host.env.ui` 和插件的 `Tiling.env.ui` 指向同一份只读 API。样式随宿主加载，颜色和字体使用 `static/tokens.css`，间距、控件高度、边框和表面分别沿用 `--ui-gap`、`--ui-control`、`--ui-border`、`--ui-panel`。请传入文本或已构造好的节点，字符串按文字显示。

```js
const { ui } = host.env;
const title = ui.input({ label: '标题', placeholder: '输入标题' });
const save = ui.button({ label: '保存', kind: 'primary', async onClick() {
  if (!title.value.trim()) return title.focus();
  await saveTitle(title.value);
  ui.toast('已保存');
} });
host.body.replaceChildren(ui.panel({ title: '条目', children: [
  title, ui.actionBar({ children: [save] })
] }));
```

## 组件合同

- `button({label,kind,disabled,busy,onClick,data})`、`iconButton({label,icon,onClick})` 返回按钮。图标必须有名称，回调收到事件和按钮。返回 Promise 时自动禁用至完成，失败提示并恢复按钮。表单应在成功后再清空。按钮组 `buttonGroup({label,items})` 接受配置或已有按钮。
- `input`、`textarea`、`select` 接收 label、value、onInput、onChange。回调收到值和事件。下拉 options 为字符串或 {label,value,disabled}。短批注用 `composer(form,{label,placeholder,action,value,required,cancel})`，返回输入框，提交由表单处理。Enter 提交、Shift+Enter 换行、Esc 取消，中文组词不提交。长文及决策按各自命令提交。
- `badge`、`tag` 使用 label，`codeBlock` 使用 code，`tooltip(anchor,text)` 绑定焦点与悬停并返回解绑函数。已有引用预览继续走宿主富文本提示。
- `card`、`panel`、`section`、`row`、`stack`、`actionBar`、`filterBar` 接受 title、label 和 children 数组。`list` 和 `tree` 接受 items 与 render(item)，树项用 children 嵌套。`tabs({label,value,items,onChange})` 的项含 label、value、children，方向键切页。
- `dialog({title,children,onClose,initialFocus})` 直接打开，返回原生 dialog。`confirm({title,message,accept,danger})` 返回布尔值 Promise。`popover({anchor,children})`、`dropdown({anchor,items})`、`contextMenu({event,items})` 返回带 close() 的浮层，选项用按钮配置。Esc 关闭后返回触发控件。窗口销毁时关闭仍打开的浮层。
- `loading()`、`empty()`、`error({message,retry})` 返回提示节点，`progress({label,value,max})` 在 value 省略时为不定进度。`toast(message,error)` 使用宿主提示，`undo({message,run})` 仅供操作可真撤回时使用。
- `split({app,state,target,from,dir,keepFocus})` 复用已有窗口系统，同工作区优先复用，手机沿用底部面板。`marginLayout.arrange/path` 复用双向避让与连线。批注插件用 `ui.noteCards.register(source,{owner,actions})`，返回 frame、button、history、compose、bind、transition 和 unregister。frame 的 head/body/footer 为受信模板槽，外部数据须先用 env.esc 转义。button 的 data 为 dataset 键值表。定位规则和写入权限由插件维护。
