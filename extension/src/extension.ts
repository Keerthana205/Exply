import * as vscode from "vscode";
import { ExplyViewProvider } from "./panel/ExplyViewProvider";

export function activate(context: vscode.ExtensionContext): void {
  const provider = new ExplyViewProvider(context);

  context.subscriptions.push(
    vscode.window.registerUriHandler({
      handleUri: (uri: vscode.Uri) => provider.handleAuthCallback(uri),
    }),
    vscode.window.registerWebviewViewProvider(
      ExplyViewProvider.viewType,
      provider
    ),
    vscode.commands.registerCommand("exply.newChat", () =>
      provider.startNewChat()
    ),
    vscode.commands.registerCommand("exply.chatHistory", () =>
      provider.showRecentChats()
    ),
    vscode.commands.registerCommand("exply.explainSelection", () =>
      provider.explainActiveSelection()
    ),
    vscode.commands.registerCommand("exply.askSelection", () =>
      provider.askActiveSelection()
    ),
    vscode.commands.registerCommand("exply.debugError", () =>
      provider.debugActiveError()
    ),
    vscode.commands.registerCommand("exply.openPractice", () =>
      provider.openTab("practice")
    ),
    vscode.commands.registerCommand("exply.showProfile", () =>
      provider.showProfileAndUsage()
    ),
    vscode.commands.registerCommand("exply.openLegal", () =>
      provider.showLegalPicker()
    ),
    vscode.commands.registerCommand("exply.signOut", () =>
      provider.signOut()
    )
  );
}

export function deactivate(): void {
  // No background processes to dispose.
}
