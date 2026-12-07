"""货币战争「羁绊链路」全收集：任务数据、目标阵容与进度存档。

本模块只做纯逻辑：读取官方任务数据、挑选下一局的目标羁绊、构造 Lineup、
读写进度、以及按「通关结算时的上阵阵容」核对哪些任务已完成。
局内买牌、升级、布阵、装备等决策仍由 currency_wars.py 与
currency_wars_strategy.py 负责，不在这里复制一套 AI。

数据来源见 assets/config/currency_wars_bonds.json 的 sources 字段：
任务与羁绊阈值来自游戏数据（4.7.0，S2 入画奇航，共 67 项、1340 星琼），
角色站位与费用来自同一份游戏数据快照，成员名单与中文维基/英文维基交叉核对。
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass

from utils import paths

DATA_PATH = os.path.join("assets", "config", "currency_wars_bonds.json")
PROGRESS_NAME = "currency_wars_bond_chain.json"
SCHEMA = 1
# 棋盘上限：前台 4 格 + 后台 5 格（currency_wars_ui.py:61-63 的 FRONT_X/back_row）。
CAPACITY = 9
# RANK_NAMES 下标 6 = 投资大师（currency_wars_ui.py:34）。
MASTER_RANK = 6
TRAILBLAZER = "开拓者"
TRAILBLAZER_ALIASES = ("开拓者", "开拓者•欢愉", "开拓者·欢愉")
# 引擎目前按「特殊角色」跳过购买/移动的羁绊成员：
# 丹恒·饮月、白厄、星神★阿哈。羁绊模式会按目标临时放行，见 currency_wars.py。
SPECIAL_MEMBERS = frozenset(("丹恒·饮月", "白厄", "星神★阿哈", "星神☆阿哈"))
AHA_NAMES = ("星神★阿哈", "星神☆阿哈")

# 主 C 与生存位优先级参考 tasks/weekly/currency_wars_strategy.py:114-149 的现有 S2 攻略，
# 仅用于在羁绊成员里挑主 C 和补位，不改变引擎决策。
CORE_PRIORITY = (
    "翡翠", "那刻夏", "流萤", "希露瓦", "银狼LV.999", "黄泉", "大黑塔", "阿格莱雅",
    "海瑟音", "镜流", "景元", "飞霄", "万敌", "云璃", "卡芙卡", "刃", "真理医生",
    "银枝", "波提欧", "乱破", "雪衣", "姬子·启行", "知更鸟", "托帕&账账", "砂金·戏浪",
)
SUSTAIN_PRIORITY = ("风堇", "藿藿", "白露", "罗刹", "灵砂", "娜塔莎", "砂金", "符玄", "加拉赫")
SUPPORT_POOL = (
    "那刻夏", "刻律德菈", "星期日", "花火", "知更鸟", "昔涟", "风堇", "藿藿",
    "砂金", "符玄", "缇宝", "寒鸦", "白露", "银狼LV.999", "翡翠",
)
SUPPORT_RESERVE = 2


@dataclass(frozen=True)
class BondTask:
    id: int
    trait_id: int
    bond: str
    category: str
    title: str
    threshold: int
    kind: str
    exact: bool
    master: bool
    modes: tuple[int, ...]
    jade: int

    @property
    def key(self) -> str:
        return str(self.id)


@dataclass(frozen=True)
class RoleInfo:
    name: str
    cost: int
    position: str
    traits: frozenset[int]


@dataclass(frozen=True)
class Target:
    """一局的目标：需要同时激活的羁绊、成员与核对用的任务。"""

    bonds: tuple[tuple[int, int], ...]
    task_ids: tuple[int, ...]
    members: tuple[str, ...]
    stars: tuple[tuple[str, int], ...]
    label: str
    master: bool
    kind: str
    specials: tuple[str, ...]

    @property
    def traits(self) -> tuple[int, ...]:
        return tuple(trait for trait, _ in self.bonds)

    def describe(self, data: "BondData") -> str:
        parts = [f"{data.traits[trait]['name']} {count} 人" for trait, count in self.bonds]
        return "、".join(parts)


@dataclass(frozen=True)
class RunRecord:
    win: bool
    completed: tuple[int, ...]
    jade_gained: int
    done: int
    total: int
    jade: int
    total_jade: int
    verified: bool
    units: tuple[tuple[str, int], ...]


class CampaignStopped(Exception):
    """羁绊链路没有可执行目标：属于正常收尾，不是程序错误。"""


class BondData:
    """羁绊链路静态数据（任务、羁绊、成员、角色站位）。"""

    def __init__(self, raw: dict):
        self.raw = raw
        self.total_jade = int(raw.get("totalStellarJade") or 0)
        self.traits = {int(item["id"]): item for item in raw.get("traits", ())}
        self.tasks = tuple(
            BondTask(
                id=int(item["id"]),
                trait_id=int(item["traitId"]),
                bond=str(item["bond"]),
                category=str(item.get("category", "")),
                title=str(item.get("title", "")),
                threshold=int(item["threshold"]),
                kind=str(item.get("kind", "tier")),
                exact=bool(item.get("exact", False)),
                master=bool(item.get("master", False)),
                modes=tuple(int(mode) for mode in item.get("modes", (1, 2))),
                jade=int(item.get("jade", 20)),
            )
            for item in raw.get("tasks", ())
        )
        self.members = {
            int(trait): tuple(str(name) for name in names)
            for trait, names in (raw.get("members") or {}).items()
        }
        self.emblems = tuple(raw.get("emblems", ()))
        self.roles: dict[str, RoleInfo] = {}
        for item in raw.get("roles", ()):
            name = str(item["name"])
            if name in AHA_NAMES:
                name = AHA_NAMES[0]
            role = RoleInfo(
                name=name,
                cost=int(item.get("cost", 1)),
                position=str(item.get("position", "flexible")),
                traits=frozenset(int(t) for t in item.get("traits", ())),
            )
            if name not in self.roles:
                self.roles[name] = role
        self.tasks_by_trait: dict[int, tuple[BondTask, ...]] = {}
        for task in self.tasks:
            self.tasks_by_trait.setdefault(task.trait_id, ())
            self.tasks_by_trait[task.trait_id] += (task,)

    def role(self, name: str) -> RoleInfo | None:
        if name in AHA_NAMES:
            name = AHA_NAMES[0]
        return self.roles.get(name)


def load_data(path: str | None = None) -> BondData:
    """读取羁绊链路数据；文件缺失或损坏时抛 RuntimeError，由调用方提示用户。"""
    data_path = path or DATA_PATH
    with open(data_path, "r", encoding="utf-8") as file:
        raw = json.load(file)
    data = BondData(raw)
    if not data.tasks or data.total_jade <= 0:
        raise RuntimeError(f"羁绊链路数据为空或缺少星琼总量：{data_path}")
    return data


def progress_path() -> str:
    return os.path.join(paths.data_dir(), PROGRESS_NAME)


def _atomic_write(path: str, payload: dict) -> None:
    """原子写进度文件（临时文件 + os.replace），避免中途退出留下半个 JSON。"""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=1)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Progress:
    """羁绊链路进度：已完成任务、重试次数与最近记录。"""

    def __init__(self, data: BondData, path: str | None = None):
        self.data = data
        self.path = path or progress_path()
        self.done: dict[str, dict] = {}
        self.attempts: dict[str, int] = {}
        self.history: list[dict] = []
        self.updated_at = 0.0
        self.load()

    def load(self) -> None:
        corrupt = False
        try:
            with open(self.path, "r", encoding="utf-8") as file:
                raw = json.load(file)
        except (OSError, ValueError):
            raw = None
            corrupt = os.path.exists(self.path)
        if not isinstance(raw, dict) or raw.get("schema") != SCHEMA:
            if raw is not None or corrupt:
                # 保留损坏存档以便排查，不直接覆盖（Config 的损坏处理同思路）。
                try:
                    os.replace(self.path, self.path + ".broken")
                except OSError:
                    pass
            return
        tasks = raw.get("tasks")
        if isinstance(tasks, dict):
            self.done = {str(key): dict(value) for key, value in tasks.items() if isinstance(value, dict)}
        attempts = raw.get("attempts")
        if isinstance(attempts, dict):
            self.attempts = {str(key): int(value) for key, value in attempts.items()
                             if isinstance(value, (int, float))}
        history = raw.get("history")
        if isinstance(history, list):
            self.history = [dict(item) for item in history if isinstance(item, dict)][-30:]
        self.updated_at = float(raw.get("updatedAt") or 0)

    def save(self) -> None:
        self.updated_at = time.time()
        payload = {
            "schema": SCHEMA,
            "updatedAt": self.updated_at,
            "tasks": self.done,
            "attempts": self.attempts,
            "history": self.history[-30:],
        }
        _atomic_write(self.path, payload)

    def is_done(self, task: BondTask) -> bool:
        return task.key in self.done

    def done_ids(self) -> set[int]:
        return {int(key) for key in self.done if key.isdigit()}

    def remaining(self, rank_tier: int | None = None) -> tuple[BondTask, ...]:
        return tuple(task for task in self.data.tasks if not self.is_done(task))

    def jade(self) -> int:
        return sum(int(self.done.get(task.key, {}).get("jade", task.jade))
                   for task in self.data.tasks if self.is_done(task))

    def mark(self, tasks: "list[BondTask] | tuple[BondTask, ...]", *, units, rank_tier) -> int:
        gained = 0
        at = time.time()
        for task in tasks:
            if self.is_done(task):
                continue
            self.done[task.key] = {
                "bond": task.bond,
                "title": task.title,
                "jade": task.jade,
                "rank": rank_tier,
                "at": at,
                "units": [name for name, _ in units],
            }
            gained += task.jade
            self.attempts.pop(task.key, None)
        return gained

    def fail(self, tasks: "list[BondTask] | tuple[BondTask, ...]") -> None:
        for task in tasks:
            self.attempts[task.key] = self.attempts.get(task.key, 0) + 1

    def append_history(self, record: RunRecord, *, target: Target | None, rank_tier: int | None,
                       mode: str | None) -> None:
        self.history.append({
            "at": time.time(),
            "win": record.win,
            "verified": record.verified,
            "target": list(target.bonds) if target else [],
            "label": target.label if target else "",
            "completed": list(record.completed),
            "jade": record.jade_gained,
            "done": record.done,
            "rank": rank_tier,
            "mode": mode,
        })

    def summary(self) -> dict:
        total = len(self.data.tasks)
        done = len(self.done_ids())
        jade = self.jade()
        return {
            "done": done,
            "total": total,
            "jade": jade,
            "targetJade": self.data.total_jade,
        }


def rank_index(names: tuple[str, ...], index: int | None) -> int | None:
    return index if index is not None and 0 <= index < len(names) else None


def _member_priority(data: BondData, name: str) -> tuple[int, int]:
    role = data.role(name)
    cost = role.cost if role else 1
    if name in CORE_PRIORITY:
        return CORE_PRIORITY.index(name), -cost
    if name in SUSTAIN_PRIORITY:
        return 100 + SUSTAIN_PRIORITY.index(name), -cost
    return 200, -cost


def _choose_members(data: BondData, trait_id: int, count: int, selected: set[str]) -> list[str]:
    candidates = [name for name in data.members.get(trait_id, ()) if name not in selected]
    candidates.sort(key=lambda name: _member_priority(data, name))
    if len(candidates) < count:
        return []
    return candidates[:count]


class Campaign:
    """一次「羁绊链路全收集」的运行状态与目标选择。"""

    def __init__(self, data: BondData, progress: Progress, *, trailblazer: str = "",
                 capacity: int = CAPACITY, max_attempts: int = 3):
        self.data = data
        self.progress = progress
        self.trailblazer = trailblazer.strip()
        self.capacity = max(1, min(int(capacity or CAPACITY), CAPACITY))
        self.max_attempts = max(1, int(max_attempts or 3))
        self.current: Target | None = None
        self.finished = False

    # ── 目标选择 ──────────────────────────────────────────────
    def _eligible(self, task: BondTask, rank_tier: int | None) -> bool:
        if self.progress.is_done(task):
            return False
        if self.progress.attempts.get(task.key, 0) >= self.max_attempts:
            return False
        if task.master and not (rank_tier is not None and rank_tier >= MASTER_RANK):
            return False
        return True

    def pending(self, rank_tier: int | None) -> list[BondTask]:
        return [task for task in self.data.tasks if self._eligible(task, rank_tier)]

    def waiting_for_rank(self) -> bool:
        """只剩大师任务、尚未读到职级时，先允许进入职级页读取职级再选目标。"""
        return not self.pending(None) and bool(self.pending(MASTER_RANK))

    def blocked_reason(self, rank_tier: int | None) -> str:
        remaining = [task for task in self.data.tasks if not self.progress.is_done(task)]
        if not remaining:
            return "羁绊链路任务已全部完成"
        if not self.trailblazer:
            needs = sorted({task.bond for task in remaining
                            if TRAILBLAZER in self.data.members.get(task.trait_id, ())
                            and self.progress.attempts.get(task.key, 0) < self.max_attempts})
            if needs:
                return ("剩余任务需要上阵开拓者（" + "、".join(needs) + "），"
                        "请在 userdata/config.yaml 填写 currencywars_bond_chain_trailblazer_name（或 currencywars_remembrance_trailblazer_name）")
        master = [task for task in remaining if task.master]
        normal = [task for task in remaining if not task.master]
        if normal:
            names = "、".join(sorted({task.bond for task in normal}))
            exhausted = [task for task in normal if self.progress.attempts.get(task.key, 0) >= self.max_attempts]
            if exhausted:
                return f"剩余 {len(normal)} 项普通任务的重试次数已用尽（{names}），请调大重试次数或重新运行"
            return (f"剩余 {len(normal)} 项普通任务在当前配置下没有可构造的羁绊阵容（{names}），"
                    "请检查人口上限、开拓者名字与重试次数")
        if rank_tier is None:
            return "剩余任务均要求「投资大师及以上职级」，但本次运行没有读到当前职级；请确认使用标准博弈并把职级难度设为最高"
        if rank_tier < MASTER_RANK:
            return (f"剩余 {len(master)} 项任务要求「投资大师及以上职级」，当前职级为"
                    f"「{RANK_NAMES[rank_tier]}」；请先用「冲职级」预设把职级提升到投资大师后再运行")
        names = "、".join(sorted({task.bond for task in master}))
        return f"剩余 {len(master)} 项大师任务重试次数已用尽（{names}），请调大重试次数或重新运行"

    def select(self, rank_tier: int | None, *, prefer_trait: int | None = None) -> Target | None:
        """挑选下一局目标；没有可执行目标时返回 None（调用方用 blocked_reason 提示）。"""
        pending = self.pending(rank_tier)
        if not pending:
            self.current = None
            return None
        groups = self._group(pending, rank_tier)
        if not groups:
            self.current = None
            return None
        groups.sort(key=lambda group: (-max(self._required(group, trait) for trait, _ in group),
                                       min(trait for trait, _ in group)))
        if prefer_trait is not None:
            preferred = [group for group in groups if any(trait == prefer_trait for trait, _ in group)]
            groups = preferred or groups
        target = self._build(groups[0], pending, rank_tier)
        if target is None:
            # 成员不足或缺少开拓者名字：跳过该组，尝试下一组。
            for group in groups[1:]:
                target = self._build(group, pending, rank_tier)
                if target is not None:
                    break
        if target is None:
            # 合并组构造不出来时退回逐个羁绊单独成局，避免整组任务永远无法推进。
            trait_tasks = {}
            for task in pending:
                trait_tasks.setdefault(task.trait_id, []).append(task)
            for group, tasks in sorted(trait_tasks.items()):
                target = self._build([(group, tasks)], pending, rank_tier)
                if target is not None:
                    break
        self.current = target
        return target

    def _tasks_of(self, pending: list[BondTask], trait: int) -> list[BondTask]:
        return [task for task in pending if task.trait_id == trait]

    def _required(self, group: list[tuple[int, list[BondTask]]], trait: int) -> int:
        for item_trait, tasks in group:
            if item_trait == trait:
                return max(task.threshold for task in tasks)
        return 0

    def _group(self, pending: list[BondTask], rank_tier: int | None) -> list[list[tuple[int, list[BondTask]]]]:
        """把可同时凑出的羁绊贪心合到一局，减少总对局数。"""
        by_trait: dict[int, list[BondTask]] = {}
        for task in pending:
            by_trait.setdefault(task.trait_id, []).append(task)
        entries = sorted(by_trait.items(), key=lambda item: (-max(t.threshold for t in item[1]),
                                                             min(t.threshold for t in item[1])))
        groups: list[list[tuple[int, list[BondTask]]]] = []
        used: set[int] = set()
        for trait, tasks in entries:
            if trait in used:
                continue
            group = [(trait, tasks)]
            used.add(trait)
            required = max(task.threshold for task in tasks)
            kind = "three_star" if any(task.kind == "three_star" for task in tasks) else "tier"
            exact = any(task.exact for task in tasks)
            members = set(self._trait_members(trait, required))
            if kind == "tier" and not exact:
                for other_trait, other_tasks in entries:
                    if other_trait in used:
                        continue
                    if TRAILBLAZER in self.data.members.get(other_trait, ()) and not self.trailblazer:
                        continue
                    other_required = max(task.threshold for task in other_tasks)
                    if any(task.kind == "three_star" for task in other_tasks):
                        continue
                    if any(task.exact for task in other_tasks):
                        continue
                    candidate = self._trait_members(other_trait, other_required)
                    if len(members | set(candidate)) <= self.capacity - SUPPORT_RESERVE:
                        group.append((other_trait, other_tasks))
                        used.add(other_trait)
                        members |= set(candidate)
            groups.append(group)
        return groups

    def _trait_members(self, trait: int, required: int) -> list[str]:
        return list(self.data.members.get(trait, ()))[:required]

    def _build(self, group: list[tuple[int, list[BondTask]]], pending: list[BondTask],
               rank_tier: int | None) -> Target | None:
        selected: list[str] = []
        tasks: list[BondTask] = []
        traits: list[tuple[int, int]] = []
        for trait, bond_tasks in group:
            required = max(task.threshold for task in bond_tasks)
            three_star = any(task.kind == "three_star" for task in bond_tasks)
            # 同一角色可以同时计入多个羁绊：先数已选角色里带该羁绊的人数，再补差额。
            have = sum(1 for name in selected if trait in (self.data.role(name).traits if self.data.role(name) else ()))
            need = required - have
            if three_star:
                # 翡翠留给主 C 位，3 星目标只从其余千星商会成员里选。
                candidates = [name for name in self.data.members.get(trait, ())
                              if name != "翡翠" and name not in selected]
                candidates.sort(key=lambda name: _member_priority(self.data, name))
                need = max(need, 4 - sum(1 for name in selected
                                         if name != "翡翠" and trait in self.data.role(name).traits))
            else:
                candidates = [name for name in self.data.members.get(trait, ())
                              if name not in selected]
                candidates.sort(key=lambda name: _member_priority(self.data, name))
            if need > 0:
                if len(candidates) < need:
                    return None
                selected.extend(candidates[:need])
            if three_star and "翡翠" in self.data.members.get(trait, ()) and "翡翠" not in selected:
                if len(selected) < self.capacity:
                    selected.append("翡翠")
            tasks.extend(bond_tasks)
            traits.append((trait, required))
        for trait, required in traits:
            count = sum(1 for name in selected
                        if self.data.role(name) and trait in self.data.role(name).traits)
            if count < required:
                return None
        if self.trailblazer:
            selected = [self.trailblazer if name in TRAILBLAZER_ALIASES else name for name in selected]
        elif any(name in TRAILBLAZER_ALIASES for name in selected):
            return None
        kind = "three_star" if any(task.kind == "three_star" for task in tasks) else "tier"
        exact = any(task.exact for task in tasks)
        specials = tuple(dict.fromkeys(name for name in selected if name in SPECIAL_MEMBERS))
        if kind == "three_star":
            # 千星商会任务统计「3 星成员数」：4 名成员追 3 星，翡翠作为主 C 单独上阵。
            star_members = [name for name in selected if name != "翡翠"][:4]
            if len(star_members) < 4:
                return None
            stars = tuple((name, 3) for name in star_members)
            three_star_level = 8
        else:
            stars = tuple((name, 2) for name in selected)
            three_star_level = None
        if not self._can_field(traits, selected, exact, kind):
            return None
        label = "、".join(f"{self.data.traits[trait]['name']}{required}" for trait, required in traits)
        return Target(
            bonds=tuple(traits),
            task_ids=tuple(task.id for task in tasks),
            members=tuple(selected),
            stars=stars,
            label=label,
            master=any(task.master for task in tasks),
            kind=kind,
            specials=specials,
        )

    def _can_field(self, traits: list[tuple[int, int]], members: list[str], exact: bool, kind: str) -> bool:
        front_only = back_only = 0
        for name in members:
            role = self.data.role(name)
            position = role.position if role else "flexible"
            if position == "front":
                front_only += 1
            elif position == "back":
                back_only += 1
        return front_only <= 4 and back_only <= 5

    # ── 结算核对 ──────────────────────────────────────────────
    def evaluate(self, units: "tuple[tuple[str, int], ...]", *, rank_tier: int | None,
                 mode: str | None) -> list[BondTask]:
        """按通关结算时的上阵阵容核对所有未完成任务（不止本局目标）。"""
        counts: dict[int, list[int]] = {}
        for name, stars in units:
            name = self._canonical_name(name)
            role = self.data.role(name)
            if role is None:
                continue
            for trait in role.traits:
                counts.setdefault(trait, []).append(int(stars or 1))
        completed: list[BondTask] = []
        for task in self.data.tasks:
            if self.progress.is_done(task):
                continue
            if task.master and not (mode == "normal" and rank_tier is not None and rank_tier >= MASTER_RANK):
                continue
            stars_list = counts.get(task.trait_id, ())
            if task.kind == "three_star":
                ok = sum(1 for stars in stars_list if stars >= 3) >= task.threshold
            elif task.exact:
                ok = len(stars_list) == task.threshold
            else:
                ok = len(stars_list) >= task.threshold
            if ok:
                completed.append(task)
        return completed

    def _canonical_name(self, name: str) -> str:
        if self.trailblazer and name == self.trailblazer:
            return TRAILBLAZER
        if name in AHA_NAMES:
            return AHA_NAMES[0]
        return name

    def record(self, *, win: bool, units: "tuple[tuple[str, int], ...]", rank_tier: int | None,
               mode: str | None) -> RunRecord:
        target = self.current
        verified = units is not None and len(units) > 0
        completed: list[BondTask] = []
        if win and verified:
            completed = self.evaluate(units, rank_tier=rank_tier, mode=mode)
        gained = self.progress.mark(completed, units=units or (), rank_tier=rank_tier)
        task_ids = {task.id for task in completed}
        if target is not None:
            missed = [self.data_task(task_id) for task_id in target.task_ids
                      if task_id not in task_ids and not self.progress.is_done(self.data_task(task_id))]
            missed = [task for task in missed if task is not None]
            if win and not verified:
                # 读到胜负但没有棋盘：不冒领，按失败计一次重试。
                self.progress.fail([self.data_task(task_id) for task_id in target.task_ids
                                    if self.data_task(task_id) is not None])
            elif missed:
                self.progress.fail(missed)
        summary = self.progress.summary()
        record = RunRecord(
            win=bool(win),
            completed=tuple(task.id for task in completed),
            jade_gained=gained,
            done=summary["done"],
            total=summary["total"],
            jade=summary["jade"],
            total_jade=summary["targetJade"],
            verified=bool(verified),
            units=tuple(units or ()),
        )
        self.progress.append_history(record, target=target, rank_tier=rank_tier, mode=mode)
        self.progress.save()
        if summary["done"] >= summary["total"]:
            self.finished = True
        return record

    def data_task(self, task_id: int) -> BondTask | None:
        for task in self.data.tasks:
            if task.id == task_id:
                return task
        return None

    # ── 日志/通知文案 ─────────────────────────────────────────
    def describe_progress(self) -> str:
        summary = self.progress.summary()
        return (f"羁绊链路进度：{summary['done']}/{summary['total']} 项，"
                f"{summary['jade']}/{summary['targetJade']} 星琼")


RANK_NAMES = ("黑铁", "青铜", "翠钢", "钴银", "冰钛", "紫金", "投资大师", "资本帝王", "财富造物主")


def _ordered_members(data: BondData, target: Target, capacity: int, exact_trait: int | None):
    """返回（主 C、羁绊成员、补位角色），补位优先带一名生存位。"""
    members = list(dict.fromkeys(target.members))
    if target.kind == "three_star":
        core = next((name for name in members if name == "翡翠"), members[0])
    else:
        core = next((name for name in CORE_PRIORITY if name in members), None)
        if core is None:
            core = max(members, key=lambda name: (data.role(name).cost if data.role(name) else 1))
    order = sorted(members, key=lambda name: (name != core, _member_priority(data, name)))
    supports: list[str] = []
    for name in SUSTAIN_PRIORITY:
        if len(order) + len(supports) >= capacity:
            break
        if name in order or name in supports:
            continue
        role = data.role(name)
        if role is None:
            continue
        if exact_trait is not None and exact_trait in role.traits:
            continue
        supports.append(name)
        break
    for name in SUPPORT_POOL:
        if len(order) + len(supports) >= capacity:
            break
        if name in order or name in supports:
            continue
        role = data.role(name)
        if role is None:
            continue
        if exact_trait is not None and exact_trait in role.traits:
            continue
        supports.append(name)
    return core, order, supports


def build_lineup(data: BondData, target: Target, *, capacity: int = CAPACITY):
    """按目标数据构造可以直接交给 currency_wars.py 使用的 Lineup。

    只依赖 currency_wars_strategy 的数据模型，不改变其决策函数：
    preferences 覆盖全部目标成员与补位角色，combo/combo_goal 让停搜与升人口
    跟着羁绊目标走，stars 让引擎为羁绊成员留牌，front/back 只放站位允许的角色。
    """
    from tasks.weekly import currency_wars_strategy as strategy

    exact_trait = None
    if target.kind == "tier":
        for task in data.tasks:
            if task.id in target.task_ids and task.exact:
                exact_trait = task.trait_id
                break
    core, members, supports = _ordered_members(data, target, capacity, exact_trait)
    ordered = members + supports
    if not members:
        return None
    front: list[str] = []
    back: list[str] = []
    targets = set(members)
    dropped_supports: list[str] = []

    def place(zone: str, name: str) -> bool:
        if zone == "front":
            if len(front) < 4:
                front.append(name)
                return True
        else:
            if len(back) < 5:
                back.append(name)
                return True
        return False

    # 先给只能站固定位置的角色留好位置，再放前后台通用的角色，最后才轮到补位。
    for position in ("front", "back", "flexible"):
        for name in ordered:
            role = data.role(name)
            if role is None:
                role_position = "flexible"
            else:
                role_position = role.position
            if role_position != position:
                continue
            if position == "front":
                fits = len(front) < 4
            elif position == "back":
                fits = len(back) < 5
            else:
                fits = len(front) < 4 or len(back) < 5
            if not fits:
                if name in targets:
                    return None
                dropped_supports.append(name)
                continue
            if position == "flexible":
                place("front" if len(front) < 4 else "back", name)
            else:
                place(position, name)
    ordered = [name for name in ordered if name not in dropped_supports]
    # 主 C 优先排在前面，其余按攻略优先级。
    ordered.sort(key=lambda name: (name != core, _member_priority(data, name)))
    front.sort(key=lambda name: (name != core, ordered.index(name) if name in ordered else 99))
    back.sort(key=lambda name: (name != core, ordered.index(name) if name in ordered else 99))
    # 星神★阿哈在商店里也可能显示为星神☆阿哈：两种写法都登记为偏好，但都不计入羁绊人数。
    if any(name in AHA_NAMES for name in ordered):
        for alias in AHA_NAMES:
            if alias in ordered or alias in front or alias in back:
                continue
            if len(back) < 5:
                back.append(alias)
            elif len(front) < 4:
                front.append(alias)
            break
    if len(front) > 4 or len(back) > 5:
        return None
    stars = dict(target.stars)
    stars.setdefault(core, 2)
    star_tuple = tuple((name, stars[name]) for name in members if name in stars)
    emblems = tuple(
        str(emblem["name"]) for emblem in data.emblems
        if int(emblem.get("traitId", 0)) in target.traits
    )
    final_supports = tuple(name for name in supports if name not in dropped_supports)
    return strategy.Lineup(
        cores=(core,),
        front=tuple(front),
        back=tuple(back),
        stars=star_tuple,
        compatible_front=frozenset(
            name for name in ordered
            if name != core and (data.role(name) is None or data.role(name).position != "back")
        ),
        dot=frozenset(),
        halos=(),
        level_from=(1, 4),
        three_star_level=8 if target.kind == "three_star" else None,
        settle_with=(),
        combo=frozenset(members),
        combo_goal=len(members),
        key_supports=final_supports,
        emblems=emblems,
        dancers=(),
        guide_front=frozenset(),
        dragon_bond=None,
        a820=False,
    )


def permitted_specials(target: Target | None) -> frozenset[str]:
    """本局需要临时放行的「特殊角色」；不需要时返回空集合。"""
    if target is None:
        return frozenset()
    return frozenset(name for name in target.specials if name in SPECIAL_MEMBERS)


def unlock_specials(target: Target | None):
    """临时从 strategy.SPECIAL 中移除本局需要的特殊角色，返回恢复函数。

    引擎把丹恒·饮月、白厄、星神★阿哈当成不可购买/不可移动的特殊单位；
    羁绊任务里的云上五骁、黄金大饭店、欢愉必须上阵这些角色，因此只在
    羁绊模式的这一局里放行，退出时恢复，普通策略不受影响。
    """
    from tasks.weekly import currency_wars_strategy as strategy

    allowed = permitted_specials(target)
    if not allowed:
        return lambda: None
    original = strategy.SPECIAL
    strategy.SPECIAL = frozenset(original - allowed)

    def restore():
        strategy.SPECIAL = original

    return restore
