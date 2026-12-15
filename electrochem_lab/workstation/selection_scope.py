"""Display-only summary. A browse filter is never a computation selection."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass


def _short(value, width=19):
    s = " ".join(str(value).split())
    return s if len(s) <= width else s[:width-6] + "…" + s[-5:]


@dataclass(frozen=True)
class SelectionScope:
    target: str
    browse: str
    different: bool
    details: str

    def display(self, widget, *, compact=False):
        message = f"计算：{self.target}"
        if self.different:
            message += f"\n筛选：{self.browse}（与计算不同）"
            message += "\n需切换？在数据中心点「分析此组」。"
        elif not compact:
            message += f"\n筛选：{self.browse}"
        widget.setText(message)
        widget.setToolTip(self.details)
        widget.setStyleSheet("color:#884c10; background:#fff4dd; padding:3px;" if self.different else "")


def describe(service, chosen, group):
    """Read ELN/record labels in O(records); do not copy or inspect point arrays."""
    ids = set(chosen)
    experiments = {e["id"]: e for e in service.experiments}
    if group not in experiments:
        group = None
    counts = Counter()
    expected = set()
    points = 0
    for ds in service.datasets:
        eid = ds.get("experiment_id")
        if group is None or group == eid:
            expected.add(ds["id"])
        if ds["id"] in ids:
            batch = (ds.get("metadata") or {}).get("batch_id", experiments.get(eid, {}).get("batch_id"))
            counts[(eid, str(batch or "批次未填"))] += 1
            points += len(ds["x"])

    def tag(eid, batch, *, full=False):
        name = experiments.get(eid, {}).get("name") or "未关联实验"
        if full:
            return f"{batch} · {name} [{eid or '未关联'}]"
        return f"{_short(batch, 14)} · {_short(name)}"

    selected = [f"{tag(e, b, full=True)}：{n} 条" for (e, b), n in counts.items()]
    count = sum(counts.values())
    target = "未勾选曲线"
    if counts:
        target = tag(*next(iter(counts)))
        if len(counts) > 1:
            target += f" 等 {len(counts)} 组"
        target += f" · {count} 条"
    if group is None:
        browse = complete = "全部实验"
    else:
        batch = experiments[group].get("batch_id") or "批次未填"
        browse, complete = tag(group, batch), tag(group, batch, full=True)
    details = "\n".join([f"筛选：{complete} · {len(expected)} 条",
                         f"计算：{count} 条 · {points:,} 点", *selected,
                         "只对勾选项计算，切换筛选或曲线可见性不改变计算目标。"])
    return SelectionScope(target, f"{browse} · {len(expected)} 条", ids != expected, details)
