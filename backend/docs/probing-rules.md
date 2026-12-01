# 偏档探样与派单规则（交接口径 → 实现映射）

本文件把班次交接的中文规则逐句映射到 `src/domain/probing.py`，测试见
`tests/test_probing.py`。该模块为纯标准库状态机，不做 I/O，与
`src/domain/algorithm.py` 的纯函数风格一致；堆叠模型逐档估计的结果由
调用方填入 `Sample.estimates`。

## 规则逐条映射

| # | 交接口径 | 实现位置 | 说明 |
|---|---|---|---|
| 1 | 同班样片的吸液仪零偏相同 | `assert_same_shift_offset` | 不同 `BiasShift.zero_offset` 抛 `zero_offset_mismatch`。 |
| 2 | 用获批堆叠模型按班前列偏档逐档估孔隙率 | `Sample.estimates`（偏档编号 → 估计） | 估计由获批的堆叠模型产出，本模块只消费逐档结果。 |
| 3 | 各档分流一致才发常规单 | `split_is_consistent` + `BiasShift.dispatch_cycle` | 每样品在全部余档下分流（`assign_lane`，阈值 `PRIORITY_POROSITY=28`，与 `algorithm.PRIORITY_POROSITY` 对齐）相同才逐样品发 `routine` 单。 |
| 4 | 有分歧按班定误差限，挑最坏也能排除最多偏档的干样探档 | `prediction_groups` + `choose_probe` + `dispatch_cycle` | 误差限内不可区分的偏档聚组；选“最坏情况下最大不可区分组最小”的干样，发单张 `dry_probe` 单。并列按样品次序。 |
| 5 | 饱水实测按同一误差限共同筛档 | `surviving_levels`（`record_saturated` 与 `return_order` 共用） | `|实测-预测| <= tolerance` 的档保留，其余写入 `eliminations`；边界含等号。 |
| 6 | 回单与入槽并发，按确认先后判 | `mark_slotted` / `return_order` 的状态校验 | 用单调序号 `slotted_seq`、`returned_seq` 记录确认先后；回单后再入槽抛 `slot_conflict`，重复入槽同样拒绝。 |
| 7 | 已入槽的照原单做完，实测仍参与筛档 | `return_order` 的 SLOTTED 分支、`record_saturated` | 已入槽单按派单时快照 `bias_levels` 结案为 `completed`，不重排；筛档结果照样写入全班 `eliminations`。 |
| 8 | 未入槽的按余档重排，无档就撤单 | `_replan_unslotted` | 原单标 `superseded`，按当前余档重排；余档为空则原单 `cancelled`（`no_remaining_level`）。 |
| 9 | 重试不重复入槽，按单回读派样时的偏档和分流 | `retry_order` | 新单回读原单 `bias_levels` 与 `lane`，保持 `open`，绝不自动入槽；活动单与已入槽完成单拒绝重试。 |

## 边界约定

- 误差限比较含边界：间隙等于 `tolerance` 仍属同一不可区分组；`|差| == tolerance` 的偏档保留。
- 分流阈值含边界：估计 `>= 28` 进 `priority_saturation`，否则 `routine_saturation`。
- 每个样品同时只允许一张活动单（`open`/`slotted`），`dispatch_cycle` 不会对已有活动单的样品重复派单。
- 全部偏档被排除后再派单抛 `no_bias_level`。
- 读数必须为有限数值，否则抛 `invalid_reading`。

## 运行测试

```bash
cd backend
python3 -I -m unittest discover -s tests -t . -v
```

## 与现有 API 的衔接点（尚未接线）

模块当前只落地领域逻辑与测试。接入 HTTP/持久化时建议：

1. 新增迁移保存 `bias_shifts`、`orders`、`eliminations`，入槽/回单在同一事务内按
   状态条件更新（乐观锁），以落实“按确认先后判”。
2. 新增路由：派一轮单、确认入槽、回单、饱水实测、重试；错误码复用 `ProbingError.code`
   经 `errors.Problem` 映射为 409/422。
3. `Sample.estimates` 由获批 run 的发布产物按偏档展开得到，`tolerance` 取自班次配置。
