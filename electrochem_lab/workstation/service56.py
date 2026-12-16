"""Deliberate reconnection from a project-local C plan to a new execution."""
from copy import deepcopy

from .profile56 import SUFFIX, settings_dir
from .service55 import DraftLabRecords55, Workstation55, _empty55
from .service54 import Workstation54, _empty54
from .service531 import Workstation531, _empty531
from .service53 import Workstation53, _empty
from .service52 import Workstation52


def _empty56():
    return {"continuations": []}


class ContinuationLab56(DraftLabRecords55):
    def _is_guided(self, plan_id):
        return bool(plan_id) and any(r["plan_id"] == plan_id
                                     for r in self.project["extra55"]["plan_drafts"])

    def start(self, plan_id, values=None):
        with self.service._lock:
            if self._is_guided(plan_id):
                raise ValueError("请在「续做前核对」确认登记事实；不会重复启动已有 C 记录。")
            return super().start(plan_id, values)

    def _save(self, kind, values, oid):
        if kind == "record" and isinstance(values, dict) and self._is_guided(values.get("plan_id")):
            previous = self.get("record",oid).get("plan_id") if oid else None
            if previous != values["plan_id"]:
                raise ValueError("不能在普通编辑中将执行关联到 C 计划，请用独立核对。")
        return super()._save(kind,values,oid)


class Workstation56(Workstation55):
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.6-preview/1"

    def __init__(self, state_dir=None):
        super().__init__(state_dir=state_dir or settings_dir())
        self.lab = ContinuationLab56(self)

    def _make_project(self,name,purpose,plan):
        p = super()._make_project(name,purpose,plan)
        p["extra56"] = _empty56()
        return p

    def _validate(self,data):
        super()._validate(data)
        from .continuation56 import validate_continuations
        extra = data.get("extra56")
        if (not isinstance(extra,dict) or extra.keys()!=_empty56().keys()
                or not isinstance(extra.get("continuations"),list)):
            raise ValueError("5.6 续做证据的结构不完整。")
        validate_continuations(data)
        return data

    def save(self,path=None):
        if path is None and self.path is None:
            raise ValueError("请先将工程或恢复副本另存为 .ecl56。")
        return super().save(path)

    def open_legacy_copy(self,path):
        from .lab_trace import _ordinary
        path = _ordinary(path)
        readers = {
            ".ecl55":(Workstation55, {"extra53","extra531","extra54","extra55"}),
            ".ecl54":(Workstation54, {"extra53","extra531","extra54"}),
            ".ecl531":(Workstation531, {"extra53","extra531"}),
            ".ecl53":(Workstation53, {"extra53"}),
            ".ecl52":(Workstation52, set()),
        }
        suffix = path.suffix.lower()
        if suffix not in readers:
            raise ValueError("只支持从选定的 .ecl55/.ecl54/.ecl531/.ecl53/.ecl52 建立 5.6 副本。")
        reader_type, allowed = readers[suffix]
        with self._lock:
            epoch = self.generation
        reader = reader_type(state_dir=self.state_dir)
        try:
            data = reader._read_checked(path,False)
        finally:
            reader.release_drafts()
        if any(k in data and k not in allowed for k in ("extra53","extra531","extra54","extra55","extra56")):
            raise ValueError("旧工程含不属于该版本的续做记录，没有创建副本。")
        data._origin = data._draft = None
        data["workstation_format"] = self.format_id
        for key, empty in (("extra53",_empty),("extra531",_empty531),("extra54",_empty54),("extra55",_empty55)):
            data.setdefault(key,empty())
        data["extra56"] = _empty56()
        self._validate(data)
        with self._lock:
            self._confirm(epoch)
            self._switch(data,None,True)
            self._draft_source = str(path)
            self._change("从旧预览创建 5.6 独立副本",source_name=path.name,previous_suffix=suffix)
        return data

    def inspect_continuation(self,plan_id,*,verify=False):
        from .continuation_source56 import inspect_continuation
        with self._lock:
            return deepcopy(inspect_continuation(self,plan_id,verify=verify))

    def list_continuations(self):
        from .followup56 import list_continuations
        with self._lock:
            return deepcopy(list_continuations(self))

    def resolve_continuation(self,semantic_key):
        from .followup56 import resolve_continuation
        with self._lock:
            return deepcopy(resolve_continuation(self,semantic_key))

    def preview_continuation(self,plan_id):
        from .continuation56 import preview_continuation
        return preview_continuation(self,plan_id)

    def start_continuation(self,proposal):
        from .continuation56 import start_continuation
        with self._lock:
            eid = start_continuation(self,proposal)
            return {"plan_id":proposal["plan_id"],"experiment_id":eid}
