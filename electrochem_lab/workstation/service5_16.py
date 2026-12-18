"""Explicit one-method handoff; never transfer records or select an analysis."""
from .profile5_16 import settings_dir
from .service5_15 import Workstation515


class Workstation516(Workstation515):
    def __init__(self, state_dir=None):
        self._consumed_method_exports = set()
        super().__init__(state_dir=state_dir or settings_dir())

    def preview_method_export(self, name):
        from .method_transfer516 import preview_method_export
        return preview_method_export(self, name)

    def write_method_export(self, token, path):
        from .method_transfer516 import write_method_export
        return write_method_export(self, token, path)

    def preview_method_import(self, path):
        from .method_transfer516 import preview_method_import
        return preview_method_import(self, path)

    def commit_method_import(self, token, name):
        from .method_transfer516 import commit_method_import
        return commit_method_import(self, token, name)
