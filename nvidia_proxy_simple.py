#!/usr/bin/env python3
"""
NVIDIA API 格式转换代理（简化版，仅使用标准库）
将 Claude API 格式转换为 OpenAI 格式，用于 Claude Code / CC Switch
支持流式和非流式请求
"""

from http.server import HTTPServer, BaseHTTPRequestHandler
import json
import urllib.request
import urllib.error
import urllib.parse
import http.client
import ssl
import time
import traceback

# NVIDIA API 配置
NVIDIA_API_KEY = "your-nvidia-api-key"
NVIDIA_API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"

# 模型映射：Claude 模型名 -> NVIDIA 模型名
MODEL_MAPPING = {
    "claude-3-5-sonnet-20241022": "qwen/qwen3.5-397b-a17b",
    "claude-3-5-haiku-20241022": "google/gemma-3n-e2b-it",
    "claude-haiku-4-5-20251001": "deepseek-ai/deepseek-r1-distill-qwen-14b",
    "claude-sonnet-4-20250514": "deepseek-ai/deepseek-v3.1-terminus",
    "claude-sonnet-4-5-20250514": "minimaxai/minimax-m2.5",
    "claude-opus-4-6": "z-ai/glm5",
    "claude-sonnet-4-6": "moonshotai/kimi-k2.5",
    "default": "moonshotai/kimi-k2.5"
}


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        # 去掉查询参数再匹配路径
        path = self.path.split('?')[0]
        print(f"[DEBUG] POST {self.path}")
        if path == '/v1/messages/count_tokens':
            self.handle_count_tokens()
        elif path == '/v1/messages':
            self.handle_messages()
        else:
            print(f"[DEBUG] 未知 POST 路径: {self.path}")
            self.send_error(404)

    def do_GET(self):
        path = self.path.split('?')[0]
        print(f"[DEBUG] GET {self.path}")
        if path == '/health':
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ok"}).encode())
        else:
            print(f"[DEBUG] 未知 GET 路径: {self.path}")
            self.send_error(404)

    def do_OPTIONS(self):
        print(f"[DEBUG] OPTIONS {self.path}")
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'POST, GET, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', '*')
        self.end_headers()

    def handle_messages(self):
        try:
            content_length = int(self.headers['Content-Length'])
            body = self.rfile.read(content_length)
            claude_request = json.loads(body.decode('utf-8'))

            print(f"\n{'='*60}")
            print(f"收到 Claude 请求: {claude_request.get('model', 'unknown')}")

            stream = claude_request.get("stream", False)

            if stream:
                self.handle_messages_stream(claude_request)
            else:
                self.handle_messages_non_stream(claude_request)

        except Exception as e:
            print(f"✗ 错误: {str(e)}")
            traceback.print_exc()
            try:
                self.send_response(500)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                error_response = {
                    "type": "error",
                    "error": {"type": "api_error", "message": str(e)}
                }
                self.wfile.write(json.dumps(error_response).encode('utf-8'))
            except Exception:
                pass

    def handle_count_tokens(self):
        """处理 token 计数请求（估算）"""
        try:
            content_length = int(self.headers['Content-Length'])
            body = self.rfile.read(content_length)
            claude_request = json.loads(body.decode('utf-8'))

            # 估算 token 数：取所有文本内容的字节数，粗略按 3 字节/token 估算
            total_chars = 0

            # 计算 system
            system = claude_request.get("system", "")
            if isinstance(system, list):
                for item in system:
                    total_chars += len(item.get("text", ""))
            elif isinstance(system, str):
                total_chars += len(system)

            # 计算 messages
            for msg in claude_request.get("messages", []):
                content = msg.get("content", "")
                if isinstance(content, list):
                    for item in content:
                        total_chars += len(item.get("text", ""))
                elif isinstance(content, str):
                    total_chars += len(content)

            estimated_tokens = max(1, total_chars // 3)
            print(f"[count_tokens] 估算 {estimated_tokens} tokens ({total_chars} 字符)")

            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"input_tokens": estimated_tokens}).encode('utf-8'))

        except Exception as e:
            print(f"[count_tokens] ✗ 错误: {str(e)}")
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"input_tokens": 100}).encode('utf-8'))

    def handle_messages_non_stream(self, claude_request):
        """处理非流式请求"""
        openai_request = self.convert_claude_to_openai(claude_request)
        print(f"转换为 NVIDIA 模型: {openai_request['model']}")

        req = urllib.request.Request(
            NVIDIA_API_URL,
            data=json.dumps(openai_request).encode('utf-8'),
            headers={
                'Authorization': f'Bearer {NVIDIA_API_KEY}',
                'Content-Type': 'application/json'
            }
        )

        start_time = time.time()
        with urllib.request.urlopen(req, timeout=120) as response:
            elapsed_time = time.time() - start_time
            openai_response = json.loads(response.read().decode('utf-8'))

        print(f"NVIDIA API 响应: {response.status} ({elapsed_time:.2f}秒)")

        claude_response = self.convert_openai_to_claude(openai_response, claude_request.get("model", ""))
        print(f"✓ 成功转换为 Claude 格式")
        print(f"{'='*60}\n")

        self.send_response(200)
        self.send_header('Content-type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(claude_response).encode('utf-8'))

    def handle_messages_stream(self, claude_request):
        """处理流式请求（SSE）"""
        openai_request = self.convert_claude_to_openai(claude_request)
        openai_request['stream'] = True
        openai_request['stream_options'] = {"include_usage": True}

        claude_model = claude_request.get("model", "unknown")
        print(f"[流式] 转换为 NVIDIA 模型: {openai_request['model']}")

        # 设置 SSE 响应头
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Connection', 'keep-alive')
        self.end_headers()

        msg_id = f"msg_proxy_{int(time.time())}"

        # 发送 message_start
        self.write_sse("message_start", {
            "type": "message_start",
            "message": {
                "id": msg_id,
                "type": "message",
                "role": "assistant",
                "content": [],
                "model": claude_model,
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 0, "output_tokens": 0}
            }
        })

        # 发送 content_block_start
        self.write_sse("content_block_start", {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": ""}
        })

        # 发送 ping
        self.write_sse("ping", {"type": "ping"})

        # 连接 NVIDIA API
        url_parts = urllib.parse.urlparse(NVIDIA_API_URL)

        if url_parts.scheme == 'https':
            context = ssl.create_default_context()
            conn = http.client.HTTPSConnection(
                url_parts.hostname,
                url_parts.port or 443,
                context=context,
                timeout=120
            )
        else:
            conn = http.client.HTTPConnection(
                url_parts.hostname,
                url_parts.port or 80,
                timeout=120
            )

        headers = {
            'Authorization': f'Bearer {NVIDIA_API_KEY}',
            'Content-Type': 'application/json',
            'Accept': 'text/event-stream'
        }

        start_time = time.time()
        conn.request('POST', url_parts.path, json.dumps(openai_request).encode('utf-8'), headers)
        response = conn.getresponse()

        input_tokens = 0
        output_tokens = 0

        if response.status != 200:
            # NVIDIA API 返回错误，转发错误信息
            error_body = response.read().decode('utf-8')
            print(f"[流式] ✗ NVIDIA API 错误: {response.status} {error_body}")
            # 发送错误文本作为内容
            self.write_sse("content_block_delta", {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": f"[代理错误] NVIDIA API 返回 {response.status}: {error_body}"}
            })
        else:

            while True:
                line = response.readline()
                if not line:
                    break
                line = line.decode('utf-8').strip()

                if not line.startswith('data: '):
                    continue

                data = line[6:]
                if data == '[DONE]':
                    break

                try:
                    chunk_data = json.loads(data)
                    choices = chunk_data.get('choices', [])

                    if choices:
                        choice = choices[0]
                        delta = choice.get('delta', {})
                        content = delta.get('content', '')

                        if content:
                            self.write_sse("content_block_delta", {
                                "type": "content_block_delta",
                                "index": 0,
                                "delta": {"type": "text_delta", "text": content}
                            })

                    # 获取 usage 信息
                    usage = chunk_data.get('usage')
                    if usage:
                        input_tokens = usage.get('prompt_tokens', input_tokens)
                        output_tokens = usage.get('completion_tokens', output_tokens)

                except json.JSONDecodeError:
                    continue

        conn.close()
        elapsed_time = time.time() - start_time

        # 发送 content_block_stop
        self.write_sse("content_block_stop", {
            "type": "content_block_stop",
            "index": 0
        })

        # 发送 message_delta
        self.write_sse("message_delta", {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": output_tokens}
        })

        # 发送 message_stop
        self.write_sse("message_stop", {"type": "message_stop"})

        print(f"[流式] ✓ 完成 ({elapsed_time:.2f}秒)")
        print(f"{'='*60}\n")

    def write_sse(self, event, data):
        """写入一个 SSE 事件"""
        output = f"event: {event}\ndata: {json.dumps(data)}\n\n"
        self.wfile.write(output.encode('utf-8'))
        self.wfile.flush()
        # 调试：显示发送的事件
        if event == "content_block_delta":
            text = data.get("delta", {}).get("text", "")
            print(f"  [SSE] delta: {text[:50]}{'...' if len(text) > 50 else ''}")
        else:
            print(f"  [SSE] {event}")

    def convert_claude_to_openai(self, claude_request):
        """将 Claude API 请求转换为 OpenAI 格式"""
        claude_model = claude_request.get("model", "default")
        nvidia_model = MODEL_MAPPING.get(claude_model, MODEL_MAPPING["default"])

        messages = []

        # 处理 system 参数（支持字符串和列表格式）
        system = claude_request.get("system")
        if system:
            if isinstance(system, list):
                text_parts = [item.get("text", "") for item in system if item.get("type") == "text"]
                system_text = "\n".join(text_parts)
            else:
                system_text = system
            if system_text:
                messages.append({
                    "role": "system",
                    "content": system_text
                })

        # 转换 messages
        for msg in claude_request.get("messages", []):
            content = msg.get("content", "")
            if isinstance(content, list):
                text_parts = [item.get("text", "") for item in content if item.get("type") == "text"]
                content = "\n".join(text_parts)

            messages.append({
                "role": msg.get("role", "user"),
                "content": content
            })

        return {
            "model": nvidia_model,
            "messages": messages,
            "temperature": claude_request.get("temperature", 0.7),
            "max_tokens": claude_request.get("max_tokens", 4096),
        }

    def convert_openai_to_claude(self, openai_response, claude_model=""):
        """将 OpenAI API 响应转换为 Claude 格式"""
        choice = openai_response.get("choices", [{}])[0]
        message = choice.get("message", {})
        content = message.get("content", "")

        return {
            "id": openai_response.get("id", ""),
            "type": "message",
            "role": "assistant",
            "content": [{"type": "text", "text": content}],
            "model": claude_model or openai_response.get("model", ""),
            "stop_reason": "end_turn" if choice.get("finish_reason") == "stop" else choice.get("finish_reason"),
            "stop_sequence": None,
            "usage": {
                "input_tokens": openai_response.get("usage", {}).get("prompt_tokens", 0),
                "output_tokens": openai_response.get("usage", {}).get("completion_tokens", 0)
            }
        }

    def log_message(self, format, *args):
        # 启用默认日志以便调试
        print(f"[HTTP] {self.client_address[0]} - {format % args}")


if __name__ == '__main__':
    PORT = 9001
    print("=" * 60)
    print("NVIDIA API 格式转换代理（支持流式）")
    print("=" * 60)
    print()
    print(f"监听: http://0.0.0.0:{PORT}")
    print()
    print("支持的模型映射:")
    for k, v in MODEL_MAPPING.items():
        if k != "default":
            print(f"  {k} -> {v}")
    print()
    print("Claude Code 配置:")
    print(f"  ANTHROPIC_BASE_URL: http://<ip>:{PORT}")
    print("  ANTHROPIC_AUTH_TOKEN: 任意值")
    print("  ANTHROPIC_MODEL: <上方 Claude 模型名>")
    print()
    print("按 Ctrl+C 停止")
    print("=" * 60)
    print()

    server = HTTPServer(('0.0.0.0', PORT), ProxyHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n代理已停止")
        server.shutdown()
