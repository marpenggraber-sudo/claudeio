"""对话状态图构建（LangGraph）。

流程与原 ChatOrchestratorService.chat 的 7 步对应：
  prepare（存用户消息+读历史） → classify（意图分类+条件RAG）
  → 按意图条件边分发到 8 类 handler → save_reply（存助手消息） → END
"""
from __future__ import annotations

from langgraph.graph import END, StateGraph

from app.graph import intents, nodes
from app.graph.state import ChatState

_HANDLER_NODES = (
    "llm_direct", "search", "play_by_index", "play_by_keyword",
    "music_memory", "logout", "switch_account", "player_control",
)


def build_chat_graph():
    graph = StateGraph(ChatState)

    graph.add_node("prepare", nodes.prepare)
    graph.add_node("classify", nodes.classify_node)
    graph.add_node("llm_direct", nodes.llm_direct)
    graph.add_node("search", nodes.search)
    graph.add_node("play_by_index", nodes.play_by_index)
    graph.add_node("play_by_keyword", nodes.play_by_keyword)
    graph.add_node("music_memory", nodes.music_memory)
    graph.add_node("logout", nodes.logout)
    graph.add_node("switch_account", nodes.switch_account)
    graph.add_node("player_control", nodes.player_control)
    graph.add_node("save_reply", nodes.save_reply)

    graph.set_entry_point("prepare")
    graph.add_edge("prepare", "classify")
    graph.add_conditional_edges("classify", nodes.route_intent)

    for node_name in _HANDLER_NODES:
        graph.add_edge(node_name, "save_reply")
    graph.add_edge("save_reply", END)

    return graph.compile()
