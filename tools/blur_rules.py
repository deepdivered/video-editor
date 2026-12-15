"""Pure rules shared by auto_blur.py (kept free of cv2/numpy so they can be tested on the host)."""


def skip_own_tracking(doc):
    """True when detector blurs come from the marks file, so auto_blur must not track its own.
    auto_loaded means the mark tool already loaded them once; any Ed deleted stay deleted."""
    marks = doc.get('marks') or []
    return bool(doc.get('auto_loaded')) or any(m.get('auto') for m in marks)
