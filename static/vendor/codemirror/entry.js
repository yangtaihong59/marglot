// Marglot 按块编辑用的 CodeMirror 6 打包入口（esbuild → IIFE，全局名 CodeMirror6）。
import { EditorState } from '@codemirror/state';
import { EditorView, keymap, lineNumbers, drawSelection } from '@codemirror/view';
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands';
import { StreamLanguage, bracketMatching, syntaxHighlighting } from '@codemirror/language';
import { classHighlighter } from '@lezer/highlight';
import { stex } from '@codemirror/legacy-modes/mode/stex';

export { EditorState, EditorView, keymap };
// 语法颜色只给类名（tok-*），配色、底色、光标与选区都在 static/block-edit.css，跟随浅色与深色 token。
// firstLine：行号从源文件里的这一行起（块在文件中的位置）。
export const extensions = ({ firstLine = 1 } = {}) => [
  lineNumbers({ formatNumber: (n) => String(n + firstLine - 1) }), drawSelection(), history(), bracketMatching(),
  StreamLanguage.define(stex), syntaxHighlighting(classHighlighter),
  EditorView.lineWrapping, keymap.of([...defaultKeymap, ...historyKeymap, indentWithTab]),
];
