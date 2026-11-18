# 当前规格目录

本目录是当前产品和技术契约的集合，各文件互相引用、构成一份整体契约。

## 权威层级

1. [产品规格 v2](desktop-companion-revival.md)：用户能体验到的行为与边界。
2. [架构与技术选型 v2](companion-architecture-v2.md)：系统边界、默认技术、包、进程和扩展契约。
3. [实施与分发计划 v2](sora-overall-plan.md)：阶段顺序、交付物和验收门槛。
4. [记忆架构 v2](memory-architecture-v2.md)：当前记忆系统实现，默认 independent provider；旧版 [v1](memory-architecture-v1.md) 只保留追溯价值。
5. 其它 `*-v1.md`：对应领域的详细设计，不能推翻前三者。
5. [技术验证记录](stack-verification-20260916.md)：只证明实际探针覆盖的部分。

## 重要约束

- SQLite 是当前单机产品的事实库，不因为接入向量库或 MinIO 而迁移角色状态。
- sqlite-vec 是可选本地向量能力；Milvus 保留为同一 `VectorIndex` 契约的远端扩展。
- MinIO/S3 只通过 `ObjectStore` 接入，首版默认使用本地对象目录；它不替代 SQLite 事件和同步设计。
- MiMo TTS 只有用户选择并配置 Key 后才连接；Omni 没有默认 Provider，必须用户自行配置。
- 模型、语音、Embedding、Vision、Omni 的消息都经过 Core，不能绕过记忆、关系、权限和取消机制。
- 历史文件只保留追溯价值，不再作为当前事实来源。

## 当前路线

从 [M0](sora-overall-plan.md) 开始。M0 完成前不把 Milvus、MinIO、多设备、手机或 Omni 当作基础安装依赖。
