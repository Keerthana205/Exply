import * as vscode from "vscode";
import type { ExplainNote } from "../../shared/messages";

const MAX_INLINE_CHARS = 72;

function shorten(text: string): string {
  const oneLine = text.replace(/\s+/g, " ").trim();
  if (oneLine.length <= MAX_INLINE_CHARS) {
    return oneLine;
  }
  return `${oneLine.slice(0, MAX_INLINE_CHARS - 3).trimEnd()}...`;
}

export class InlineAnnotationManager implements vscode.Disposable {
  private readonly lineHighlightType: vscode.TextEditorDecorationType;
  private readonly inlineNoteType: vscode.TextEditorDecorationType;
  private activeEditorUri: string | null = null;

  constructor() {
    this.lineHighlightType = vscode.window.createTextEditorDecorationType({
      isWholeLine: true,
      backgroundColor: new vscode.ThemeColor("editor.lineHighlightBackground"),
    });
    this.inlineNoteType = vscode.window.createTextEditorDecorationType({
      after: {
        color: new vscode.ThemeColor("editorCodeLens.foreground"),
        fontStyle: "italic",
        margin: "0 0 0 2em",
      },
    });
  }

  public applyActiveStep(editor: vscode.TextEditor, note: ExplainNote): void {
    this.clear();
    const doc = editor.document;
    const startIdx = Math.max(0, Math.min(doc.lineCount - 1, note.start_line - 1));
    const endIdx = Math.max(startIdx, Math.min(doc.lineCount - 1, note.end_line - 1));

    const highlightRange = new vscode.Range(
      new vscode.Position(startIdx, 0),
      doc.lineAt(endIdx).range.end
    );

    const endPos = doc.lineAt(startIdx).range.end;
    const hover = new vscode.MarkdownString(undefined, false);
    hover.isTrusted = false;
    hover.supportHtml = false;
    const lineLabel =
      note.start_line === note.end_line
        ? `Line ${note.start_line}`
        : `Lines ${note.start_line}-${note.end_line}`;
    hover.appendText(`${lineLabel}\n\n${note.what}\n\nWhy: ${note.why}`);

    editor.setDecorations(this.lineHighlightType, [{ range: highlightRange }]);
    editor.setDecorations(this.inlineNoteType, [
      {
        range: new vscode.Range(endPos, endPos),
        hoverMessage: hover,
        renderOptions: {
          after: {
            contentText: `# ${shorten(note.what)}`,
          },
        },
      },
    ]);
    editor.revealRange(highlightRange, vscode.TextEditorRevealType.InCenterIfOutsideViewport);
    this.activeEditorUri = doc.uri.toString();
  }

  public clear(): void {
    if (!this.activeEditorUri) {
      return;
    }
    for (const editor of vscode.window.visibleTextEditors) {
      if (editor.document.uri.toString() === this.activeEditorUri) {
        editor.setDecorations(this.lineHighlightType, []);
        editor.setDecorations(this.inlineNoteType, []);
      }
    }
    this.activeEditorUri = null;
  }

  public dispose(): void {
    this.clear();
    this.lineHighlightType.dispose();
    this.inlineNoteType.dispose();
  }
}
