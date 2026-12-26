const vscode = require("vscode");
const { LanguageClient } = require("vscode-languageclient/node");

let client;
exports.activate = async context => {
    if (!vscode.workspace.isTrusted) return;
    const command = vscode.workspace.getConfiguration("eidolon").get("executable");
    const documentSelector = [];
    for (const root of await vscode.workspace.findFiles("**/hyprland.{conf,lua}", "**/node_modules/**", 16)) {
        const dir = vscode.Uri.joinPath(root, "..");
        documentSelector.push({scheme: "file", pattern: new vscode.RelativePattern(dir, "**/*.{conf,lua}")});
    }
    if (!documentSelector.length) {
        vscode.window.showInformationMessage("Open a folder containing hyprland.conf or hyprland.lua.");
        return;
    }
    const watcher = vscode.workspace.createFileSystemWatcher("**/*.{conf,lua}");
    context.subscriptions.push(watcher);
    client = new LanguageClient("eidolon", "Eidolon", {command, args: ["lsp", "--stdio"]},
        {documentSelector, synchronize: {configurationSection: "eidolon", fileEvents: watcher}});
    await client.start();
    for (const action of ["preview", "compare", "coverage", "open"]) {
        context.subscriptions.push(vscode.commands.registerCommand("eidolonLocal." + action, async () => {
            const doc = vscode.window.activeTextEditor?.document;
            if (!doc || !vscode.languages.match(documentSelector, doc)) return;
            if (action === "open") {
                vscode.window.createTerminal({name:"Eidolon", shellPath:command, shellArgs:["watch",doc.uri.fsPath]}).show();
                return;
            }
            const result = await client.sendRequest("workspace/executeCommand",
                {command: "eidolon." + action, arguments: [doc.uri.toString()]});
            if (!result) return;
            if (action === "coverage") vscode.window.showInformationMessage(JSON.stringify(result));
            else await vscode.commands.executeCommand("vscode.open", vscode.Uri.parse(result));
        }));
    }
};
exports.deactivate = () => client?.stop();
