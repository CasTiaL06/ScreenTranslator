"""Minimal fake of the parts of PySide6 that this project touches.

THIS IS NOT A QT TEST. It only lets the Python logic of the Qt-facing modules (settings pages,
controller, hotkey service...) run headless in an environment without PySide6, so typos, wrong
variable names and broken load/apply round trips are caught. Real Qt behaviour (painting, focus,
window flags, enum details) is NOT verified by it.
"""
from __future__ import annotations

import sys
import types


class _Meta(type):
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Any()


class _Any(metaclass=_Meta):
    def __init__(self, *a, **k): pass
    def __getattr__(self, n):
        if n.startswith("__") or n == "_sigs":
            raise AttributeError(n)
        return _Any()
    def __call__(self, *a, **k): return _Any()
    def __or__(self, o): return self
    __ror__ = __and__ = __rand__ = __or__
    def __int__(self): return 0
    def __float__(self): return 0.0
    def __bool__(self): return False
    def __lt__(self, o): return False
    __le__ = __gt__ = __ge__ = __lt__
    def __iter__(self): return iter(())
    def __truediv__(self, o): return 1.0
    __rtruediv__ = __mul__ = __rmul__ = __add__ = __radd__ = __sub__ = __rsub__ = __truediv__


class _Bound:
    def __init__(self): self.slots = []
    def connect(self, f, *a): self.slots.append(f)
    def disconnect(self, *a): self.slots.clear()
    def emit(self, *a):
        for f in list(self.slots): f(*a)


class Signal:
    def __init__(self, *types): self.name = None
    def __set_name__(self, owner, name): self.name = name
    def __get__(self, inst, owner):
        if inst is None: return self
        return inst.__dict__.setdefault("_sigs", {}).setdefault(self.name, _Bound())


def Slot(*a, **k): return lambda f: f


class QObject(_Any):
    pass


class QWidget(QObject):
    def __init__(self, *a, **k): self._visible = False
    def show(self): self._visible = True
    def hide(self): self._visible = False
    def isVisible(self): return self._visible
    def setLayout(self, l): pass


class QAbstractButton(QWidget):
    def __init__(self, *a, **k): super().__init__(); self._checked = False; self._text = a[0] if a and isinstance(a[0], str) else ""
    def setCheckable(self, v): pass
    def setChecked(self, v): self._checked = bool(v)
    def isChecked(self): return self._checked
    def setText(self, t): self._text = t
    def text(self): return self._text


class QPushButton(QAbstractButton): pass
class QCheckBox(QAbstractButton): pass


class QLineEdit(QWidget):
    def __init__(self, text="", *a): super().__init__(); self._t = text if isinstance(text, str) else ""
    def text(self): return self._t
    def setText(self, t): self._t = t


class QLabel(QLineEdit): pass


class QSpinBox(QWidget):
    def __init__(self, *a): super().__init__(); self._v = 0; self._lo, self._hi = 0, 99
    def setRange(self, lo, hi): self._lo, self._hi = lo, hi
    def setValue(self, v): self._v = max(self._lo, min(self._hi, int(v)))
    def value(self): return self._v


class QSlider(QSpinBox):
    def __init__(self, *a): super().__init__()


class QComboBox(QWidget):
    def __init__(self, *a): super().__init__(); self._items = []; self._i = -1
    def addItem(self, text, data=None):
        self._items.append((text, data))
        if self._i < 0: self._i = 0
    def clear(self): self._items, self._i = [], -1
    def findData(self, d):
        for i, (_, data) in enumerate(self._items):
            if data == d: return i
        return -1
    def setCurrentIndex(self, i): self._i = i if self._items else -1
    def currentIndex(self): return self._i
    def currentData(self): return self._items[self._i][1] if self._i >= 0 else None
    def currentText(self): return self._items[self._i][0] if self._i >= 0 else ""
    def count(self): return len(self._items)


class QKeySequence(_Any):
    def __init__(self, text=""): self._t = text if isinstance(text, str) else ""
    def toString(self, fmt=None): return self._t


class QKeySequenceEdit(QWidget):
    def __init__(self, seq=None): super().__init__(); self._s = seq or QKeySequence("")
    def keySequence(self): return self._s
    def setKeySequence(self, s): self._s = s
    def clear(self): self._s = QKeySequence("")


class QVBoxLayout(_Any): pass
class QHBoxLayout(_Any): pass
class QGridLayout(_Any): pass


def install() -> bool:
    """Install the fake only when the real PySide6 is missing. Returns True if the fake is active."""
    try:
        import PySide6  # noqa: F401
        return False
    except ImportError:
        pass
    explicit = {k: v for k, v in globals().items() if isinstance(v, type) or k in ("Signal", "Slot")}
    cache: dict[str, object] = {}

    def make_module(name: str) -> types.ModuleType:
        mod = types.ModuleType(name)
        def getattr_(attr):
            if attr.startswith("__"):
                raise AttributeError(attr)
            if attr in explicit:
                return explicit[attr]
            if attr in ("Qt", "QUrl_"):
                return _Any()
            if attr not in cache:
                cache[attr] = type(attr, (QWidget,), {})
            return cache[attr]
        mod.__getattr__ = getattr_            # PEP 562 module-level __getattr__
        return mod

    pkg = types.ModuleType("PySide6")
    pkg.__path__ = []                         # mark as package
    sys.modules["PySide6"] = pkg
    for sub in ("QtCore", "QtGui", "QtWidgets"):
        m = make_module(f"PySide6.{sub}")
        sys.modules[f"PySide6.{sub}"] = m
        setattr(pkg, sub, m)
    return True
