# 框架示例（framework/examples）

这里的示例演示**如何用框架定义并运行自己的业务场景**，而不是只使用内置的
五段式软件开发流水线。每个示例都可以直接运行，也可以复制后改造成自己的流程。

## 示例列表

| 示例 | 场景 | 展示内容 | 运行方式 |
| --- | --- | --- | --- |
| [book-reservation](book-reservation/README.md) | 图书预约服务：从需求到发布 | 自定义 capability、Flow、bindings、Rule Pack、policy、需求/设计/发布工件，本地适配器执行与规则评估 | `python3 framework/examples/book-reservation/run_example.py` |

## 应该先看哪一部分

| 你想了解 | 先读 |
| --- | --- |
| 业务能力如何解耦 | `book-reservation/definitions/capabilities.yaml` |
| Flow DSL 怎么写、节点怎么连 | `book-reservation/definitions/flows/feature-delivery.yaml` |
| 能力如何绑定到 skill / 脚本 / 模型实现 | `book-reservation/definitions/bindings.*.yaml` |
| 制品长什么样、如何被规则校验 | `book-reservation/definitions/rules.yaml`、运行后的 `work/knowledge/` |
| 项目自己的门禁策略 | `book-reservation/definitions/policy.yaml` |
| 适配器的输入/输出协议 | `book-reservation/project/adapters/` 与示例 README |
| 如何接入真实引擎 | [../pipeline/adapters/README.md](../pipeline/adapters/README.md) |

## 从示例到自己的场景

1. **复制**一个示例目录，或新建 `framework/examples/<your-case>/`。
2. **写原始需求**：`project/knowledge/requirements/<REQ>/intake.md`。
3. **定义能力**：在 `definitions/capabilities.yaml` 写能力契约（业务语义，不写实现）。
4. **定义流程**：在 `definitions/flows/*.yaml` 用 `{{capability:id@version}}` 编排节点。
5. **给出绑定**：`bindings.demo.yaml` 用本地 command/script 适配器保证可跑；
   正式环境用 skill/model 绑定 + 引擎（如 DSH）。
6. **定义规则与门禁**：`rules.yaml` 声明验收规则，`policy.yaml` 声明项目门禁。
7. **校验、运行、迭代**：`run_example.py` 会依次做定义校验、执行流程、规则评估。

更细的步骤、演示适配器的边界和常见校验错误见
[book-reservation/README.md](book-reservation/README.md)。

## 与内置流水线的关系

- `framework/pipeline/` 是技能包附带的、面向软件开发的**默认**五段式流水线，
  使用 skill 适配器和 DSH SOP 引擎。
- `framework/examples/` 是**独立**的参考示例，重点演示业务自定义，不依赖
  skill pack 或 DSH 即可本地运行（演示绑定使用 command 适配器）。
- 需要任务、用例、Issue、变更、Trace 等完整控制面实体的走查，见
  [../pipeline/examples/README.md](../pipeline/examples/README.md)。

## 相关文档

- [框架设计](../../docs/closed-loop-framework.md)
- [默认流水线模板](../pipeline/README.md)
- [框架说明](../README.md)
- [DSH 适配器与引擎协议](../pipeline/adapters/README.md)
