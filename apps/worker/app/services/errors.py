from __future__ import annotations


class PinnedBuildMissingError(ValueError):
    def __init__(self, build_id: str, original_message: str = ""):
        self.build_id = build_id
        self.original_message = original_message or f"Build '{build_id}' not found"
        super().__init__(self.original_message)

    def __str__(self) -> str:
        return self.original_message
