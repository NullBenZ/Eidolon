"""Optional pygls stdio frontend. Never commit editor buffers."""

import asyncio
import logging
import os
import re
import shutil
import tempfile
import threading
from bisect import bisect_right
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit

from lsprotocol import types as t
from pygls.lsp.server import LanguageServer
from pygls.workspace import TextDocument

from . import fixes, language
from .adapters.hyprland import machine, schema
from .adapters.hyprland.parser import VARIABLE
from .settings import Preview


def local(uri):
    if not uri:
        return None
    try:
        parts = urlsplit(uri)
        path = Path(unquote(parts.path, errors="strict"))
        if (
            parts.scheme == "file"
            and not parts.netloc
            and path.is_absolute()
            and not parts.query
            and not parts.fragment
        ):
            return path.resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def span(doc, start, end):
    # Immutable editor snapshots own their byte index. EOF on the last
    # unterminated line must stay on that line, even for empty buffers.
    if not hasattr(doc, "byte_lines"):
        raw = doc.source.encode()
        doc.byte_lines = (raw, [0, *(m.end() for m in re.finditer(b"\n", raw))])
    raw, offsets = doc.byte_lines

    def point(n):
        line = bisect_right(offsets, n) - 1
        text = raw[offsets[line] : n].decode().rstrip("\r")
        return t.Position(line, doc.position_codec.client_num_units(text))

    return t.Range(point(start), point(end))


def area(doc, item):
    if item.start_byte is not None:
        return span(doc, item.start_byte, item.end_byte)
    line = max(0, item.line_number - 1)
    return t.Range(t.Position(line, 0), t.Position(line, 0))


def edit(uri, version, changes):
    return t.TextDocumentEdit(
        t.OptionalVersionedTextDocumentIdentifier(uri, version), changes
    )


def serve():
    # pygls debug logs can contain whole messages.
    logging.disable(logging.CRITICAL)
    from . import __version__

    server = LanguageServer("subaru", __version__)
    docs = {}
    cache = {}
    jobs = {}
    settings = {}
    hardware = None if os.getenv("HYPRLAND_INSTANCE_SIGNATURE") else ("", None, None)
    workers = ThreadPoolExecutor(max_workers=2)
    capture = ThreadPoolExecutor(max_workers=1)
    previews = tempfile.TemporaryDirectory(prefix="subaru-lsp-")
    recent = deque()
    cancels = set()
    generation = 0

    def boundary(path):
        roots = [local(uri) for uri in server.workspace.folders]
        roots.append(local(server.workspace.root_uri))
        return max(
            (r for r in roots if r and path.is_relative_to(r)),
            key=lambda p: len(p.parts),
            default=path.parent,
        )

    def doc_for(cfg, name):
        uri = Path(name).as_uri()
        return docs.get(uri) or TextDocument(
            uri, cfg.source_text[name], position_codec=server.workspace.position_codec
        )

    def publish(uri, version, diagnostics):
        server.text_document_publish_diagnostics(
            t.PublishDiagnosticsParams(uri, diagnostics, version)
        )

    def diagnostics(doc, a):
        path = str(local(doc.uri))
        limit = {"error": 1, "warning": 2, "info": 3}.get(settings.get("severity"), 2)
        seen = set()
        for f in a.raw:
            if f.source != path or f.rule_id in {"HYP-REG", "HYP-OK", "HYP-PART"}:
                continue
            category = a.cfg.settings[f.ordinal].category
            if category in settings.get("disabledCategories", []):
                continue
            level = t.DiagnosticSeverity[
                f.severity.value.title().replace("Info", "Information")
            ]
            if level.value > limit or (f.rule_id, f.line_number, f.evidence) in seen:
                continue
            seen.add((f.rule_id, f.line_number, f.evidence))
            item = a.cfg.settings[f.ordinal]
            related = []
            for other in a.index.related(f)[:10]:
                if other is not item:
                    peer = doc_for(a.cfg, other.file)
                    related.append(
                        t.DiagnosticRelatedInformation(
                            t.Location(peer.uri, area(peer, other)), "Shared shortcut"
                        )
                    )
            yield t.Diagnostic(
                area(doc, item),
                f.evidence + (" · " + f.recommendation if f.recommendation else ""),
                level,
                code=f.rule_id,
                source="subaru",
                data={"confidence": f.label.value, "category": category},
                related_information=related or None,
            )
            if len(seen) >= 200:
                break

    def inspect(path, root, buffers):
        nonlocal hardware
        if hardware is None:
            hardware = (*schema.current(), machine.monitors())
        return language.analyze(path, root, buffers, hardware)

    async def validate(uri):
        await asyncio.sleep(0.075)
        doc = docs[uri]
        path = local(uri)
        root = boundary(path)
        try:
            buffers = {
                p: d.source.encode()
                for u, d in docs.items()
                if (p := local(u)) and boundary(p) == root
            }
            result = await asyncio.get_running_loop().run_in_executor(
                workers, inspect, path, root, buffers
            )
            if jobs.get(uri) is asyncio.current_task():
                cache[uri] = result
                publish(uri, doc.version, list(diagnostics(doc, result)))
        except (OSError, ValueError, RuntimeError, RecursionError):
            if jobs.get(uri) is asyncio.current_task():
                publish(
                    uri,
                    doc.version,
                    [
                        t.Diagnostic(
                            span(doc, 0, 0),
                            "Cannot analyze document or dependency within workspace limits",
                            t.DiagnosticSeverity.Error,
                            code="HYP-LOAD",
                            source="subaru",
                        )
                    ],
                )

    def invalidate(path=None):
        nonlocal generation
        generation += 1
        for flag in cancels:
            flag.set()
        for uri in docs:
            a = cache.get(uri)
            here = local(uri)
            if (
                path
                and path != here
                and (
                    not path.is_relative_to(boundary(here))
                    or a
                    and str(path) not in a.cfg.files
                    and not a.cfg.sources
                    and path.name != "hyprland" + path.suffix
                )
            ):
                continue
            cache.pop(uri, None)
            if previous := jobs.get(uri):
                previous.cancel()
            jobs[uri] = asyncio.create_task(validate(uri))

    @server.feature(t.TEXT_DOCUMENT_DID_OPEN)
    @server.feature(t.TEXT_DOCUMENT_DID_CHANGE)
    @server.feature(t.TEXT_DOCUMENT_DID_SAVE)
    def update(params):
        uri = params.text_document.uri
        path = local(uri)
        if (
            not path
            or path.suffix not in {".conf", ".lua"}
            or unquote(uri) not in server.workspace.text_documents
        ):
            return
        old = docs.get(uri)
        doc = server.workspace.get_text_document(uri)
        if (
            old
            and isinstance(params, t.DidChangeTextDocumentParams)
            and doc.version <= old.version
        ):
            server.workspace.put_text_document(
                t.TextDocumentItem(uri, old.language_id or "", old.version, old.source)
            )
            return
        docs[uri] = TextDocument(
            uri,
            doc.source,
            doc.version,
            doc.language_id,
            position_codec=doc.position_codec,
        )
        invalidate(path)

    @server.feature(t.TEXT_DOCUMENT_DID_CLOSE)
    def close(params):
        uri = params.text_document.uri
        if docs.pop(uri, None):
            jobs.pop(uri).cancel()
            cache.pop(uri, None)
            publish(uri, None, [])
            invalidate(local(uri))

    @server.feature(t.WORKSPACE_DID_CHANGE_CONFIGURATION)
    def configure(params):
        if isinstance(params.settings, dict):
            options = params.settings.get("subaru", params.settings.get("eidolon", params.settings))
            if isinstance(options, dict):
                if options.get("severity") in ("warning", "info", "error"):
                    settings["severity"] = options["severity"]
                if isinstance(options.get("disabledCategories"), list):
                    settings["disabledCategories"] = options["disabledCategories"]
        invalidate()

    @server.feature(t.WORKSPACE_DID_CHANGE_WATCHED_FILES)
    def watched(params):
        for event in params.changes:
            if path := local(event.uri):
                invalidate(path)

    async def current(uri):
        if uri not in cache and uri in jobs:
            await asyncio.shield(jobs[uri])
        return cache.get(uri)

    def at(params):
        uri = params.text_document.uri
        doc = docs[uri]
        a = cache[uri]
        pos = doc.offset_at_position(params.position)
        offset = len(doc.source[:pos].encode())
        path = str(local(uri))
        item = next(
            (
                s
                for s in a.cfg.settings
                if s.file == path
                and s.start_byte is not None
                and s.start_byte <= offset <= s.end_byte
                and not s.derived
            ),
            None,
        )
        variable = None
        if item and doc.uri.endswith(".conf"):
            for m in VARIABLE.finditer(doc.source, max(0, pos - 256), pos + 256):
                if m.start() <= pos <= m.end():
                    variable = m[1] or m[2]
                    break
        return doc, a, item, variable

    @server.feature(
        t.TEXT_DOCUMENT_COMPLETION,
        t.CompletionOptions(trigger_characters=[".", "$", "=", ":", ","]),
    )
    async def complete(params):
        uri = params.text_document.uri
        if not (a := await current(uri)):
            return []
        doc = docs[uri]
        prefix = doc.source[: doc.offset_at_position(params.position)]
        values = language.complete(a, local(uri), prefix)
        token = re.split(r"[^\w-]", prefix[-128:])[-1].lower()
        caps = server.client_capabilities.text_document
        completion = caps.completion if caps else None
        snippets = (
            completion
            and completion.completion_item
            and completion.completion_item.snippet_support
        )
        return [
            t.CompletionItem(
                k,
                detail=str(v),
                insert_text=(k + "($0)")
                if snippets and str(v).startswith("fun(")
                else None,
                insert_text_format=t.InsertTextFormat.Snippet
                if snippets and str(v).startswith("fun(")
                else None,
                sort_text=("0" if k.lower().startswith(token) else "1") + k,
            )
            for k, v in values.items()
        ]

    @server.feature(t.TEXT_DOCUMENT_HOVER)
    async def hover(params):
        if not await current(params.text_document.uri):
            return
        doc, a, item, var = at(params)
        if var:
            item = next(
                (
                    s
                    for s in reversed(a.cfg.settings[: item.ordinal + 1])
                    if s.setting == "$" + var
                ),
                item,
            )
        if item:
            return t.Hover(
                t.MarkupContent(t.MarkupKind.PlainText, language.explain(a, item))
            )
        word = doc.word_at_position(params.position)
        if word in language.API:
            return t.Hover("hl." + word + " " + language.API[word])

    @server.feature(t.TEXT_DOCUMENT_CODE_ACTION)
    async def actions(params):
        uri = params.text_document.uri
        if not (a := await current(uri)):
            return []
        doc = docs[uri]
        result = []
        path = local(uri)
        for fix in fixes.alternatives(
            a.cfg, a.cfg, path, doc.source.encode(), a.raw, a.monitors
        ):
            r = span(doc, fix.start, fix.end)
            if params.range.start.line <= r.start.line <= params.range.end.line:
                change = t.TextEdit(r, fix.replacement.decode())
                result.append(
                    t.CodeAction(
                        fix.label,
                        kind=t.CodeActionKind.QuickFix,
                        edit=t.WorkspaceEdit(
                            document_changes=[edit(uri, doc.version, [change])]
                        ),
                    )
                )
        for finding in a.raw:
            if (
                finding.source == str(path)
                and finding.line_number == params.range.start.line + 1
                and finding.rule_id not in {"HYP-OK", "HYP-PART"}
            ):
                args = [uri, doc.version, finding.ordinal]
                result.append(
                    t.Command(
                        "Explain " + finding.rule_id, "subaru.explain", arguments=args
                    )
                )
                if a.index.related(finding):
                    result.append(
                        t.Command(
                            "Inspect shared shortcut", "subaru.related", arguments=args
                        )
                    )
                break
        if (
            any(
                s.setting in a.cfg.options and a.cfg.options[s.setting]["preview"]
                for s in a.cfg.settings
            )
            or a.cfg.monitors
        ):
            result.append(
                t.Command("Subaru: Preview draft", "subaru.inspect", arguments=[uri])
            )
        return result

    async def reveal(uri, selection=None):
        window = server.client_capabilities.window
        if window and window.show_document and window.show_document.support:
            reply = await server.window_show_document_async(
                t.ShowDocumentParams(uri, take_focus=True, selection=selection)
            )
            if reply.success:
                return
        message = uri + (f" · line {selection.start.line + 1}" if selection else "")
        server.window_show_message(t.ShowMessageParams(t.MessageType.Info, message))

    @server.command("eidolon.inspect")
    @server.command("subaru.inspect")
    async def inspect_preview(uri: str):
        output = await render(uri, False)
        if output:
            await reveal(output)

    @server.command("eidolon.explain")
    @server.command("subaru.explain")
    async def explain(uri: str, version: int, ordinal: int):
        a = await current(uri)
        if a and docs[uri].version == version and 0 <= ordinal < len(a.cfg.settings):
            message = language.explain(a, a.cfg.settings[ordinal])
            server.window_show_message(t.ShowMessageParams(t.MessageType.Info, message))
            return message

    @server.command("eidolon.related")
    @server.command("subaru.related")
    async def related(uri: str, version: int, ordinal: int):
        a = await current(uri)
        if not a or docs[uri].version != version:
            return
        for f in a.raw:
            if f.ordinal == ordinal:
                for peer in a.index.related(f):
                    if peer.ordinal != ordinal:
                        other = doc_for(a.cfg, peer.file)
                        return await reveal(other.uri, area(other, peer))

    @server.feature(t.TEXT_DOCUMENT_REFERENCES)
    @server.feature(t.TEXT_DOCUMENT_DEFINITION)
    @server.feature(t.TEXT_DOCUMENT_DOCUMENT_HIGHLIGHT)
    async def navigate(params):
        if not await current(params.text_document.uri):
            return []
        doc, a, item, var = at(params)
        definitions = isinstance(params, t.DefinitionParams)
        if definitions and item and item.dependencies and item.ordinal in a.cfg.origins:
            file, start, end = a.cfg.origins[item.ordinal]
            source = doc_for(a.cfg, file)
            return [t.Location(source.uri, span(source, start, end))]
        if definitions and item and item.category == "Source":
            return [
                t.Location(Path(p).as_uri(), span(doc, 0, 0))
                for p in item.targets
                if p in a.cfg.files
            ]
        found = []
        for s, start, end, decl in language.occurrences(a.cfg, item, var):
            if definitions and (not decl or var and s.ordinal > item.ordinal):
                continue
            if (
                isinstance(params, t.ReferenceParams)
                and decl
                and not params.context.include_declaration
            ):
                continue
            peer = doc_for(a.cfg, s.file)
            if isinstance(params, t.DocumentHighlightParams):
                if peer.uri == doc.uri:
                    found.append(t.DocumentHighlight(span(peer, start, end)))
            else:
                found.append(t.Location(peer.uri, span(peer, start, end)))
        return found[-1:] if definitions and var else found

    @server.feature(t.TEXT_DOCUMENT_RENAME)
    async def rename(params):
        if not await current(params.text_document.uri):
            return
        _doc, a, item, var = at(params)
        name = params.new_name
        cfg = a.cfg
        if (
            not var
            or not re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", name)
            or name in cfg.variables
            or cfg.inactive
            or any(
                s.setting == "pragma"
                or s.category == "Unknown"
                or s.end_line != s.line_number
                for s in cfg.settings
            )
        ):
            return
        from .adapters.hyprland.hyprlang import environment

        if (
            name in environment()
            or var in environment()
            or any("{{" in text or "##" in text for text in cfg.source_text.values())
        ):
            return
        refs = list(language.occurrences(cfg, item, var))
        if sum(decl for *_, decl in refs) != 1 or any(
            s.unresolved or s.reason or s.problem for s in cfg.settings
        ):
            return
        changes = defaultdict(list)
        for s, start, end, declaration in refs:
            if not declaration and var not in s.dependencies:
                return
            peer = doc_for(cfg, s.file)
            if peer.uri not in docs:
                return
            change = t.TextEdit(span(peer, start, end), name)
            if change not in changes[peer.uri]:
                changes[peer.uri].append(change)
        return t.WorkspaceEdit(
            document_changes=[
                edit(u, docs[u].version, edits) for u, edits in changes.items()
            ]
        )

    @server.feature(t.TEXT_DOCUMENT_DOCUMENT_SYMBOL)
    @server.feature(t.WORKSPACE_SYMBOL)
    async def symbols(params):
        workspace = isinstance(params, t.WorkspaceSymbolParams)
        result = []
        seen = set()
        for uri in list(docs) if workspace else [params.text_document.uri]:
            if not (a := await current(uri)):
                continue
            path = str(local(uri))
            for s in a.cfg.settings:
                name = s.setting
                if not name or (s.file, s.start_byte, name) in seen:
                    continue
                if (
                    workspace
                    and params.query.lower() not in name.lower()
                    or not workspace
                    and s.file != path
                ):
                    continue
                peer = doc_for(a.cfg, s.file)
                seen.add((s.file, s.start_byte, name))
                result.append(
                    t.SymbolInformation(
                        t.Location(peer.uri, area(peer, s)),
                        name,
                        t.SymbolKind.Variable
                        if name.startswith("$")
                        else t.SymbolKind.Property,
                    )
                )
                if len(result) >= 500:
                    return result
        return result

    @server.feature(t.TEXT_DOCUMENT_FOLDING_RANGE)
    def fold(params):
        doc = docs.get(params.text_document.uri)
        stack = []
        result = []
        for i, line in enumerate(doc.lines if doc else []):
            if line.strip().endswith("{"):
                stack.append(i)
            elif line.lstrip().startswith("}") and stack:
                result.append(t.FoldingRange(stack.pop(), i))
        return result

    @server.feature(t.TEXT_DOCUMENT_SELECTION_RANGE)
    def selection(params):
        doc = docs.get(params.text_document.uri)
        if not doc:
            return []
        result = []
        for pos in params.positions:
            offset = doc.offset_at_position(pos)
            start = doc.source.rfind("\n", 0, offset) + 1
            end = doc.source.find("\n", offset)
            line = doc.source[start : end if end != -1 else None].rstrip("\r")
            result.append(
                t.SelectionRange(
                    t.Range(
                        t.Position(pos.line, 0),
                        t.Position(pos.line, doc.position_codec.client_num_units(line)),
                    )
                )
            )
        return result

    @server.feature(
        t.TEXT_DOCUMENT_SIGNATURE_HELP,
        t.SignatureHelpOptions(trigger_characters=["(", ","]),
    )
    def signature(params):
        doc = docs.get(params.text_document.uri)
        if doc:
            line = doc.source[: doc.offset_at_position(params.position)].rpartition(
                "\n"
            )[2]
            match = re.search(r"hl\.(\w+)\([^)]*$", line)
            if match and match[1] in language.API:
                return t.SignatureHelp(
                    [
                        t.SignatureInformation(
                            "hl." + match[1] + " " + language.API[match[1]]
                        )
                    ]
                )
            if line.strip().startswith("bind"):
                return t.SignatureHelp(
                    [
                        t.SignatureInformation(
                            "bind = modifiers, key, dispatcher, arguments"
                        )
                    ]
                )

    @server.command("eidolon.coverage")
    @server.command("subaru.coverage")
    async def coverage(uri: str):
        if a := await current(uri):
            return a.coverage["totals"]

    async def render(uri, compare):
        if not (a := await current(uri)):
            return
        flag = threading.Event()
        cancels.add(flag)
        revision = generation
        root = boundary(local(uri))

        def generate():
            from . import preview

            prior = None
            if compare:
                prior = language.Loader(Path(a.cfg.root), {}, boundary=root).load()
            if flag.is_set():
                return None
            while len(recent) >= 6:
                shutil.rmtree(recent.popleft(), ignore_errors=True)
            output = Path(tempfile.mkdtemp(dir=previews.name)) / "draft.png"
            recent.append(output.parent)
            preview.display(
                a.cfg,
                prior,
                output,
                None,
                Preview(display="text"),
                a.monitors,
                notify=lambda *_: None,
                cancel=flag,
            )
            return output.as_uri()

        try:
            result = await asyncio.get_running_loop().run_in_executor(capture, generate)
            if revision == generation:
                return result
        finally:
            cancels.discard(flag)
            flag.set()

    @server.command("eidolon.preview")
    @server.command("subaru.preview")
    async def show(uri: str):
        return await render(uri, False)

    @server.command("eidolon.compare")
    @server.command("subaru.compare")
    async def compare(uri: str):
        return await render(uri, True)

    @server.feature(t.SHUTDOWN)
    def stop(*_):
        for job in jobs.values():
            job.cancel()
        for flag in cancels:
            flag.set()

    try:
        server.start_io()
    finally:
        stop()
        workers.shutdown(cancel_futures=True)
        capture.shutdown(cancel_futures=True)
        previews.cleanup()
