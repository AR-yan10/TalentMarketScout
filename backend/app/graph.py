from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.preferences import preference_store
from app.nodes import (
    analyze_node,
    analyze_batch_node,
    broaden_search_node,
    clarify_node,
    fetch_jobs_node,
    generate_brief_node,
    intake_node,
    route_after_clarify,
    route_after_analyze,
    route_after_fetch,
    route_after_intake,
    search_plan_node,
)
from app.state import AgentState

builder = StateGraph(AgentState)

builder.add_node("intake", intake_node)
builder.add_node("clarify", clarify_node)
builder.add_node("plan", search_plan_node)
builder.add_node("fetch", fetch_jobs_node)
builder.add_node("broaden", broaden_search_node)
builder.add_node("analyze", analyze_node)
builder.add_node("analyze_batch", analyze_batch_node)
builder.add_node("brief", generate_brief_node)

builder.add_edge(START, "intake")
builder.add_conditional_edges(
    "intake",
    route_after_intake,
    {"clarify": "clarify", "plan": "plan"},
)
builder.add_conditional_edges(
    "clarify",
    route_after_clarify,
    {"clarify": "clarify", "plan": "plan"},
)
builder.add_edge("plan", "fetch")
builder.add_conditional_edges(
    "fetch",
    route_after_fetch,
    {"broaden": "broaden", "analyze": "analyze"},
)
builder.add_edge("broaden", "fetch")
builder.add_conditional_edges(
    "analyze",
    route_after_analyze,
    {"brief": "brief"},
)
builder.add_edge("analyze_batch", "brief")
builder.add_edge("brief", END)

memory = MemorySaver()
graph = builder.compile(checkpointer=memory, store=preference_store)
