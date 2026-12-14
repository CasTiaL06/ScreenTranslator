"""Poor-man's pyflakes: report names that are read inside functions but defined nowhere.
Usage: python tools/check_names.py   (exit code 1 if anything is found)"""
import builtins
import pathlib
import symtable
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIP = {".venv", "build", "dist", "__pycache__"}


def walk(table, module_names, path, problems):
    for sym in table.get_symbols():
        if table.get_type() != "module" and sym.is_referenced() and sym.is_global() and not sym.is_assigned():
            n = sym.get_name()
            if n not in module_names and not hasattr(builtins, n):
                try:
                    shown = path.relative_to(ROOT)
                except ValueError:
                    shown = path
                problems.append(f"{shown}: undefined name '{n}' (in {table.get_name()})")
    for child in table.get_children():
        walk(child, module_names, path, problems)


def check(path: pathlib.Path) -> list[str]:
    src = path.read_text("utf-8")
    top = symtable.symtable(src, str(path), "exec")
    names = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    names |= {"__file__", "__name__", "__doc__"}
    problems: list[str] = []
    walk(top, names, path, problems)
    return problems


if __name__ == "__main__":
    bad = []
    for p in sorted(ROOT.rglob("*.py")):
        if any(part in SKIP for part in p.parts):
            continue
        bad += check(p)
    print("\n".join(bad) if bad else "no undefined names found")
    sys.exit(1 if bad else 0)
