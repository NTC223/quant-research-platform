import type { Monaco } from '@monaco-editor/react';
import { FASTEXPR_OPERATOR_SPECS, FASTEXPR_FIELD_SPECS } from './fastexpr-completions';

export const FASTEXPR_LANGUAGE_ID = 'fastexpr';
export const FASTEXPR_DARK_THEME = 'fastexpr-dark';
export const FASTEXPR_LIGHT_THEME = 'fastexpr-light';

const FASTEXPR_OPERATOR_NAMES = FASTEXPR_OPERATOR_SPECS.map((op) => op.name);

const FASTEXPR_KEYWORD_NAMES = ['and', 'or', 'not'];

let registered = false;

export function registerFastExprLanguage(monaco: Monaco) {
  if (registered) return;
  registered = true;

  monaco.languages.register({ id: FASTEXPR_LANGUAGE_ID });

  monaco.languages.setLanguageConfiguration(FASTEXPR_LANGUAGE_ID, {
    comments: { lineComment: '#', blockComment: ['/*', '*/'] },
    brackets: [
      ['(', ')'],
      ['[', ']'],
      ['{', '}'],
    ],
  });

  const digitPattern = /\d+(_+\d+)*/;
  const stringBodyPattern = '[0-9a-zA-Z_:./|,; \\[\\]]*';

  monaco.languages.setMonarchTokensProvider(FASTEXPR_LANGUAGE_ID, {
    ignoreCase: true,
    defaultToken: 'invalid',
    tokenPostfix: '.fastexpr',
    brackets: [
      { open: '{', close: '}', token: 'delimiter.curly' },
      { open: '[', close: ']', token: 'delimiter.square' },
      { open: '(', close: ')', token: 'delimiter.parenthesis' },
    ],
    arithmeticoperators: [
      '+', '-', '*', '/', '^', '<', '<=', '>', '>=', '==', '!=', '||', '&&', '!', '?', ':', '=', '**',
    ],
    operators: FASTEXPR_OPERATOR_NAMES,
    keywords: FASTEXPR_KEYWORD_NAMES,
    digits: digitPattern,
    tokenizer: {
      root: [
        [/^(".*?"|'.*?'|[^#'"]*?)([ \t]*)(:)( |$)/, ['annotation', 'white', 'operators', 'white']],
        [/\/\*/, 'comment', '@comment'],
        [/#[^\n]*|\/\/[^\n]*/, 'comment'],
        [/\s+/, 'white'],
        [new RegExp(`'${stringBodyPattern}'?|"${stringBodyPattern}"?`), 'string'],
        [/[A-Za-z_][\w]*/, { cases: { '@operators': 'type', '@keywords': 'keyword', '@default': 'identifier' } }],
        [/[(){}[\]]/, '@brackets'],
        [/(\+|-|\*|\/|\^|\|\||&&|!|<=|>=|<|>|==|!=|=|\?|:)/, { cases: { '@arithmeticoperators': 'operator', '@default': 'invalid' } }],
        [/(@digits)\.(@digits)?/, 'number.float'],
        [/(@digits)/, 'number'],
        [/[;,.]/, 'delimiter'],
        [/.*\..*\..*/, 'nesteddots'],
        [/"([^"\\]|\\.)*$/, 'string.invalid'],
        [/'([^'\\]|\\.)*$/, 'string.invalid'],
        [/"/, 'string', '@string_double'],
        [/'/, 'string', '@string_single'],
      ],
      comment: [
        [/[^/*]+/, 'comment'],
        [/\*\//, 'comment', '@pop'],
        [/[/*]/, 'comment'],
      ],
      string_double: [
        [/[^\\"]+/, 'string'],
        [/"/, 'string', '@pop'],
      ],
      string_single: [
        [/[^\\']+/, 'string'],
        [/'/, 'string', '@pop'],
      ],
    },
  });

  monaco.editor.defineTheme(FASTEXPR_DARK_THEME, {
    base: 'vs-dark',
    inherit: true,
    rules: [
      { token: 'invalid', foreground: 'ffb1af' },
      { token: 'string.invalid', foreground: 'ffb1af' },
      { token: 'comment', foreground: 'bdc4cc' },
      { token: 'number', foreground: 'a6e3b3' },
      { token: 'keyword', foreground: '91cbff' },
      { token: 'type', foreground: 'ffb757' },
      { token: 'operator', foreground: 'ff9492' },
      { token: 'string', foreground: 'addcff' },
      { token: 'annotation', foreground: 'dbb7ff' },
    ],
    colors: {
      'editor.background': '#000000',
      'editor.foreground': '#ffffff',
      'editorCursor.foreground': '#71b7ff',
      'editorLineNumber.foreground': '#9ea7b3',
      'symbolIcon.fieldForeground': '#91cbff',
      'symbolIcon.methodForeground': '#ffb757',
      'editorLineNumber.activeForeground': '#ffffff',
      'editorBracketHighlight.foreground1': '#91cbff',
      'editorBracketHighlight.foreground2': '#4ae168',
      'editorBracketHighlight.foreground3': '#f7c843',
      'editorBracketHighlight.foreground4': '#ffb1af',
      'editorBracketHighlight.foreground5': '#ffadd4',
      'editorBracketHighlight.foreground6': '#dbb7ff',
    },
  });

  monaco.editor.defineTheme(FASTEXPR_LIGHT_THEME, {
    base: 'vs',
    inherit: true,
    rules: [
      { token: 'invalid', foreground: 'b31d28' },
      { token: 'string.invalid', foreground: 'b31d28' },
      { token: 'comment', foreground: '6a737d' },
      { token: 'number', foreground: '098658' },
      { token: 'keyword', foreground: '005cc5' },
      { token: 'type', foreground: 'c45308' },
      { token: 'operator', foreground: 'd73a49' },
      { token: 'string', foreground: '032f62' },
      { token: 'annotation', foreground: '8250df' },
    ],
    colors: {
      'editor.background': '#ffffff',
      'editor.foreground': '#24292e',
      'editorCursor.foreground': '#044289',
      'editorLineNumber.foreground': '#1b1f234d',
      'editorLineNumber.activeForeground': '#24292e',
      'symbolIcon.fieldForeground': '#005cc5',
      'symbolIcon.methodForeground': '#c45308',
      'editorBracketHighlight.foreground1': '#0969da',
      'editorBracketHighlight.foreground2': '#1a7f37',
      'editorBracketHighlight.foreground3': '#9a6700',
      'editorBracketHighlight.foreground4': '#cf222e',
      'editorBracketHighlight.foreground5': '#bf3989',
      'editorBracketHighlight.foreground6': '#8250df',
    },
  });

  monaco.languages.registerCompletionItemProvider(FASTEXPR_LANGUAGE_ID, {
    provideCompletionItems(model: any, position: any) {
      const word = model.getWordUntilPosition(position);
      const range = {
        startLineNumber: position.lineNumber,
        endLineNumber: position.lineNumber,
        startColumn: word.startColumn,
        endColumn: word.endColumn,
      };
      const functionItems = FASTEXPR_OPERATOR_SPECS.map((op) => ({
        label: op.name,
        kind: monaco.languages.CompletionItemKind.Function,
        detail: op.signature,
        documentation: op.description,
        insertText: op.snippet,
        insertTextRules: monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet,
        range,
      }));
      const fieldItems = FASTEXPR_FIELD_SPECS.map((f) => ({
        label: f.name,
        kind: monaco.languages.CompletionItemKind.Field,
        detail: [f.valueType, f.unit].filter(Boolean).join(' · '),
        documentation: f.description,
        insertText: f.name,
        range,
      }));
      return { suggestions: [...functionItems, ...fieldItems] };
    },
  });
}
