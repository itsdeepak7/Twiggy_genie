"""Decides in code whether the user said yes. The model has no vote."""
import re

YES = {"yes", "yeah", "yep", "yup", "ya", "sure", "ok", "okay", "confirm", "confirmed", "proceed", "haan", "han",
       "haanji", "ji", "bilkul", "theek", "thik", "done", "हाँ", "हां", "जी", "ठीक"}
YES_PHRASES = ("go ahead", "place it", "place the order", "place order", "order it", "order kar do", "kar do",
               "do it", "कर दो")
# Any of these means "not exactly this order", so the answer is not a plain yes.
CHANGES = {"no", "not", "dont", "don", "nope", "nah", "nahi", "nahin", "mat", "but", "wait", "stop", "cancel",
           "change", "instead", "swap", "replace", "remove", "add", "make", "without", "only", "if", "lekin", "ruko",
           "never", "later", "नहीं", "मत", "लेकिन"}


def is_yes(message: str) -> bool:
    text = message.lower().replace("'", "").replace("’", "")
    words = re.findall(r"[^\W\d_]+[\u0900-\u097F]*|[\u0900-\u097F]+|\d+", text)
    if not words or len(words) > 12 or "?" in text or set(words) & CHANGES:
        return False
    return bool(set(words) & YES) or any(p in text for p in YES_PHRASES)


class Gate:
    """Holds the one confirmation the user may approve in this turn.

    `pending` is what the user was shown before they typed this message. An id created
    during this turn goes into `next_pending`, so it can only be approved by a later message.
    """

    def __init__(self, pending: str | None, message: str):
        self.approved = pending if is_yes(message) else None
        self.next_pending: str | None = None

    def take_approval(self) -> str | None:
        approved, self.approved = self.approved, None
        return approved
