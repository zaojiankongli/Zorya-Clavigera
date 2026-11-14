# provider-env 生成器的生成前守卫与原子写 — 2026-11-07

P-388 延后清单 #4 收口（`ocr-review-triage-20261107.md` 留档：
「生成器只跑 duplicate/unknown_groups 两项自检就把错误数据写进两个
checked-in 产物，错误只在后续 pytest 才暴露；尤其 secret 方向——标了
secret 但名字不含 KEY/TOKEN/SECRET/PASSWORD 的键会被**明文写入磁盘**，而
生成器对它保持沉默」＋「write_text 直接覆盖，写一半失败留截断的
.ts/.rs，shell 构建/Tauri 编译以难以溯源的方式失败」）。

## 改动

- `generate_provider_env.py` 增 `_declaration_problems()`：把
  `tests/test_provider_env_schema.py` 门里的声明自检搬到**写入之前**，
  与 pytest 读同一份数据面——
  - 每个键必须是 `SORA_[A-Z0-9_]+`；
  - select 必须有 options 且 default 在 options 内（新装机首显不是空盒）；
  - 标 `secret` 的键必须匹配 `is_provider_secret_name`（明文写入磁盘的那一个
    错误在这里被拒绝，一个字节都不写）；
  - 反方向：名字规则会加密却没标 `secret` 的键（白名单除外）。
- `DECLARED_ENCRYPTED_BUT_NOT_SECRET` 从测试文件**上移到
  `sora.provider_env.py`**（单源）：生成器守卫与 pytest 门读同一份，
  两处字面量漂移的可能性从源头消失。
- `_atomic_write()`：先写 `.tmp` 再 `replace`——写一半失败（磁盘满、
  进程被杀）不留截断的 checked-in 源码。
- `tests/test_provider_env_schema.py` 两条负对照：
  - **明文 secret**：毒化声明（`SORA_PLAINTEXT_VOLUME` 标 secret 但名字
    不含凭据子串）→ `main()` 返回 1 且**两个产物都不存在**（守卫失效时
    错误数据会照常写出并印 PROVIDER_ENV_GEN_OK）；
  - **原子写**：把 `write_text` 换成中途抛 OSError → 前一份文件原样保留、
    不留 `.tmp` 残骸。

## Verification（真实跑过的命令与读数）

- `uv run python scripts/generate_provider_env.py` → PROVIDER_ENV_GEN_OK
  （48 keys / 6 groups）；重跑后 `git diff` 两个产物**零漂移**（逐字节一致）。
- `test_provider_env_schema.py` → **27 passed**（含两条新负对照）；
  `test_provider_env_file.py` → 9 passed。
- `shell_build.py` → SHELL_BUILD_OK；ruff 全范围 → All checks passed。

## 诚实清单（未做项）

- 生成前守卫覆盖的是**声明面自检**能表达的四条；`visible_when` 的
  条件检查（引用已声明字段、值可产生、无环）仍在 pytest 门里——它们
  需要跨字段关系，守卫只做单字段可判的部分。
- 原子替换在 Windows 上语义是 `os.replace`（同卷原子）；跨卷目标不适用，
  但两个产物与临时文件同目录，不涉及。
