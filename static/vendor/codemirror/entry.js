// Marglot 按块编辑用的 CodeMirror 6 打包入口（esbuild → IIFE，全局名 CodeMirror6）。
import { EditorState } from '@codemirror/state';
import { EditorView, keymap, lineNumbers, highlightActiveLine, drawSelection } from '@codemirror/view';
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands';
import { StreamLanguage, bracketMatching, syntaxHighlighting, defaultHighlightStyle } from '@codemirror/language';
import { stex } from '@codemirror/legacy-modes/mode/stex';

export { EditorState, EditorView, keymap };
// firstLine：行号从源文件里的这一行起（块在文件中的位置）。
export const extensions = ({ firstLine = 1 } = {}) => [
  lineNumbers({ formatNumber: (n) => String(n + firstLine - 1) }), highlightActiveLine(), drawSelection(), history(), bracketMatching(),
  StreamLanguage.define(stex), syntaxHighlighting(defaultHighlightStyle, { fallback: true }),
  EditorView.lineWrapping, keymap.of([...defaultKeymap, ...historyKeymap, indentWithTab]),
];
