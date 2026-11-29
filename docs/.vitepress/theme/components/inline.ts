// 把数据里的 `代码` 片段转成 <code>，其余文字先转义。
export function inlineCode(s: string): string {
  const esc = s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  return esc.replace(/`([^`]+)`/g, '<code>$1</code>')
}
