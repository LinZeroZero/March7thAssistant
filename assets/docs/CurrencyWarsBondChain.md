# 货币战争「羁绊链路」全收集（实验）

> 本页是本分支（feat/bond-chain-farmer）新增功能说明，不属于上游三月七小助手官方功能。
> 使用前请先阅读「免责与账号风险」。

## 这是什么

「货币战争·入画奇航」赛季的羁绊链路共有 67 项任务、合计 1340 星琼：
以指定羁绊阵容通关对局后，结算界面的羁绊列表达到任务人数即完成一项（每项 20 星琼 + 200 晋升点）。
其中 23 项是「投资大师及以上职级」且只认标准博弈的大师任务。

本功能把「循环运行」货币战争改造成一个自动收集器：

1. 读取随程序附带的 67 项链路数据（见「数据来源」）；
2. 每局开打前，挑出还没完成、当前职级打得了的羁绊目标，构造一局的目标阵容（Lineup）；
3. 沿用小助手原有的买牌 / 升级 / 布阵 / 装备决策打完整局；
4. 通关后在结算时按本局实际上阵的前台 + 后台角色核对所有未完成任务（不止本局目标），
   自动记录完成项并写进度文件；
5. 没有可执行目标时正常结束循环并汇总；全部 67 项完成时提示「1340 星琼已拿满」。

## 使用步骤

1. 按仓库 README 的「源码运行」安装依赖并以源码启动（本功能不在打包版内）：
   ~~~cmd
   git clone --recurse-submodules https://github.com/LinZeroZero/March7thAssistant
   cd March7thAssistant
   git checkout feat/bond-chain-farmer
   pip install -r requirements.txt
   python -m tools.i18n compile
   python app.py
   ~~~
2. 在「设置 → 任务 → 货币战争」里打开「启用羁绊链路全收集（实验）」。
   同一页顶部的「开拓者名称」建议填写游戏内实际显示名（例如「星」），
   开拓银轨与星核猎手任务需要上阵开拓者；也可单独填 `currencywars_bond_chain_trailblazer_name`。
3. 确保游戏语言为简体中文、分辨率按小助手要求（1920×1080 窗口）。
4. 在任务页「货币战争」卡片上选择「循环运行」。
5. 首次运行建议守一局，确认目标阵容与结算核对符合预期；之后可无人值守。

### 职级要求（大师任务）

- 羁绊模式固定使用标准博弈，并把职级难度顶到已解锁的最高职级；超频博弈不计入链路任务。
- 职级不足「投资大师」时，工具会先完成 44 项普通任务；当只剩 23 项大师任务时，
  会停下并提示「请先用『冲职级』预设提升职级」。用任务页的「冲职级」预设刷到投资大师后，
  再次「循环运行」即可补齐大师任务。
- 职级名与读取方式见 `tasks/weekly/currency_wars_ui.py` 的 `RANK_NAMES` / `rank_tier`。

## 配置项

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `currencywars_bond_chain_enable` | `false` | 总开关；只对「循环运行」生效，日常周积分路径不受影响 |
| `currencywars_bond_chain_capacity` | `9` | 每局最多上阵人数；前台 4 + 后台 5 |
| `currencywars_bond_chain_max_attempts` | `3` | 单个任务失败重试上限，用尽后跳过并在结束时汇总 |
| `currencywars_bond_chain_allow_special` | `true` | 允许为羁绊任务临时购买丹恒·饮月、白厄、星神★阿哈（见下） |
| `currencywars_bond_chain_trailblazer_name` | `""` | 开拓者显示名；留空时沿用 `currencywars_remembrance_trailblazer_name` |

进度文件：`userdata/currency_wars_bond_chain.json`（与账号配置同目录）。
删除该文件即可重新开始收集；文件损坏时会自动重命名为 `.broken` 并重新开始。

## 阵容是怎么来的

目标阵容由 `tasks/weekly/currency_wars_bond.py` 生成，全部字段按现有引擎的约定填写：

- `cores`：从目标羁绊成员里按现有 S2 攻略的主 C 顺序挑一个；
- `front` / `back`：按游戏数据的站位（前台/后台/前后台）分配，前台最多 4、后台最多 5；
- `preferences`：目标羁绊成员 + 至多两名补位（优先带一名生存位），保证引擎只买这些人；
- `stars`：目标成员设为 2 星（千星商会任务设为 3 星且 `three_star_level=8`）；
- `combo` / `combo_goal`：等于目标成员集合与人数，让引擎在凑齐前继续搜牌、凑齐后继续升人口；
- `emblems`：只把目标羁绊的星徽登记为优先项，不依赖星徽凑人数。

两个特殊目标：

- 少女乐队：任务要求「精确激活 4 档」，阵容固定只上 4 名少女乐队成员，补位角色不得带少女乐队羁绊；
- 千星商会：任务统计的是「3 星成员数」（2 个 / 4 个），阵容会让 4 名千星商会成员追 3 星，
  这是全链路最耗金币的三项任务，可能多局才能完成。

### 特殊角色（实验）

云上五骁需要丹恒·饮月、黄金大饭店需要白厄、欢愉需要星神★阿哈，而现有引擎把这三类单位当作
「特殊角色」跳过购买与移动。本功能只在当前这局的目标需要时临时放行对应角色：
`currency_wars_bond.py` 的 `unlock_specials()` 会临时把这些名字从 `strategy.SPECIAL` 移除，
对局结束或异常退出时恢复。如果某个特殊角色的游戏内机制导致卡流程，本局会按普通失败处理并重试，不影响其他目标。

## 结算核对与已知限制

- 核对依据是引擎在最后一次备战页读到的棋盘（`self.last_board`），只统计前台 + 后台角色，
  并按游戏数据里的固有羁绊计数；星徽带来的额外羁绊不计入（宁可在游戏里多算，也不冒领）。
- 若本局胜利但棋盘读取失败，会按「待重试」处理而不是直接记账，避免漏拿星琼。
- 接管/续局（不是本工具点「开始对局」的对局）不记进度。
- 本功能只支持 PC 1080p 简体中文界面（与货币战争任务一致），且会强制禁用「局内自动推荐攻略」，
  否则推荐阵容会覆盖羁绊目标。
- 高难度下羁绊阵容可能打不过：单任务失败 3 次后跳过，结束时汇总剩余任务；可调大重试次数或改天再刷。
- 本功能不读取游戏内「羁绊链路」面板，也不自动领取奖励；完成情况以游戏内面板为准。
- 多账号轮流使用时，进度文件在 userdata 根目录共用；切换账号前请备份或删除 userdata/currency_wars_bond_chain.json，避免把另一个账号的完成度当成自己的。

## 数据来源

羁绊链路任务、阈值与奖励来自 4.7.0 游戏数据（第 2 赛季「入画奇航」）：

- HSR-Game-Tools 的 data/currency-wars/tasks.json、docs/investigations/currency-wars-season-2/tasks.md、
  roles.md、emblems-and-crafts.md（https://github.com/Oereor/HSR-Game-Tools ），
  上游为 DimbreathBot/TurnBasedGameData 提交 25cf028e97b54a640c674bd8ce0c8a4d65805c8d（gameVersion 4.7.0）。
- 交叉核对：biligame 货币战争·入画奇航、角色一览（货币）、
  Fandom Currency Wars: Voyage Into the Canvas/Bonds（均于 2026-12-08 访问）。

生成结果保存在 `assets/config/currency_wars_bonds.json`，文件头 `sources` 字段记录了出处；
任务数 67、星琼 1340 的核算见 `tests/test_tasks/test_currency_wars_bond_chain.py`。

> 参考思路（胡局，不是本工具依赖的路线）：B 站 BV1UyWX6xELA
> 「一把拿到羁绊链路940星琼，两把全部拿满」利用三星翡翠的黑市买星徽、三星阿哈触发羁绊，
> 属于高随机性对局；本工具走确定性阵容路线，胡局中额外激活的羁绊会在结算核对时自动记入。

## 免责与账号风险

本功能依赖屏幕识别与模拟按键操作游戏，属于第三方自动化工具。米哈游《崩坏：星穹铁道》公平游戏宣言
禁止使用脚本等第三方工具，违规可能导致扣除收益乃至封禁账号（参见本仓库
`assets/docs/Android.md` 的同一说明）。请自行评估风险，仅在自己的账号上、了解后果后使用。
