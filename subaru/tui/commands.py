"""Command names are also used by the home menu and keyboard help."""

COMMANDS = {
    "diagnostics": "Group findings by severity",
    "workspace": "Open workspace",
    "options": "Browse declarations and edit literals",
    "compare": "Compare preview images",
    "checkpoints": "Browse configuration history",
    "check": "Check configuration",
    "analyze": "Choose a configuration root",
    "edit": "Edit configuration",
    "watch": "Open workspace",
    "appearance": "Adjust visual settings",
    "files": "Live draft files",
    "changes": "Review all live changes",
    "refresh": "Recheck and render live draft",
    "stop": "Stop live workspace",
    "try": "Try a restricted visual draft",
    "confirm": "Keep this session's pending trial",
    "rollback": "Restore this session's pending trial",
    "recover": "Inspect interrupted application",
    "preview": "Preview appearance",
    "fix": "Explore deterministic fixes",
    "errors": "Inspect errors",
    "warnings": "Inspect warnings",
    "unknown": "Inspect unchecked settings",
    "acknowledged": "Review acknowledged findings",
    "explain": "Look up a setting or diagnostic",
    "suggest": "Request a visual proposal",
    "review": "Review draft",
    "diff": "Inspect raw diff",
    "apply": "Review before applying",
    "discard": "Discard draft",
    "undo": "Choose a backup to restore",
    "history": "Checkpoints",
    "coverage": "Configuration coverage",
    "doctor": "System diagnostics",
    "model": "AI provider and model",
    "settings": "Settings",
    "theme": "Terminal appearance",
    "help": "Commands and shortcuts",
    "home": "Return to main choices",
    "clear": "Clear transcript",
    "exit": "End session",
}
ALIASES = {
    "diagnostics": "check",
    "workspace": "watch",
    "compare": "preview",
    "checkpoints": "history",
}
HOME = ["check", "watch", "preview", "edit", "history", "settings"]
DRAFT = {"review", "diff", "apply", "discard"}
HELP = """↑ ↓   Navigate choices or recall commands when dismissed
Enter   Select / send       Tab   Complete command
Esc   Back or close         Ctrl+R   Recall last command
Ctrl+J   New line           Ctrl+← →   Word movement
PgUp / PgDn   Scroll transcript or current view
Ctrl+F   Search open report or diff   Enter   Next match
Ctrl+C   Cancel work or input    Ctrl+L   Clear transcript
Ctrl+D   Exit with empty input   F1   Help
/edit, /analyze and /preview accept a path after a space.
Live · Ctrl+Z/Y draft undo/redo · /undo restores a backup outside live mode
Appearance · ← → adjust, Shift coarse, Space toggle, R reset, P compare
Type to filter lists. Try “set rounding to 12”.
"""


def fuzzy(query, rows):
    if not query:
        return rows
    query = query.casefold()

    def score(label):
        text = label.casefold()
        start = 0
        for char in query:
            pos = text.find(char, start)
            if pos < 0:
                return
            start = pos + 1
        return (
            text.split(" ", 1)[0].lstrip("/") != query,
            not text.lstrip("/").startswith(query),
            start,
            len(text.split(" ", 1)[0]),
        )

    ranked = [(score(label), i) for i, (label, _) in enumerate(rows)]
    return [
        rows[i] for rank, i in sorted(pair for pair in ranked if pair[0] is not None)
    ]
