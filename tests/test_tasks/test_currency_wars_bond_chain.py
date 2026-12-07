"""货币战争「羁绊链路全收集」的纯逻辑测试：数据、目标、阵容、进度与核对。"""

import json

import pytest

from tasks.weekly import currency_wars_bond as bond


@pytest.fixture(scope="module")
def data():
    return bond.load_data()


@pytest.fixture()
def campaign(data, tmp_path):
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    return bond.Campaign(data, progress, trailblazer="星")


def _trait_id(data, name):
    return next(trait_id for trait_id, trait in data.traits.items() if trait["name"] == name)


def test_data_contains_all_67_tasks_and_1340_jade(data):
    assert len(data.tasks) == 67
    assert data.total_jade == 1340
    assert sum(task.jade for task in data.tasks) == 1340
    assert len({task.id for task in data.tasks}) == 67
    assert len(data.tasks_by_trait) == 23
    master = [task for task in data.tasks if task.master]
    assert len(master) == 23
    assert all(task.modes == (1,) for task in master)
    assert all(task.jade == 20 for task in data.tasks)


def test_bond_member_counts_cover_task_thresholds(data):
    for task in data.tasks:
        members = data.members[task.trait_id]
        if task.kind == "three_star":
            assert len(members) >= task.threshold
            continue
        assert len(members) >= task.threshold, (task.bond, task.threshold, members)


def test_progress_roundtrip_and_attempts(data, tmp_path):
    path = str(tmp_path / "progress.json")
    progress = bond.Progress(data, path)
    tasks = [task for task in data.tasks if task.bond == "连击" and not task.master]
    gained = progress.mark(tasks, units=[("那刻夏", 2)], rank_tier=None)
    assert gained == 40
    progress.fail([data.tasks[0]])
    progress.save()

    loaded = bond.Progress(data, path)
    assert loaded.jade() == 40
    assert loaded.done_ids() == {task.id for task in tasks}
    assert loaded.attempts[str(data.tasks[0].id)] == 1
    assert loaded.summary()["done"] == 2


def test_corrupted_progress_is_quarantined(data, tmp_path, monkeypatch):
    path = str(tmp_path / "progress.json")
    with open(path, "w", encoding="utf-8") as file:
        file.write("{not json")
    progress = bond.Progress(data, path)
    assert progress.done_ids() == set()
    assert (tmp_path / "progress.json.broken").exists()


def test_select_skips_master_tasks_below_master_rank(campaign, data):
    target = campaign.select(None)
    assert target is not None
    master_ids = {task.id for task in data.tasks if task.master}
    assert not (set(target.task_ids) & master_ids)


def test_master_rank_merges_master_tasks_into_target(data, tmp_path):
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    campaign = bond.Campaign(data, progress, trailblazer="星")
    target = campaign.select(None)
    trait = target.bonds[0][0]
    rank_target = campaign.select(6, prefer_trait=trait)
    assert rank_target is not None
    assert any(task.master for task in data.tasks if task.id in rank_target.task_ids)


def test_lineup_invariants(campaign, data):
    from tasks.weekly import currency_wars_strategy as strategy

    target = campaign.select(None)
    lineup = bond.build_lineup(data, target)
    assert isinstance(lineup, strategy.Lineup)
    assert lineup.a820 is False
    assert lineup.cores
    names = {name for name, _ in lineup.stars}
    assert set(target.members) <= set(lineup.preferences)
    assert set(target.members) <= {*lineup.front, *lineup.back}
    assert set(target.members) <= names
    assert lineup.combo == frozenset(target.members)
    assert lineup.combo_goal == len(target.members)
    assert not (set(lineup.front) & set(lineup.back))
    assert len(lineup.front) <= 4
    assert len(lineup.back) <= 5


def test_exact_band_lineup_keeps_exactly_four_band_members(data, tmp_path):
    from tasks.weekly import currency_wars_strategy as strategy

    trait = _trait_id(data, "少女乐队")
    tasks = [task for task in data.tasks if task.trait_id == trait]
    campaign = bond.Campaign(data, bond.Progress(data, str(tmp_path / "bond.json")))
    target = campaign._build([(trait, tasks)], tasks, None)
    lineup = bond.build_lineup(data, target)
    band = {name for name in lineup.combo if data.role(name) and trait in data.role(name).traits}
    assert len(band) == 4
    for support in lineup.key_supports:
        role = data.role(support)
        assert role is not None and trait not in role.traits
    units = tuple((name, 2) for name in lineup.combo)
    completed = campaign.evaluate(units, rank_tier=6, mode="normal")
    assert {task.id for task in completed} == {task.id for task in data.tasks if task.trait_id == trait}


def test_three_star_tasks_need_three_star_members(data, tmp_path):
    trait = _trait_id(data, "千星商会")
    tasks = [task for task in data.tasks if task.trait_id == trait]
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    campaign = bond.Campaign(data, progress)
    target = campaign._build([(trait, tasks)], tasks, 6)
    assert target is not None and target.kind == "three_star"
    lineup = bond.build_lineup(data, target)
    assert lineup.cores == ("翡翠",)
    assert lineup.three_star_level == 8
    assert sum(1 for _, stars in lineup.stars if stars == 3) >= 4

    members = [name for name in data.members[trait]]
    completed = campaign.evaluate(tuple((name, 3) for name in members[:4]), rank_tier=6, mode="normal")
    assert {task.id for task in completed} == {task.id for task in tasks}
    assert campaign.evaluate(tuple((name, 2) for name in members[:4]), rank_tier=6, mode="normal") == []


def test_tier_tasks_need_threshold_members(data, tmp_path):
    trait = _trait_id(data, "幻月游戏")
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    campaign = bond.Campaign(data, progress)
    members = list(data.members[trait])
    five = campaign.evaluate(tuple((name, 2) for name in members[:5]), rank_tier=None, mode="normal")
    assert {task.threshold for task in five} == {5}
    seven = campaign.evaluate(tuple((name, 2) for name in members[:7]), rank_tier=6, mode="normal")
    assert {task.threshold for task in seven} == {5, 7}


def test_master_tasks_require_standard_mode_and_master_rank(data, tmp_path):
    trait = _trait_id(data, "幻月游戏")
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    campaign = bond.Campaign(data, progress)
    units = tuple((name, 2) for name in data.members[trait][:7])
    normal = campaign.evaluate(units, rank_tier=6, mode="normal")
    assert any(task.master for task in normal)
    overclock = campaign.evaluate(units, rank_tier=6, mode="overclock")
    assert not any(task.master for task in overclock)
    low_rank = campaign.evaluate(units, rank_tier=5, mode="normal")
    assert not any(task.master for task in low_rank)


def test_record_marks_completed_tasks_and_reports_summary(data, tmp_path):
    trait = _trait_id(data, "幻月游戏")
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    campaign = bond.Campaign(data, progress)
    target = campaign._build([(trait, [task for task in data.tasks if task.trait_id == trait])],
                             [task for task in data.tasks if task.trait_id == trait], 6)
    campaign.current = target
    units = tuple((name, 2) for name in data.members[trait][:7])
    record = campaign.record(win=True, units=units, rank_tier=6, mode="normal")
    assert record.win and record.verified
    assert record.done == 3
    assert record.jade == 60
    assert record.total_jade == 1340
    assert json.loads(open(progress.path, encoding="utf-8").read())["schema"] == bond.SCHEMA


def test_record_win_without_board_counts_as_retry(data, tmp_path):
    trait = _trait_id(data, "连击")
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    campaign = bond.Campaign(data, progress)
    tasks = [task for task in data.tasks if task.trait_id == trait]
    campaign.current = campaign._build([(trait, tasks)], tasks, None)
    record = campaign.record(win=True, units=(), rank_tier=None, mode="normal")
    assert not record.verified
    assert record.completed == ()
    assert all(progress.attempts.get(str(task.id)) == 1 for task in tasks)


def test_blocked_reason_points_to_master_rank(data, tmp_path):
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    for task in data.tasks:
        if not task.master:
            progress.mark([task], units=(), rank_tier=None)
    campaign = bond.Campaign(data, progress, trailblazer="星")
    assert campaign.select(None) is None
    reason = campaign.blocked_reason(None)
    assert "投资大师" in reason
    assert campaign.blocked_reason(3)


def _ideal_units(data, target):
    from tasks.weekly import currency_wars_bond as bond_module

    lineup = bond_module.build_lineup(data, target)
    assert lineup is not None, target.label
    stars = dict(lineup.stars)
    names = list(dict.fromkeys((*lineup.combo, *lineup.key_supports)))
    return tuple((name, stars.get(name, 2)) for name in names)


def test_merged_bonds_with_shared_members_build_and_progress(data, tmp_path):
    """反击/守护/小小巨人/黄金大饭店两两共享万敌或符玄，合并组必须能构造出来。"""
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    keep = {"反击", "守护", "小小巨人", "黄金大饭店"}
    progress.mark([task for task in data.tasks if task.bond not in keep], units=(), rank_tier=6)
    campaign = bond.Campaign(data, progress, trailblazer="星")
    seen = set()
    for _ in range(8):
        target = campaign.select(6)
        if target is None:
            break
        seen.update(bond.BondData(data.raw).traits[trait]["name"] for trait, _ in target.bonds)
        campaign.record(win=True, units=_ideal_units(data, target), rank_tier=6, mode="normal")
    assert progress.summary()["done"] == 67
    assert keep <= seen


def test_campaign_can_complete_all_67_tasks_in_ideal_runs(data, tmp_path):
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    campaign = bond.Campaign(data, progress, trailblazer="星")
    games = 0
    # 低职级阶段只能完成普通任务；读到投资大师后大师任务并进同一局。
    for rank in (None, 6):
        while games < 60:
            target = campaign.select(rank)
            if target is None:
                break
            campaign.record(win=True, units=_ideal_units(data, target), rank_tier=rank, mode="normal")
            games += 1
    assert progress.summary()["done"] == 67, (games, campaign.blocked_reason(6))
    assert progress.summary()["jade"] == 1340
    assert games <= 40


def test_waiting_for_rank_only_when_master_tasks_remain(data, tmp_path):
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    progress.mark([task for task in data.tasks if not task.master], units=(), rank_tier=None)
    campaign = bond.Campaign(data, progress, trailblazer="星")
    assert campaign.select(None) is None
    assert campaign.waiting_for_rank() is True
    assert campaign.select(6) is not None


def test_blocked_reason_mentions_missing_trailblazer_name(data, tmp_path):
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    keep = {task.id for task in data.tasks if task.bond == "星核猎手" and task.master}
    progress.mark([task for task in data.tasks if task.id not in keep], units=(), rank_tier=6)
    campaign = bond.Campaign(data, progress)  # 未配置开拓者名字
    assert campaign.select(6) is None
    reason = campaign.blocked_reason(6)
    assert "开拓者" in reason and "星核猎手" in reason


def test_campaign_finishes_when_everything_is_done(data, tmp_path):
    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    progress.mark(list(data.tasks), units=(), rank_tier=6)
    campaign = bond.Campaign(data, progress)
    assert campaign.select(6) is None
    assert "全部完成" in campaign.blocked_reason(6)


def test_aha_alias_is_purchasable_but_not_counted(data, tmp_path):
    trait = _trait_id(data, "欢愉")
    tasks = [task for task in data.tasks if task.trait_id == trait]
    campaign = bond.Campaign(data, bond.Progress(data, str(tmp_path / "bond.json")))
    target = campaign._build([(trait, tasks)], tasks, 6)
    lineup = bond.build_lineup(data, target)
    assert "星神★阿哈" in lineup.preferences
    assert "星神☆阿哈" in lineup.preferences
    assert len(lineup.combo) == len(target.members)


def test_supports_never_violate_card_position(data, tmp_path):
    trait = _trait_id(data, "少女乐队")
    tasks = [task for task in data.tasks if task.trait_id == trait]
    campaign = bond.Campaign(data, bond.Progress(data, str(tmp_path / "bond.json")))
    target = campaign._build([(trait, tasks)], tasks, None)
    for lineup in (bond.build_lineup(data, target),):
        for name in lineup.front:
            role = data.role(name)
            assert role is None or role.position in ("front", "flexible")
        for name in lineup.back:
            role = data.role(name)
            assert role is None or role.position in ("back", "flexible")


def test_special_members_are_unlocked_only_for_target(data, tmp_path):
    from tasks.weekly import currency_wars_strategy as strategy

    trait = _trait_id(data, "云上五骁")
    tasks = [task for task in data.tasks if task.trait_id == trait]
    campaign = bond.Campaign(data, bond.Progress(data, str(tmp_path / "bond.json")))
    target = campaign._build([(trait, tasks)], tasks, 6)
    original = strategy.SPECIAL
    restore = bond.unlock_specials(target)
    try:
        assert "丹恒·饮月" not in strategy.SPECIAL
        assert "丹恒·饮月" in original
    finally:
        restore()
    assert strategy.SPECIAL is original


def test_progress_file_path_uses_userdata(monkeypatch, tmp_path):
    monkeypatch.setattr(bond.paths, "data_dir", lambda: str(tmp_path))
    assert bond.progress_path() == str(tmp_path / bond.PROGRESS_NAME)


def test_bond_mode_is_disabled_for_weekly_and_takeover(monkeypatch):
    from types import SimpleNamespace

    from tasks.weekly import currency_wars as task

    monkeypatch.setattr(task, "cfg", SimpleNamespace(get_value=lambda key, default=None: True))
    war = task.CurrencyWars.__new__(task.CurrencyWars)
    assert war._bond_chain_enabled(loop=True) is True
    assert war._bond_chain_enabled() is False
    assert war._bond_chain_enabled(weekly=True, loop=True) is False
    assert war._bond_chain_enabled(resume=True, loop=True) is False


def test_record_uses_only_fielded_units_and_restores_specials(monkeypatch):
    from types import SimpleNamespace

    from tasks.weekly import currency_wars as task

    war = task.CurrencyWars.__new__(task.CurrencyWars)
    war.bond_mode = True
    war._start_match_sent = True
    war.result = True
    war.mode = "normal"
    war.last_rank_tier = 6
    restored = []
    war.bond_restore_specials = lambda: restored.append(True)
    war.last_board = SimpleNamespace(slots=[
        SimpleNamespace(zone="front", unit=SimpleNamespace(name="托帕&账账", stars=2)),
        SimpleNamespace(zone="back", unit=SimpleNamespace(name="翡翠", stars=2)),
        SimpleNamespace(zone="bench", unit=SimpleNamespace(name="砂金", stars=1)),
        SimpleNamespace(zone="front", unit=None),
    ])
    seen = {}

    class FakeCampaign:
        finished = False

        def record(self, **kwargs):
            seen.update(kwargs)
            return SimpleNamespace(win=True, verified=True, completed=(1, 2), jade_gained=40,
                                   done=2, total=67, jade=40, total_jade=1340)

    war.bond_chain = FakeCampaign()
    war._bond_chain_record()
    assert seen["win"] is True
    assert seen["units"] == (("托帕&账账", 2), ("翡翠", 2))
    assert restored == [True]
    assert war.bond_restore_specials is None


class _FakeRankPage:
    """职级页帧：只实现 A6-1 选择逻辑用到的属性与方法。"""

    def __init__(self, rank_tier, sub_tier, *, at_highest=False, enemy_rank=50):
        from tasks.weekly import currency_wars as task

        self.page = task.Page.RANK
        self.rank_mode = "normal"
        self.rank_tier = rank_tier
        self.sub_tier = sub_tier
        self.enemy_rank = enemy_rank
        self.at_highest = at_highest

    def find(self, text, area=None):
        from types import SimpleNamespace

        if text == "返回最高职级" and not self.at_highest:
            return SimpleNamespace(point=(0, 0))
        return None


def _rank_war():
    from tasks.weekly import currency_wars as task

    war = task.CurrencyWars.__new__(task.CurrencyWars)
    war.mode = "normal"
    war.bond_rank_ready = False
    return war


def test_select_bond_master_rank_descends_to_a6_1(monkeypatch):
    from tasks.weekly import currency_wars as task

    war = _rank_war()

    def click_to(frame, locate, after, message):
        highest = _FakeRankPage(7, 3, at_highest=True, enemy_rank=60)
        assert after(highest) in (True, False)
        return highest

    def step(frame, point, rank_page):
        if point == task.ui.RANK_STEP_DOWN:
            if frame.sub_tier > 1:
                frame.sub_tier -= 1
            else:
                frame.rank_tier -= 1
                frame.sub_tier = 6
            frame.enemy_rank -= 1
        else:
            assert point == task.ui.RANK_STEP_UP
            if frame.sub_tier < 6:
                frame.sub_tier += 1
            else:
                frame.rank_tier += 1
                frame.sub_tier = 1
            frame.enemy_rank += 1
        return frame

    monkeypatch.setattr(war, "_click_to", click_to)
    monkeypatch.setattr(war, "_bond_rank_step", step)
    frame = war._select_bond_master_rank(_FakeRankPage(7, 3, enemy_rank=60))
    assert frame.rank_tier == bond.MASTER_RANK
    assert frame.sub_tier == 1
    assert war.bond_rank_ready is True


def test_select_bond_master_rank_keeps_highest_when_below_investment_master(monkeypatch):
    war = _rank_war()
    frame = war._select_bond_master_rank(_FakeRankPage(5, 2, at_highest=True, enemy_rank=40))
    assert frame.rank_tier == 5
    assert war.bond_rank_ready is True


def test_bond_rank_step_waits_for_enemy_rank_change(monkeypatch):
    from tasks.weekly import currency_wars as task

    war = _rank_war()
    before = _FakeRankPage(6, 2, at_highest=True, enemy_rank=44)
    after = _FakeRankPage(6, 1, at_highest=True, enemy_rank=43)
    frames = [before, after, after, after, after]
    monkeypatch.setattr(war, "_tap", lambda frame, point, hold=None: None)
    monkeypatch.setattr(war, "_observe", lambda: frames.pop(0) if frames else after)
    updated = war._bond_rank_step(before, 1, lambda f: f.page == task.Page.RANK)
    assert updated is after


def test_bond_chain_begin_turns_bad_config_into_terminal_error(monkeypatch):
    from types import SimpleNamespace

    from tasks.weekly import currency_wars as task

    def get_value(key, default=None):
        if key == "currencywars_bond_chain_capacity":
            return 5
        return default

    monkeypatch.setattr(task, "cfg", SimpleNamespace(get_value=get_value))
    war = _rank_war()
    war.bond_chain = None
    with pytest.raises(task.CurrencyWarsUnavailable):
        war._bond_chain_begin()


def test_key_supports_are_always_fielded(data, tmp_path):
    campaign = bond.Campaign(data, bond.Progress(data, str(tmp_path / "bond.json")), trailblazer="星")
    for trait, tasks in data.tasks_by_trait.items():
        target = campaign._build([(trait, list(tasks))], list(tasks), 6)
        if target is None:
            continue
        for capacity in (7, 8, 9):
            lineup = bond.build_lineup(data, target, capacity=capacity)
            if lineup is None:
                continue
            assert set(lineup.key_supports) <= set(lineup.preferences), (trait, capacity)


def test_campaign_stopped_propagates_through_entry_recovery(monkeypatch):
    from tasks.weekly import currency_wars as task

    war = _rank_war()
    war.mode_confirmed = False
    war.result = None
    war._start_match_sent = False
    monkeypatch.setattr(war, "_can_take_over", lambda frame, *, resume: False)
    monkeypatch.setattr(war, "_launch", lambda frame, resume: (_ for _ in ()).throw(bond.CampaignStopped("停止")))
    with pytest.raises(bond.CampaignStopped):
        war._enter_with_recovery(_FakeRankPage(6, 1, at_highest=True), resume=False)


def test_bond_chain_stop_marks_blocked_and_summarizes(data, tmp_path):
    from tasks.weekly import currency_wars as task

    progress = bond.Progress(data, str(tmp_path / "bond.json"))
    campaign = bond.Campaign(data, progress, trailblazer="星")
    war = task.CurrencyWars.__new__(task.CurrencyWars)
    war.bond_chain = campaign
    war.campaign_blocked = False
    war.screenshot = None
    messages = []
    war._notify = lambda message, level, screenshot=None: messages.append(message)
    war._bond_chain_stop("剩余任务需要上阵开拓者（星核猎手）")
    assert war.campaign_blocked is True
    assert messages and "已完成 0/67" in messages[0]
    assert "剩余羁绊" in messages[0]


def test_bond_chain_apply_passes_configured_capacity(monkeypatch, data):
    from types import SimpleNamespace

    from tasks.weekly import currency_wars as task

    captured = {}
    monkeypatch.setattr(task.bond, "build_lineup",
                        lambda d, target, *, capacity=9: captured.setdefault("capacity", capacity) or object())
    monkeypatch.setattr(task.bond, "unlock_specials", lambda target: (lambda: None))
    monkeypatch.setattr(task, "cfg", SimpleNamespace(get_value=lambda key, default=None: default))
    war = task.CurrencyWars.__new__(task.CurrencyWars)
    war.bond_chain = SimpleNamespace(data=data, capacity=8)
    war.bond_target = None
    war.bond_restore_specials = None
    war.equipment_focus = object()
    war.default_strategy = True
    war._inmatch_guide_pending = True
    war.lineup = None
    target = SimpleNamespace(label="测试", describe=lambda data: "测试", specials=(), task_ids=())
    war._bond_chain_apply(target)
    assert captured["capacity"] == 8
    assert war.default_strategy is False
    assert war.equipment_focus is None
    assert war._inmatch_guide_pending is False


def test_rank_names_match_the_ui_module():
    from tasks.weekly import currency_wars_ui as ui

    assert bond.RANK_NAMES == ui.RANK_NAMES
    assert bond.MASTER_RANK == ui.RANK_NAMES.index("投资大师")


def test_config_example_registers_bond_chain_keys():
    from ruamel.yaml import YAML

    with open("assets/config/config.example.yaml", encoding="utf-8") as file:
        config = YAML(typ="safe").load(file)
    assert config["currencywars_bond_chain_enable"] is False
    assert config["currencywars_bond_chain_capacity"] == 9
    assert config["currencywars_bond_chain_max_attempts"] == 3
    assert config["currencywars_bond_chain_allow_special"] is True
    assert config["currencywars_bond_chain_trailblazer_name"] == ""
