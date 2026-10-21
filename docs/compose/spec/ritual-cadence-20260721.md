---
feature: ritual-cadence
status: 已实现并真机复测（P-83）
updated: 2026-07-21
---

# P-83：两个仪式要分得清

## 1. 缺的是什么

卡上列着「你们定过的仪式」 ✓。P-82 之后那一行写的是**当地的时间** ✓（日期 + 几点 ✓），**但没写它
多久来一次** ✓——于是「每天早安」与「每周复盘」**在卡上长得一模一样** ✓。

## 2. 这一片做了什么

把**多久来一次**也写在那一行上 ✓（每天 ✓ / 每周 ✓）。

## 3. 门禁

- `tests/test_ritual_cadence.py`：**1 项** ✓（**多久来一次写在卡上** ✓、用的是**人自己的词** ✓）。
- 真浏览器 inner-space **31 步** ✓；壳的构建 **SHELL_BUILD_OK** ✓；ruff 全范围 **All checks passed** ✓。
- 全量 pytest：**见 §3 末尾的读数**。

## 4. 边界（这一片**没有**证明的）

- **只是把已有的那件事显示出来** ✓：那个周期**本来就是**存着的 ✓（`schedule_hint` ✓），**没有新数据** ✓。
- **两个词**而已 ✓：**每天** ✓ 与 **每周** ✓——**别的周期**（比如「每月」✓）**现在会落回「每天」** ✗
  （**说错比不说的好** ✗，但**那是谎** ✗）——**这一片没解决** ✗。

## 5. 来源

- 界面：shell/src/components/RitualsCard.vue（`cadence` ✓）
- 承接：docs/compose/spec/ritual-local-time-20260721.md（P-82：当地的时间 ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-83
