class TwiggyError(Exception):
    """A rule said no. `code` is for programs, `message` for people, `next_step` for agents."""

    def __init__(self, code: str, message: str, next_step: str = "", **data):
        super().__init__(message)
        self.code, self.message, self.next_step, self.data = code, message, next_step, data

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "next_step": self.next_step, **self.data}
