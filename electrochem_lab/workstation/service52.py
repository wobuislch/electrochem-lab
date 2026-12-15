"""Phase 5.2 service profile; legacy workspaces remain independently readable."""
from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

from ..desktop import project, workflow
from . import persistence
from .lab_records import LabRecords, bind_dataset, ensure, validate
from .service import Workstation, _BOUNDED_LOAD_MIN, _MODES, _check, _selected
from .profile52 import settings_dir


class Workstation52(Workstation):
    suffix = ".ecl52"
    format_id = "ElectroChemLab/0.5.2-preview/1"

    def __init__(self, state_dir=None):
        super().__init__(state_dir=state_dir or settings_dir())
        self.lab = LabRecords(self)

    def _validate(self, data):
        super()._validate(data)
        validate(data)
        return data

    def _make_project(self, name, purpose, plan):
        data = super()._make_project(name, purpose, plan)
        ensure(data)
        return data

    def open_legacy_copy(self, path):
        path = project._local(path)
        if path.suffix.lower() != ".ecl51" or path.is_symlink() or not path.is_file():
            raise ValueError("仅可从选定的 .ecl51 预览工程创建副本。")
        with self._lock:
            epoch = self.generation
        data = _check(persistence.load(path) if path.stat().st_size >= _BOUNDED_LOAD_MIN
                      else project.load_project(path))
        data._origin = data._draft = None
        data["workstation_format"] = self.format_id
        ensure(data)
        self._validate(data)
        with self._lock:
            self._confirm(epoch)
            self._switch(data, None, True)
            self._draft_source=str(path)
            self._change("从旧预览创建副本", previous_version="0.5.1", source_name=path.name)
        return data

    def _prepare_file(self,data,path,draft):
        from .lab_trace import guard_output
        guard_output(data,path,saving=True)
        return super()._prepare_file(data,path,draft)

    def _stage_import_link(self, pending, contexts):
        combined={**self.project,"datasets":[*self.datasets,*pending]}
        links={}
        for ds,aid in zip(pending,contexts):
            if aid:
                link=bind_dataset(combined,ds["id"],aid)
                if link.get("experiment_id") and not ds.get("experiment_id"):
                    ds["experiment_id"]=link["experiment_id"]
                acquisition=self.lab.get("acquisition",aid)
                for field,key in (("replicate_id","replicate_id"),("repeat_type","replicate_type")):
                    value=acquisition.get(field)
                    supplied=ds["metadata"].get(key)
                    if supplied not in (None,"") and value not in (None,"") and supplied!=value:
                        raise ValueError("文件填写的重复编号或类型与正式采集不符；请核对导入预览。")
                    if value not in (None,"") and supplied in (None,""):
                        ds["metadata"][key]=value
                links[ds["id"]]=link
                for kind in ("sample","electrode","batch","acquisition"):
                    key=kind+"_id"
                    if link.get(key):
                        obj=self.lab.get(kind,link[key])
                        if not ds["metadata"].get(key):
                            ds["metadata"][key]=obj.get("code") or link[key]
        return links

    def _publish_import_link(self, staged):
        self.project["lab52"]["dataset_links"].update(staged)

    def associate(self,did,eid,**metadata):
        with self._lock:
            ds=_selected(self.project,[did])[0]
            links=self.project["lab52"]["dataset_links"]
            if did in links and ds.get("experiment_id")==eid:
                if "batch" in metadata and metadata["batch"]!=self.metadata(did).get("batch_id"):
                    raise ValueError("已关联正式批次，批次编号不能从此入口覆盖。")
                for k in ("acquisition_id","sample_id","electrode_id","batch_id","replicate_type","replicate_id"):
                    if k in metadata and metadata[k]!=self.metadata(did).get(k):
                        raise ValueError("已关联正式采集；需先在追溯页解除采集关联，再修改身份。")
            result=super().associate(did,eid,**metadata)
            if did in links and links[did].get("experiment_id")!=eid:
                links.pop(did)
            return result

    def update_dataset(self,did,**metadata):
        ds=_selected(self.project,[did])[0]
        return self.associate(did,ds.get("experiment_id"),**metadata)

    def save_workflow(self,name,ids,params=None):
        with self._lock:
            key=super().save_workflow(name,ids,params)
            self.project["lab52"]["workflow_ids"][key]=uuid4().hex
            return key

    def rename_workflow(self,name,new_name):
        new_name=str(new_name).strip()
        if not new_name or len(new_name)>120:
            raise ValueError("请填写 1–120 字的方法名称。")
        with self._lock:
            if name not in self.workflows or new_name in self.workflows:
                raise ValueError("工作流不存在或已使用此名称。")
            recipe={**self.workflows[name],"name":new_name}
            workflow._validated_recipe(recipe,archive_only=True)
            ids=self.project["lab52"]["workflow_ids"]
            identity=ids.pop(name)
            del self.workflows[name]
            self.workflows[new_name]=recipe
            ids[new_name]=identity
            self._change("重命名工作流",workflow_name=new_name,workflow_id=identity)
            return new_name

    def _freeze_run(self,data,run_id):
        from .lab_trace import freeze_run
        freeze_run(data,run_id)
        return ("lab52",)

    def _freeze_fit(self,data,fit):
        from .lab_trace import freeze_fit
        freeze_fit(data,fit["run_id"],fit)
        return ("lab52",)

    def _export52(self, fn, path, ids, kind, params, model, *args):
        from .lab_trace import guard_output, register_export
        target=project._local(path)
        with self._lock:
            guard_output(self.project,target)
            ids=[row["id"] for row in _selected(self.project,ids)]
            generation=self.generation
            fit=None
            run=None
            if kind in _MODES:
                fit=deepcopy(self.current_fit(ids,params,model,verify=True))
                run=fit["run_id"]
            elif kind not in {"raw","curves"}:
                run=self.project["settings"].get("active_run")
        result=fn(target,ids,kind,*args,params,model)
        with self._lock:
            # If another thread mutated the project, never register an artifact
            # against the newer state merely because the export was written.
            if generation==self.generation:
                register_export(self.project,target,ids,kind,run=run,fit=fit)
                self._change("登记科研导出", output_name=target.name, output_kind=kind)
        return result

    def export_plot(self,path,ids,kind="curves",style=None,params=None,model=None):
        return self._export52(super().export_plot,path,ids,kind,params,model,style)

    def export_table(self,path,ids,kind="statistics",params=None,model=None):
        return self._export52(super().export_table,path,ids,kind,params,model)
