# NVIDIA API 格式转换代理

> **本项目基于 [nvidia-api-proxy](https://github.com/lemoncn/nvidia-api-proxy) 二次开发，新增了 SSE 流式支持、Token 计数接口、Claude Code 完整兼容等功能。**

将  OpenAI 格式转换为 Anthropic Claude API 格式，让 Claude Code 等工具可以通过 NVIDIA Build 免费 API 使用各种大模型。

## 特点

- **零依赖**：仅使用 Python 标准库
- **轻量级**：单文件实现
- **流式支持**：支持 SSE 流式响应，兼容 Claude Code 流式输出
- **非流式支持**：同时兼容非流式请求
- **Token 计数**：支持 `/v1/messages/count_tokens` 接口
- **模型映射**：Claude 模型名自动映射到 NVIDIA 模型
- **免费使用**：基于 NVIDIA Build 免费 API

## 快速开始

### 1. 获取 NVIDIA API Key

访问 [NVIDIA Build](https://build.nvidia.com) 注册并获取免费 API Key。

### 2. 配置 API Key

编辑 `nvidia_proxy_simple.py`，修改 `NVIDIA_API_KEY`：

```python
NVIDIA_API_KEY = "你的-NVIDIA-API-Key"
```

### 3. 启动代理

```bash
python nvidia_proxy_simple.py
```

代理将在 `http://0.0.0.0:9001` 启动，输出模型映射表和配置说明。

### 4. 配置 Claude Code

有两种方式将代理接入 Claude Code：

#### 方式一：通过环境变量直接使用

在终端中设置环境变量后启动 Claude Code，适合临时测试：

**PowerShell (Windows)：**

```powershell
$env:ANTHROPIC_BASE_URL = "http://<代理IP>:9001"
$env:ANTHROPIC_AUTH_TOKEN = "test-key"
$env:ANTHROPIC_MODEL = "claude-sonnet-4-5-20250514"
claude
```

**Bash (macOS / Linux)：**

```bash
export ANTHROPIC_BASE_URL="http://<代理IP>:9001"
export ANTHROPIC_AUTH_TOKEN="test-key"
export ANTHROPIC_MODEL="claude-sonnet-4-5-20250514"
claude
```

启动后 Claude Code 界面底部会显示对应的模型标识（如 `Sonnet 4.5`），即表示配置生效。

#### 方式二：通过 auo 管理多配置（推荐）

[auo](https://github.com/millylee/auo) 是 Claude Code 的配置切换工具，可以管理多个 provider 配置并一键切换。

1. 编辑配置文件 `~/.auo/config.json`（Windows 为 `C:\Users\<用户名>\.auo\config.json`），在 `providers` 数组中添加：

```json
{
  "name": "nvidia_glm5",
  "description": "z-ai/glm5",
  "env": {
    "ANTHROPIC_AUTH_TOKEN": "test-key",
    "ANTHROPIC_BASE_URL": "http://<代理IP>:9001",
    "ANTHROPIC_MODEL": "claude-opus-4-6"
  }
}
```

可以为每个 NVIDIA 模型添加一个配置，例如：

```json
{
  "name": "nvidia_kimi-k2.5",
  "description": "moonshotai/kimi-k2.5",
  "env": {
    "ANTHROPIC_AUTH_TOKEN": "test-key",
    "ANTHROPIC_BASE_URL": "http://<代理IP>:9001",
    "ANTHROPIC_MODEL": "claude-sonnet-4-6"
  }
},
{
  "name": "nvidia_minimax-m2.5",
  "description": "minimaxai/minimax-m2.5",
  "env": {
    "ANTHROPIC_AUTH_TOKEN": "test-key",
    "ANTHROPIC_BASE_URL": "http://<代理IP>:9001",
    "ANTHROPIC_MODEL": "claude-sonnet-4-5-20250514"
  }
}
```

2. 使用 auo 切换配置并启动 Claude Code：

```bash
# 查看所有配置
auo --list

# 切换到指定配置（序号）
auo --use 16

# 启动 Claude Code（自动使用当前配置）
auo
```

**注意事项：**

- `ANTHROPIC_BASE_URL` 只填到端口（如 `http://10.1.2.128:9001`），**不要**加 `/v1/messages`，Claude Code 会自动拼接路径
- `ANTHROPIC_MODEL` 必须填 Claude 模型名（见下方映射表左列），代理会自动映射到 NVIDIA 模型
- `ANTHROPIC_AUTH_TOKEN` 填任意值即可，代理不校验
- auo 的 `name` 和 `description` 可自定义，仅用于显示

## 模型映射

| Claude 模型名（填入 ANTHROPIC_MODEL） | NVIDIA 实际模型 |
|---------------------------------------|-----------------|
| `claude-3-5-sonnet-20241022` | `qwen/qwen3.5-397b-a17b` |
| `claude-3-5-haiku-20241022` | `google/gemma-3n-e2b-it` |
| `claude-haiku-4-5-20251001` | `deepseek-ai/deepseek-r1-distill-qwen-14b` |
| `claude-sonnet-4-20250514` | `deepseek-ai/deepseek-v3.1-terminus` |
| `claude-sonnet-4-5-20250514` | `minimaxai/minimax-m2.5` |
| `claude-opus-4-6` | `z-ai/glm5` |
| `claude-sonnet-4-6` | `moonshotai/kimi-k2.5` |

可在 `nvidia_proxy_simple.py` 中修改 `MODEL_MAPPING` 字典自定义映射。

## 测试

运行测试脚本验证代理是否正常工作：

```bash
python test_cc_switch_proxy.py
```

## 工作原理

```
Claude Code / CC Switch (Anthropic API 格式)
    │
    ├── POST /v1/messages/count_tokens  →  估算 token 数并返回
    │
    └── POST /v1/messages
            │
            ├── stream=false: 非流式请求
            │       │
            │       ├── 转换为 OpenAI 格式
            │       ├── 调用 NVIDIA API
            │       └── 转换响应为 Anthropic 格式返回
            │
            └── stream=true: 流式请求 (SSE)
                    │
                    ├── 发送 message_start / content_block_start
                    ├── 连接 NVIDIA API（stream=true）
                    ├── 逐 chunk 转换 OpenAI SSE → Anthropic SSE
                    └── 发送 content_block_stop / message_delta / message_stop
```

### 支持的接口

| 接口 | 方法 | 说明 |
|------|------|------|
| `/v1/messages` | POST | 消息接口（流式 / 非流式） |
| `/v1/messages/count_tokens` | POST | Token 计数（估算） |
| `/health` | GET | 健康检查 |

## 后台运行

### Windows

```powershell
Start-Process python -ArgumentList "nvidia_proxy_simple.py" -WindowStyle Hidden
```

### macOS / Linux

```bash
nohup python3 nvidia_proxy_simple.py > proxy.log 2>&1 &
```

## 常见问题

### Claude Code 提示 "model may not exist"

- 确认 `ANTHROPIC_MODEL` 填的是 Claude 模型名（如 `claude-sonnet-4-5-20250514`），不是 NVIDIA 模型名
- 确认 `ANTHROPIC_BASE_URL` 没有多加 `/v1/messages`
- 确认代理已启动且网络可达

### NVIDIA API 返回 500

部分 NVIDIA 模型可能暂时不可用，尝试切换到其他模型映射。

### 响应速度慢

- NVIDIA 免费 API 有速率限制，高峰期可能较慢
- 尝试切换到更轻量的模型

## 自定义配置

### 修改端口

编辑 `nvidia_proxy_simple.py` 底部：

```python
PORT = 9001  # 改为其他端口
```

### 添加模型映射

```python
MODEL_MAPPING = {
    "claude-sonnet-4-5-20250514": "你想用的/nvidia-模型名",
    # ...
}
```

查看所有可用 NVIDIA 模型：

```bash
curl https://integrate.api.nvidia.com/v1/models -H "Authorization: Bearer YOUR_API_KEY"
```

## 许可证

MIT License

## 致谢

本项目基于 [nvidia-api-proxy](https://github.com/lemoncn/nvidia-api-proxy) 二次开发。
