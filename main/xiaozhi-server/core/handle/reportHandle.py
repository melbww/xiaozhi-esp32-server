"""
工具调用审计日志。

单模块(standalone)部署没有智控台，聊天记录/ASR/TTS 音频不再上报到任何服务端；
唯一保留的是把每一次工具调用和结果写进 server.log，方便回溯"机器人为什么这么说"。
（log-viewer 会把这些行按会话归类。）

需要按会话看完整链路时，直接看同一条连接上的日志：
``[意图]`` / ``[LLM]`` / ``工具调用`` 都带 session 上下文。
"""

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__


def report_tool_call(
    conn: "ConnectionHandler",
    tool_name: str,
    tool_input: dict,
    tool_result: str = None,
    report_tool_call: bool = True,
):
    """记录工具调用（以及可选的结果）

    Args:
        conn: 连接对象
        tool_name: 工具名称
        tool_input: 工具输入参数
        tool_result: 工具执行结果（可选）
        report_tool_call: 是否记录工具调用本身，默认True；只记录结果时设为False
    """
    if conn is None or not getattr(conn, "logger", None):
        return

    try:
        # 构建工具调用内容
        if report_tool_call:
            text = f"{tool_name}({json.dumps(tool_input, ensure_ascii=False)})"
            conn.logger.bind(tag=TAG).info(f"工具调用: {text}")

        # 构建工具结果内容
        if tool_result:
            # 长结果截断，避免一行日志过长
            display = str(tool_result)
            if len(display) > 500:
                display = display[:500] + "...(truncated)"
            conn.logger.bind(tag=TAG).info(f"工具结果: {tool_name} -> {display}")
    except Exception as e:
        conn.logger.bind(tag=TAG).error(f"记录工具调用失败: {e}")
