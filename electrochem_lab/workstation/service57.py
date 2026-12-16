"""Read-only execution handoff on a separate preview profile."""
from copy import deepcopy

from .profile57 import SUFFIX, settings_dir
from .service56 import Workstation56, _empty56
from .service55 import Workstation55, _empty55
from .service54 import Workstation54, _empty54
from .service531 import Workstation531, _empty531
from .service53 import Workstation53, _empty
from .service52 import Workstation52


class Workstation57(Workstation56):
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.7-preview/1"

    def __init__(self,state_dir=None):
        super().__init__(state_dir=state_dir or settings_dir())

    def save(self,path=None):
        if path is None and self.path is None:
            raise ValueError("请先将工程或恢复副本另存为 .ecl57。")
        return super().save(path)

    def open_legacy_copy(self,path):
        from .lab_trace import _ordinary
        path = _ordinary(path)
        suffix=path.suffix.lower()
        keys=("extra53","extra531","extra54","extra55","extra56")
        readers={
            ".ecl56":(Workstation56,5),".ecl55":(Workstation55,4),
            ".ecl54":(Workstation54,3),".ecl531":(Workstation531,2),
            ".ecl53":(Workstation53,1),".ecl52":(Workstation52,0),
        }
        if suffix not in readers:
            raise ValueError("只支持从明确选择的 5.2–5.6 工程建立独立 5.7 副本。")
        typ,num=readers[suffix]
        with self._lock:
            epoch=self.generation
        reader=typ(state_dir=self.state_dir)
        try:
            p=reader._read_checked(path,False)
        finally:
            reader.release_drafts()
        if any(k in p for k in keys[num:]):
            raise ValueError("旧工程含不属于该版本的结构；没有创建副本。")
        p._origin=p._draft=None
        p["workstation_format"]=self.format_id
        for k,init in zip(keys,(_empty,_empty531,_empty54,_empty55,_empty56),strict=True):
            p.setdefault(k,init())
        self._validate(p)
        with self._lock:
            self._confirm(epoch)
            self._switch(p,None,True)
            self._draft_source=str(path)
            self._change("从旧工程创建独立 5.7 副本",source_name=path.name,previous_suffix=suffix)
        return p

    def is_execution_review(self,experiment_id):
        with self._lock:
            p=self.project
            if not isinstance(experiment_id,str) or experiment_id not in {r["id"] for r in p["experiments"]}:
                return False
            pi=p["lab52"]["records"].get(experiment_id,{}).get("plan_id")
            return bool(pi and any(r["plan_id"]==pi for r in p["extra55"]["plan_drafts"]))

    def inspect_execution_review(self,experiment_id):
        from .execution_review57 import inspect_execution_review
        with self._lock:
            return deepcopy(inspect_execution_review(self,experiment_id))

    def resolve_review_action(self,key):
        from .execution_review57 import resolve_review_action
        with self._lock:
            return deepcopy(resolve_review_action(self,key))

    def verify_execution_archive(self,experiment_id,dataset_id,*,key=None):
        from .acquisition_evidence57 import verify_archive
        with self._lock:
            if not self.is_execution_review(experiment_id):
                raise ValueError("请选择本项目的准确后续执行。")
            if key is not None:
                selected=self.resolve_review_action(key)
                if (not selected or selected["kind"]!="verify" or selected["object_id"]!=dataset_id
                        or selected["experiment_id"]!=experiment_id):
                    raise ValueError("曲线归属已变化，未核验；请刷新后重新选择。")
            return deepcopy(verify_archive(self,experiment_id,dataset_id))