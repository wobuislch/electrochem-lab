"""Generate explicitly synthetic, fresh projects without legacy inputs."""
import csv
from math import exp, sin, tau
from pathlib import Path
from uuid import uuid4

from .importer import read_dataset
from .project import new_experiment, new_project, save_project


def create_demo(parent, batch=1):
    """Create a distinct synthetic batch under a user-selected writable parent."""
    if type(batch) is not int or not 1 <= batch <= 100000:
        raise ValueError("合成批次须为 1–100000 的整数")
    base = Path(parent).resolve(strict=True)
    if not base.is_dir():
        raise ValueError("请选择一个已有目录")
    folder = base / f"ElectroChem Demo 合成批次 {batch}-{uuid4().hex[:8]}"
    folder.mkdir()
    project = new_project(f"Wearable Sensor Demo / 合成数据 / 批次 {batch}")
    project["groups"] = ["OCP 对照", "合成标曲", "质量检查示例"]
    project["settings"]["synthetic"] = True

    def trace(stem, method, unit, points, group, conc=None, electrode=None):
        p = folder / (stem + ".csv")
        with p.open("x", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Time (s)", f"{'Potential' if method == 'OCP' else 'Current'} ({unit})"])
            w.writerows(points)
        ds = read_dataset(p, {"x": 0, "y": 1, "header_row": 0, "x_unit": "s",
                              "y_unit": unit, "method": method})
        fields = {"synthetic": True, "group": group, "batch": f"SYN-{batch}",
                  "batch_id": f"SYN-{batch}", "electrode_id": electrode,
                  "analyte": "合成演示物", "concentration": conc,
                  "concentration_unit": "mM" if conc is not None else None,
                  "method": method, "purpose": "软件验收，不是实测"}
        e = new_experiment(stem, **fields)
        ds["experiment_id"] = e["id"]
        ds["metadata"].update(fields)
        project["datasets"].append(ds)
        project["experiments"].append(e)

    axis = list(range(61))
    ocp = [(t, round(105+5*(1-exp(-t/11))+.12*sin(t*tau/9), 8)) for t in axis]
    trace("SYN OCP 空白", "OCP", "mV", ocp, "OCP 对照", electrode=f"SYN-{batch}-OCP")
    for concentration in (0, .5, 1., 2.):
        for repeat in (1, 2):
            electrode = f"SYN-{batch}-C{concentration}-R{repeat}"
            final = -1.2 - 2.75*concentration + (repeat-1.5)*.09 + (batch-1)*.015
            points = [(t, round(final+(1.6-final)*exp(-t/8)+.025*sin(t*tau/11), 8)) for t in axis]
            trace(f"SYN i-t {concentration:g} mM R{repeat}", "i-t", "uA", points,
                  "合成标曲", concentration, electrode)
    warn = [(t, "" if t == 5 else ("bad" if t == 8 else round(-1.3+.03*t, 8))) for t in axis]
    trace("SYN 缺失与异常演示", "i-t", "uA", warn, "质量检查示例")
    path = folder / "Wearable Sensor Demo.eclab"
    save_project(project, path)
    return project, path
