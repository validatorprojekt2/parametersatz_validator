from __future__ import annotations

import re
import tkinter as tk
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import TYPE_CHECKING, Literal, Protocol

from .konfigurator_config import COLORS
from .fnn_validator import FnnSchemaError, ValidationResult, validate_xml_file

if TYPE_CHECKING:
    from konfigurator import ProcessResult


class ProcessFileHandler(Protocol):
    def __call__(
        self, source_path: Path, stb_id: str, *, overwrite: bool = False
    ) -> ProcessResult: ...


_XML_DIFF_TOKEN_PATTERN = re.compile(
    r"""(["'])(.*?)\1|([<>=/])|(\s+)|([^<>=/"'\s]+)""",
    re.DOTALL,
)


def _tokenize_diff_text(value: str) -> list[str]:
    tokens: list[str] = []
    for match in _XML_DIFF_TOKEN_PATTERN.finditer(value):
        quoted_value = match.group(0)
        if quoted_value.startswith(("'", '"')):
            quote = quoted_value[0]
            tokens.extend((quote, quoted_value[1:-1], quote))
        else:
            tokens.append(quoted_value)
    return tokens


def _diff_segments(
    before: str, after: str, *, side: Literal["before", "after"]
) -> list[tuple[str, str]]:
    segments: list[tuple[str, str]] = []
    before_tokens = _tokenize_diff_text(before)
    after_tokens = _tokenize_diff_text(after)
    matcher = SequenceMatcher(None, before_tokens, after_tokens, autojunk=False)
    for operation, before_start, before_end, after_start, after_end in matcher.get_opcodes():
        if side == "before":
            content = "".join(before_tokens[before_start:before_end])
            tag = "before" if operation in {"delete", "replace"} else "code"
        else:
            content = "".join(after_tokens[after_start:after_end])
            tag = "after" if operation in {"insert", "replace"} else "code"
        if not content:
            continue
        if segments and segments[-1][1] == tag:
            previous_content, _ = segments[-1]
            segments[-1] = (previous_content + content, tag)
        else:
            segments.append((content, tag))
    return segments


def _close_report(window: tk.Toplevel, parent: tk.Misc) -> None:
    window.destroy()
    parent.destroy()


def show_process_report(result: ProcessResult, parent: tk.Misc) -> None:
    window = tk.Toplevel(parent)
    window.title("Verarbeitungsbericht")
    window.geometry("900x700")
    window.minsize(680, 500)
    window.configure(background=COLORS["background"])
    window.transient(parent)

    header = tk.Frame(window, background=COLORS["navy"], padx=24, pady=18)
    header.pack(fill=tk.X)
    tk.Label(
        header,
        text="Verarbeitung abgeschlossen",
        background=COLORS["navy"],
        foreground=COLORS["surface"],
        font=("Helvetica", 17, "bold"),
        anchor=tk.W,
    ).pack(fill=tk.X)
    tk.Frame(window, height=4, background=COLORS["orange"]).pack(fill=tk.X)

    text = scrolledtext.ScrolledText(
        window,
        wrap=tk.WORD,
        state=tk.NORMAL,
        background=COLORS["surface"],
        foreground=COLORS["text"],
        insertbackground=COLORS["navy"],
        selectbackground=COLORS["navy_light"],
        relief=tk.FLAT,
        borderwidth=0,
        padx=18,
        pady=16,
        font=("Menlo", 10),
    )
    text.pack(fill=tk.BOTH, expand=True, padx=20, pady=18)
    text.tag_configure(
        "section",
        foreground=COLORS["navy"],
        font=("Helvetica", 12, "bold"),
        spacing1=8,
        spacing3=5,
    )
    text.tag_configure("path", foreground=COLORS["muted"], font=("Menlo", 9))
    text.tag_configure(
        "change_title", foreground=COLORS["navy"], font=("Helvetica", 10, "bold")
    )
    text.tag_configure(
        "before_label",
        foreground=COLORS["change_before"],
        font=("Helvetica", 9, "bold"),
    )
    text.tag_configure(
        "after_label",
        foreground=COLORS["success"],
        font=("Helvetica", 9, "bold"),
    )
    text.tag_configure("warning", foreground=COLORS["warning"])
    text.tag_configure("before", foreground=COLORS["change_before"], font=("Menlo", 9))
    text.tag_configure("after", foreground=COLORS["success"], font=("Menlo", 9))
    text.tag_configure("code", foreground=COLORS["text"], font=("Menlo", 9))

    text.insert(tk.END, "Gespeicherte Datei\n", "section")
    text.insert(tk.END, f"{result.output_path}\n", "path")
    text.insert(tk.END, "\n")

    if result.warnings:
        text.insert(tk.END, "Prüfhinweise\n", "section")
        for warning in result.warnings:
            text.insert(tk.END, f"• {warning}\n", "warning")
        text.insert(tk.END, "\n")
    else:
        text.insert(tk.END, "Load-Balancer-Adressen geprüft – keine Abweichung gefunden.\n\n")

    xsd_groups = (
        ("Eingabedatei", result.source_xsd_issues),
        ("Erzeugte Datei", result.output_xsd_issues),
    )
    if any(issues for _, issues in xsd_groups):
        text.insert(tk.END, "Hinweise zur FNN-XSD\n", "section")
        for label, issues in xsd_groups:
            if not issues:
                continue
            text.insert(tk.END, f"{label}:\n", "before")
            for issue in issues:
                text.insert(tk.END, f"• {issue}\n", "warning")
        text.insert(tk.END, "\n")
    else:
        text.insert(tk.END, "Eingabe und Ergebnis entsprechen der FNN-XSD.\n\n")

    if result.changes:
        text.insert(tk.END, f"Änderungen ({len(result.changes)})\n", "section")
        for index, change in enumerate(result.changes, start=1):
            text.insert(tk.END, f"{index}. {change.title}\n", "change_title")
            text.insert(tk.END, "Vorher\n", "before_label")
            for content, tag in _diff_segments(
                change.before, change.after, side="before"
            ):
                text.insert(tk.END, content, tag)
            text.insert(tk.END, "\n")
            text.insert(tk.END, "Nachher\n", "after_label")
            for content, tag in _diff_segments(
                change.before, change.after, side="after"
            ):
                text.insert(tk.END, content, tag)
            text.insert(tk.END, "\n\n")
    else:
        text.insert(tk.END, "Es waren keine Parameteränderungen erforderlich.\n\n")

    if result.has_signature:
        text.insert(tk.END, "Hinweis zur digitalen Signatur\n", "section")
        text.insert(
            tk.END,
            "Die Signatur wird nicht neu berechnet und kann durch die Verarbeitung "
            "ungültig sein. Vor produktiver Verwendung muss die Datei gegebenenfalls "
            "neu signiert werden.\n",
            "warning",
        )

    text.configure(state=tk.DISABLED)
    footer = tk.Frame(window, background=COLORS["background"], padx=20)
    footer.pack(fill=tk.X, pady=(0, 16))
    window.protocol("WM_DELETE_WINDOW", lambda: _close_report(window, parent))
    ttk.Button(
        footer,
        text="Schließen",
        style="Accent.TButton",
        command=lambda: _close_report(window, parent),
    ).pack(side=tk.RIGHT)


def show_validation_report(
    result: ValidationResult, path: Path, parent: tk.Misc
) -> None:
    window = tk.Toplevel(parent)
    window.title("FNN-Prüfbericht")
    window.geometry("820x600")
    window.minsize(620, 450)
    window.configure(background=COLORS["background"])
    window.transient(parent)

    header = tk.Frame(window, background=COLORS["navy"], padx=24, pady=18)
    header.pack(fill=tk.X)
    tk.Label(
        header,
        text="FNN-Prüfung",
        background=COLORS["navy"],
        foreground=COLORS["surface"],
        font=("Helvetica", 17, "bold"),
        anchor=tk.W,
    ).pack(fill=tk.X)
    tk.Frame(window, height=4, background=COLORS["orange"]).pack(fill=tk.X)

    text = scrolledtext.ScrolledText(
        window,
        wrap=tk.WORD,
        state=tk.NORMAL,
        background=COLORS["surface"],
        foreground=COLORS["text"],
        relief=tk.FLAT,
        borderwidth=0,
        padx=18,
        pady=16,
        font=("Helvetica", 10),
    )
    text.pack(fill=tk.BOTH, expand=True, padx=20, pady=18)
    text.tag_configure(
        "section",
        foreground=COLORS["navy"],
        font=("Helvetica", 12, "bold"),
        spacing1=8,
        spacing3=5,
    )
    text.tag_configure("path", foreground=COLORS["muted"], font=("Menlo", 9))
    text.tag_configure(
        "success",
        foreground=COLORS["success"],
        font=("Helvetica", 10, "bold"),
    )
    text.tag_configure("issue", foreground=COLORS["warning"])

    text.insert(tk.END, "Geprüfte Datei\n", "section")
    text.insert(tk.END, f"{path}\n\n", "path")
    text.insert(tk.END, "XML-Syntax\n", "section")
    if result.syntax_issues:
        for issue in result.syntax_issues:
            text.insert(tk.END, f"• {issue}\n", "issue")
    else:
        text.insert(tk.END, "XML ist wohlgeformt.\n", "success")

    text.insert(tk.END, "\nErforderliche Elemente\n", "section")
    if result.required_element_issues:
        for issue in result.required_element_issues:
            text.insert(tk.END, f"• {issue}\n", "issue")
    else:
        text.insert(
            tk.END,
            "Alle für die Verarbeitung erforderlichen Elemente sind vorhanden.\n",
            "success",
        )

    text.insert(tk.END, "\nFNN-XSD\n", "section")
    if result.xsd_issues:
        for issue in result.xsd_issues:
            text.insert(tk.END, f"• {issue}\n", "issue")
    else:
        text.insert(tk.END, "Die XML entspricht der FNN-XSD.\n", "success")

    text.configure(state=tk.DISABLED)
    footer = tk.Frame(window, background=COLORS["background"], padx=20)
    footer.pack(fill=tk.X, pady=(0, 16))
    window.protocol("WM_DELETE_WINDOW", lambda: _close_report(window, parent))
    ttk.Button(
        footer,
        text="Schließen",
        style="Accent.TButton",
        command=lambda: _close_report(window, parent),
    ).pack(side=tk.RIGHT)


def _configure_styles(root: tk.Misc) -> None:
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")

    style.configure("App.TFrame", background=COLORS["background"])
    style.configure("Card.TFrame", background=COLORS["surface"])
    style.configure(
        "App.TLabel",
        background=COLORS["background"],
        foreground=COLORS["text"],
        font=("Helvetica", 10),
    )
    style.configure(
        "Section.TLabel",
        background=COLORS["background"],
        foreground=COLORS["navy"],
        font=("Helvetica", 12, "bold"),
    )
    style.configure(
        "Hint.TLabel",
        background=COLORS["background"],
        foreground=COLORS["muted"],
        font=("Helvetica", 9),
    )
    style.configure(
        "App.TEntry",
        fieldbackground=COLORS["surface"],
        foreground=COLORS["text"],
        padding=(10, 8),
        bordercolor=COLORS["border"],
        lightcolor=COLORS["border"],
        darkcolor=COLORS["border"],
    )
    style.configure(
        "Accent.TButton",
        background=COLORS["orange_button"],
        foreground=COLORS["surface"],
        padding=(18, 10),
        borderwidth=0,
        font=("Helvetica", 10, "bold"),
    )
    style.map(
        "Accent.TButton",
        background=[
            ("pressed", COLORS["orange_hover"]),
            ("active", COLORS["orange_hover"]),
        ],
        foreground=[("disabled", COLORS["muted"])],
    )
    style.configure(
        "Secondary.TButton",
        background=COLORS["surface"],
        foreground=COLORS["navy"],
        padding=(12, 7),
        bordercolor=COLORS["border"],
        font=("Helvetica", 9, "bold"),
    )
    style.map(
        "Secondary.TButton",
        background=[("active", "#EAF0F5"), ("pressed", "#E1E9F0")],
    )


def launch_gui(process_file_handler: ProcessFileHandler) -> None:
    try:
        from tkinterdnd2 import DND_FILES, TkinterDnD
    except ImportError as error:
        messagebox.showerror(
            "Drag-and-Drop nicht verfügbar",
            "Für Drag-and-Drop fehlt tkinterdnd2.\n"
            "Installieren Sie die Abhängigkeit mit:\n"
            "python3 -m pip install -r requirements.txt",
        )
        raise SystemExit(1) from error

    root = TkinterDnD.Tk()
    _configure_styles(root)
    root.title("STB-Parametersatz konfigurieren")
    root.geometry("720x650")
    root.minsize(620, 590)
    root.configure(background=COLORS["background"])

    selected_file = tk.StringVar()
    selected_filename = tk.StringVar(value="Noch keine XML-Datei ausgewählt")
    selected_path = tk.StringVar(value="XML hier ablegen oder eine Datei auswählen.")
    stb_id = tk.StringVar()

    header = tk.Frame(root, background=COLORS["navy"], padx=30, pady=24)
    header.pack(fill=tk.X)
    tk.Label(
        header,
        text="STB-Parametersatz",
        background=COLORS["navy"],
        foreground=COLORS["surface"],
        font=("Helvetica", 21, "bold"),
        anchor=tk.W,
    ).pack(fill=tk.X)
    tk.Label(
        header,
        text="XML prüfen und standardisierte Parameter anwenden",
        background=COLORS["navy"],
        foreground="#D9E5EF",
        font=("Helvetica", 11),
        anchor=tk.W,
        pady=5,
    ).pack(fill=tk.X)
    tk.Frame(root, height=5, background=COLORS["orange"]).pack(fill=tk.X)

    container = ttk.Frame(root, style="App.TFrame", padding=(30, 22, 30, 24))
    container.pack(fill=tk.BOTH, expand=True)
    ttk.Label(container, text="1. XML-Datei auswählen", style="Section.TLabel").pack(
        anchor=tk.W, pady=(0, 10)
    )

    drop_area = tk.Frame(
        container,
        background=COLORS["surface"],
        highlightbackground=COLORS["border"],
        highlightthickness=1,
        padx=18,
        pady=18,
    )
    drop_area.pack(fill=tk.X)
    drop_title = tk.Label(
        drop_area,
        text="XML-Datei hier ablegen",
        background=COLORS["surface"],
        foreground=COLORS["navy"],
        font=("Helvetica", 13, "bold"),
    )
    drop_title.pack()
    drop_hint = tk.Label(
        drop_area,
        text="oder eine Datei über die Schaltfläche auswählen",
        background=COLORS["surface"],
        foreground=COLORS["muted"],
        font=("Helvetica", 9),
        pady=4,
    )
    drop_hint.pack()
    selected_file_label = tk.Label(
        drop_area,
        textvariable=selected_filename,
        background=COLORS["surface"],
        foreground=COLORS["success"],
        font=("Helvetica", 10, "bold"),
        wraplength=600,
    )
    selected_file_label.pack(pady=(7, 0))
    selected_path_label = tk.Label(
        drop_area,
        textvariable=selected_path,
        background=COLORS["surface"],
        foreground=COLORS["muted"],
        font=("Helvetica", 8),
        wraplength=600,
    )
    selected_path_label.pack(pady=(2, 0))

    def set_selected_file(path: str) -> None:
        candidate = Path(path).expanduser()
        if candidate.suffix.lower() != ".xml":
            messagebox.showerror("Ungültige Datei", "Bitte eine XML-Datei auswählen.", parent=root)
            return
        if not candidate.is_file():
            messagebox.showerror("Datei nicht gefunden", str(candidate), parent=root)
            return
        resolved_path = candidate.resolve()
        selected_file.set(str(resolved_path))
        selected_filename.set(f"Ausgewählt: {resolved_path.name}")
        selected_path.set(str(resolved_path))

    def on_drop(event) -> None:
        paths = root.tk.splitlist(event.data)
        if len(paths) != 1:
            messagebox.showerror(
                "Ungültige Auswahl",
                "Bitte genau eine XML-Datei auf das Fenster ziehen.",
                parent=root,
            )
            return
        set_selected_file(paths[0])

    for widget in (
        drop_area,
        drop_title,
        drop_hint,
        selected_file_label,
        selected_path_label,
    ):
        widget.drop_target_register(DND_FILES)
        widget.dnd_bind("<<Drop>>", on_drop)

    file_actions = ttk.Frame(container, style="App.TFrame")
    file_actions.pack(fill=tk.X, pady=(12, 24))

    def choose_file() -> None:
        path = filedialog.askopenfilename(
            parent=root,
            title="XML-Parametersatz auswählen",
            filetypes=[("XML-Dateien", "*.xml"), ("Alle Dateien", "*.*")],
        )
        if path:
            set_selected_file(path)

    ttk.Button(
        file_actions,
        text="Datei auswählen …",
        style="Secondary.TButton",
        command=choose_file,
    ).pack(anchor=tk.W)

    ttk.Label(
        container,
        text="2. STB-ID eingeben",
        style="Section.TLabel",
    ).pack(anchor=tk.W, pady=(0, 8))
    ttk.Label(
        container,
        text="Die ID muss mit GPLN, GSWIC oder GTHE beginnen.",
        style="Hint.TLabel",
    ).pack(anchor=tk.W, pady=(0, 8))
    ttk.Entry(
        container,
        textvariable=stb_id,
        style="App.TEntry",
    ).pack(fill=tk.X)

    ttk.Label(
        container,
        text="Beispiel: GPLN12345, GSWIC12345 oder GTHE12345",
        style="Hint.TLabel",
    ).pack(anchor=tk.W, pady=(6, 18))

    def run_fnn_check() -> None:
        path_text = selected_file.get()
        if not path_text:
            messagebox.showerror("Datei fehlt", "Bitte zuerst eine XML-Datei auswählen.", parent=root)
            return
        path = Path(path_text)
        try:
            result = validate_xml_file(path)
        except (OSError, ValueError, FnnSchemaError) as error:
            messagebox.showerror("FNN-Prüfung fehlgeschlagen", str(error), parent=root)
            return
        show_validation_report(result, path, root)

    def run_processing() -> None:
        path_text = selected_file.get()
        if not path_text:
            messagebox.showerror("Datei fehlt", "Bitte zuerst eine XML-Datei auswählen.", parent=root)
            return
        try:
            result = process_file_handler(Path(path_text), stb_id.get())
        except FileExistsError as error:
            if not messagebox.askyesno(
                "Datei vorhanden",
                f"{error}\n\nÜberschreiben?",
                parent=root,
            ):
                return
            try:
                result = process_file_handler(Path(path_text), stb_id.get(), overwrite=True)
            except (OSError, ValueError, ET.ParseError, FnnSchemaError) as retry_error:
                messagebox.showerror("Verarbeitung fehlgeschlagen", str(retry_error), parent=root)
                return
        except (OSError, ValueError, ET.ParseError, FnnSchemaError) as error:
            messagebox.showerror("Verarbeitung fehlgeschlagen", str(error), parent=root)
            return
        show_process_report(result, root)

    actions = ttk.Frame(container, style="App.TFrame")
    actions.pack(fill=tk.X, pady=(2, 0))
    ttk.Button(
        actions,
        text="Nur FNN/XSD prüfen",
        style="Secondary.TButton",
        command=run_fnn_check,
    ).pack(side=tk.LEFT)
    ttk.Button(
        actions,
        text="Parametersatz anpassen",
        style="Accent.TButton",
        command=run_processing,
    ).pack(side=tk.RIGHT)

    root.mainloop()
