"""
LLM 服务 - 调用 DeepSeek API 进行对话
"""

import json
import httpx
from flask import current_app


class LLMService:
    """LLM 调用服务"""

    def __init__(self):
        pass

    def _get_api_config(self):
        """获取 API 配置"""
        return {
            "api_key": current_app.config.get("DEEPSEEK_API_KEY", ""),
            "base_url": current_app.config.get(
                "DEEPSEEK_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1/"
            ),
            "model": current_app.config.get("DEEPSEEK_MODEL", "qwen-plus"),
        }

    def build_rag_prompt(self, question, context_chunks, chat_history=None):
        """
        构建 RAG 提示词

        Args:
            question: 用户问题
            context_chunks: 检索到的上下文切片列表
            chat_history: 历史对话记录列表

        Returns:
            list[dict]: 消息列表
        """
        # 拼接上下文
        context = (
            "\n\n---\n\n".join(
                [
                    f"[文档片段 {i + 1}]\n{chunk['content']}"
                    for i, chunk in enumerate(context_chunks)
                ]
            )
            if context_chunks
            else "没有找到相关的知识库文档。"
        )

        system_prompt = f"""你是一个企业知识库智能助手。请**严格且仅根据**以下所提供的知识库片段来回答用户的问题。

==== 知识库内容 ====
{context}
==== 知识库内容结束 ====

回答要求：
1. **绝对忠于原文**：必须并且只能基于上述【知识库内容】进行回答，不要编造，也不要使用你的先验知识回答与内部业务无关的问题。
2. **拒绝回答的底线**：如果知识库片段中**完全没有**提及用户所问的内容，请明确回复：“抱歉，当前的知识库文档中没有关于此问题的相关信息。”，绝对不要试图自己生成答案！！！
3. **精准简洁**：回答要准确、简洁、有条理。
"""

        messages = [{"role": "system", "content": system_prompt}]

        # 添加历史对话
        if chat_history:
            for msg in chat_history[-10:]:  # 最多保留最近 10 条
                messages.append({"role": msg["role"], "content": msg["content"]})

        # 添加当前问题
        messages.append({"role": "user", "content": question})

        return messages

    def chat_stream(self, messages):
        """
        流式调用 DeepSeek API

        Args:
            messages: 消息列表

        Yields:
            str: 流式返回的文本片段
        """
        config = self._get_api_config()
        
        # 处理可能的 base_url 重复拼接问题
        base_url = config['base_url'].rstrip('/')
        if base_url.endswith('/v1'):
            url = f"{base_url}/chat/completions"
        else:
            url = f"{base_url}/v1/chat/completions"

        headers = {
            "Authorization": f"Bearer {config['api_key']}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": config["model"],
            "messages": messages,
            "stream": True,
            "temperature": 0.1,
            "max_tokens": 2048,
        }

        try:
            with httpx.Client(timeout=60.0) as client:
                with client.stream(
                    "POST", url, json=payload, headers=headers
                ) as response:
                    if response.status_code != 200:
                        error_text = response.read().decode("utf-8", errors="ignore")
                        yield f"[API 错误] 状态码: {response.status_code}, 信息: {error_text}"
                        return

                    for line in response.iter_lines():
                        if not line:
                            continue
                        if line.startswith("data: "):
                            data_str = line[6:]
                            if data_str.strip() == "[DONE]":
                                break
                            try:
                                data = json.loads(data_str)
                                delta = data.get("choices", [{}])[0].get("delta", {})
                                content = delta.get("content", "")
                                if content:
                                    yield content
                            except json.JSONDecodeError:
                                continue
        except httpx.TimeoutException:
            yield "[错误] 请求超时，请稍后再试。"
        except httpx.ConnectError:
            yield "[错误] 无法连接到 API 服务器，请检查网络和 API 配置。"
        except Exception as e:
            yield f"[错误] {str(e)}"

    def chat_non_stream(self, messages):
        """
        非流式调用 DeepSeek API

        Args:
            messages: 消息列表

        Returns:
            str: 完整的回答文本
        """
        config = self._get_api_config()
        
        # 处理可能的 base_url 重复拼接问题
        base_url = config['base_url'].rstrip('/')
        if base_url.endswith('/v1'):
            url = f"{base_url}/chat/completions"
        else:
            url = f"{base_url}/v1/chat/completions"

        headers = {
            "Authorization": f"Bearer {config['api_key']}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": config["model"],
            "messages": messages,
            "stream": False,
            "temperature": 0.1,
            "max_tokens": 2048,
        }

        try:
            with httpx.Client(timeout=60.0) as client:
                response = client.post(url, json=payload, headers=headers)
                if response.status_code != 200:
                    return f"[API 错误] 状态码: {response.status_code}"

                data = response.json()
                return (
                    data.get("choices", [{}])[0].get("message", {}).get("content", "")
                )
        except Exception as e:
            return f"[错误] {str(e)}"


# 全局实例
llm_service = LLMService()
