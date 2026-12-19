"""5.18 attachment handoff; same project format, native readers and byte authorities as 5.17."""
from threading import local
from types import MappingProxyType

from . import attachment_archive517 as a
from . import handoff518
from .service5_17 import Workstation517


class Workstation518(Workstation517):
    def __init__(self, state_dir=None):
        if state_dir is None:
            from .profile5_18 import settings_dir
            state_dir = settings_dir()
        self._handoff_transaction = local()
        super().__init__(state_dir=state_dir)

    def _attachment_archive_durability(self, data=None):
        # Called under the original edit lock only after opening a validated
        # formal file, or publishing one. Never called by a draft write.
        super()._attachment_archive_durability(data)
        self._handoff_formal = None if data is None else handoff518.freeze_active(data)
        if data is not None:
            self._handoff_origin = "known"
            self._handoff_work = self._handoff_formal
            self._handoff_previous = None

    def _switch(self, data, path, dirty):
        restored = bool(getattr(data, "_draft", None))
        super()._switch(data, path, dirty)
        if path is None or dirty:
            self._handoff_origin = "recovered" if restored else "new"
            self._handoff_work = handoff518.freeze_active(data)
        self._handoff_previous = None

    def _change(self, event=None, **fields):
        epoch = self.generation
        super()._change(event, **fields)
        if event in (a.ADDED_EVENT, a.REMOVED_EVENT):
            # Keep only the tiny identity seals (never bytes), using exactly
            # the verified event that a 5.17 controlled mutation is committing.
            seal = handoff518.proof_from_seal({k: fields[v] for k,v in a._MARKER.items()})
            # The 5.17 mutator may release the lock to validate frozen bytes.
            # Its token then rechecks the exact epoch before publication.
            # Use this call's original index, not a stale failed worker's index.
            prior = getattr(self._handoff_transaction, "prior", None)
            if not prior or prior[:2] != (id(self.project), epoch):
                raise ValueError("附件事务上下文已变化，请重新核对。")
            previous = prior[3]
            updated = dict(previous)
            if event == a.ADDED_EVENT:
                updated[seal.aid] = seal
            else:
                if updated.get(seal.aid) != seal:
                    raise ValueError("移除前的工程内副本身份不一致。")
                del updated[seal.aid]
            self._handoff_previous = prior
            self._handoff_work = MappingProxyType(updated)

    def _repair_projection_rollback(self):
        # a._change reverts project/history/generation if its final validation
        # failed. Roll back the bounded auxiliary index then, not on ordinary
        # stale-token/IO failures, and never roll back another committed edit.
        with self._lock:
            prior = self._handoff_previous
            if prior and (prior[0], prior[2]) == (id(self.project), id(self.project["extra517"])):
                self._handoff_work = prior[3]
                self._handoff_previous = None

    def _effective_handoff_work(self):
        # While a late failure unwinds, the original 5.17 extension object
        # has already been reinstalled under the edit lock. A concurrent
        # reader must see its old ledger even before the exception handler.
        prior = self._handoff_previous
        if prior and (prior[0], prior[2]) == (id(self.project), id(self.project.get("extra517"))):
            return prior[3]
        return self._handoff_work

    def attachment_handoff_token(self):
        with self._lock:
            return (id(self.project), self.project["id"], self.generation)

    def attachment_handoff(self, kind="project", target_id=None):
        with self._lock:
            return handoff518.project(self, kind, target_id)

    def _handoff_row(self, aid):
        if not a._valid(aid):
            raise ValueError("请选择确切、已登记的附件。")
        with self._lock:
            source = a._attachment(self, aid)
            summary = self.attachment_handoff(source["kind"], source["target_id"])
            row = next((row for row in summary.rows if row.id == aid), None)
            if row is None:
                raise ValueError("选中的附件或归属已变化。")
            return row

    def _check_handoff_action(self, aid):
        row = self._handoff_row(aid)
        if row.status == "verify":
            raise ValueError(row.reason)
        return row

    def attachment_archive_state(self, aid):
        # Single-row legacy contract for existing confirmation controls. Derive
        # status from exactly the same projection instead of rescanning history.
        with self._lock:
            row = self._handoff_row(aid)
            item = a._attachment(self, aid)
            if row.status == "verify":
                archived = None
            else:
                archived = self.project["extra517"]["attachment_archives"].get(aid)
            return dict(**a._fields(item), state={"saved":"saved", "add":"pending",
                        "save_as":"pending", "draft":"pending", "verify":"verify"}.get(
                            row.status, "external_only"), eligible=row.eligible, reason=row.reason,
                        archive=a._compact(archived), project_saved=row.status == "saved",
                        removal_pending=row.status == "remove")

    def prepare_attachment_archive(self, aid, source_path):
        self._check_handoff_action(aid)
        return super().prepare_attachment_archive(aid, source_path)

    def prepare_attachment_recovery(self, aid):
        self._check_handoff_action(aid)
        return super().prepare_attachment_recovery(aid)

    def preview_attachment_archive_removal(self, aid):
        self._check_handoff_action(aid)
        return super().preview_attachment_archive_removal(aid)

    def _commit_with_index(self, action, token):
        with self._lock:
            self._check_handoff_action(token.get("attachment_id") if isinstance(token, dict) else None)
            self._handoff_transaction.prior = (id(self.project), self.generation,
                                                id(self.project["extra517"]), self._effective_handoff_work())
        try:
            return action(token)
        except Exception:
            self._repair_projection_rollback()
            raise
        finally:
            self._handoff_transaction.prior = None

    def confirm_attachment_archive(self, token):
        return self._commit_with_index(super().confirm_attachment_archive, token)

    def confirm_attachment_archive_removal(self, token):
        return self._commit_with_index(super().confirm_attachment_archive_removal, token)

    def write_attachment_copy(self, token, path):
        self._check_handoff_action(token.get("attachment_id") if isinstance(token, dict) else None)
        return super().write_attachment_copy(token, path)
