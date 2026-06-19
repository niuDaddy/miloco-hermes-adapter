# Miloco 2.0 ↔ Hermes Agent Adapter

一个独立的 webhook 协议适配层，让 [Xiaomi Miloco 2.0](https://github.com/XiaoMi/xiaomi-miloco) 可以直接对接 [Nous Hermes Agent](https://github.com/NousResearch/hermes-agent)，无需运行 OpenClaw。

## ✨ 核心特性

- **零侵入**：不修改 Miloco 源码，纯配置接入
- **隔离部署**：独立端口运行，不影响线上环境
- **完整协议兼容**：实现 Miloco agent webhook 完整协议
- **幂等性保证**：基于 `idempotencyKey` 去重，防止重复执行
- **可观测性**：支持 `get_trace` 状态轮询和元数据上报

## 📋 协议实现

| Action | 实现状态 | 说明 |
|--------|----------|------|
| `action="agent"` | ✅ 完成 | 触发 agent isolated turn，同步等待结果 |
| `action="get_trace"` | ✅ 完成 | 轮询 turn 元数据（LLM 调用、工具调用、耗时等） |

### Webhook 响应格式

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "runId": "uuid-string",
    "status": "ok | error | timeout"
  }
}
```

- `code == 0` 表示成功
- `status` 枚举：`ok` / `error` / `timeout`

### Trace 状态机

```
unknown → in_progress → done
```

## 🚀 快速开始

### 1. 配置 Miloco 2.0 指向适配层

通过环境变量配置 Miloco 后端：

```bash
export MILOCO_AGENT__WEBHOOK_URL="http://127.0.0.1:18101/webhook"
export MILOCO_AGENT__AUTH_BEARER="your-secret-token"
```

### 2. 启动适配层

```bash
python3 miloco_hermes_adapter.py
```

### 3. 验证

```bash
# 健康检查
curl http://127.0.0.1:18101/health

# 测试 action=agent
curl -X POST http://127.0.0.1:18101/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "action": "agent",
    "payload": {
      "message": "Test prompt",
      "sessionKey": "session-001",
      "traceId": "trace-001",
      "idempotencyKey": "trace-001",
      "timeoutMs": 30000
    }
  }'
```

## 🏗️ 架构

```
Miloco 2.0 Backend (感知/设备/规则)
       │ HTTP POST {action, payload}
       ↓
miloco-hermes-adapter (:18101)
       │ 协议转换 / 幂等去重 / Trace 缓存
       ↓
Hermes Agent
       │ 工具调用 / MCP 集成
       ↓
设备控制 / 主动智能 / 通知
```

## 🔗 相关链接

- 相关 Issue: [XiaoMi/xiaomi-miloco#274](https://github.com/XiaoMi/xiaomi-miloco/issues/274)
- [Miloco 2.0 官方仓库](https://github.com/XiaoMi/xiaomi-miloco)
- [Hermes Agent 官方仓库](https://github.com/NousResearch/hermes-agent)

## 📄 License

MIT
