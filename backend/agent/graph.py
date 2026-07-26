"""The MVP LangGraph graph:

    Input Guardrail -> Deterministic Router -> Tool Execution
      -> Response Synthesis -> Output Guardrail (Trace and Evaluation) -> Final Response

One agent, one linear path (Tool Execution may make more than one tool
call in a single pass, but never spawns a second agent or sub-graph). No
autonomous execution -- the graph only ever runs in response to a
user-initiated turn (see agent/service.py). If the Input Guardrail blocks
the turn, every downstream node is skipped and the graph goes straight to
Final Response with the block reason as the answer.
"""
from langgraph.graph import END, START, StateGraph

from agent.nodes import entry, evaluation, final_response, router, synthesis, tool_execution
from agent.state import AgentState


def _entry_node(state):
    return entry.run(state)


def _router_node(state):
    return router.run(state)


def _tool_execution_node(state):
    return tool_execution.run(state)


def _make_synthesis_node(provider):
    def _node(state):
        return synthesis.run(state, provider=provider)
    return _node


def _evaluation_node(state):
    return evaluation.run(state)


def _after_entry(state):
    return "blocked" if state.get("blocked") else "continue"


def build_graph(provider=None):
    graph = StateGraph(AgentState)

    graph.add_node("entry", _entry_node)
    graph.add_node("router", _router_node)
    graph.add_node("tool_execution", _tool_execution_node)
    graph.add_node("synthesis", _make_synthesis_node(provider))
    graph.add_node("evaluation", _evaluation_node)

    graph.add_edge(START, "entry")
    graph.add_conditional_edges("entry", _after_entry, {"blocked": END, "continue": "router"})
    graph.add_edge("router", "tool_execution")
    graph.add_edge("tool_execution", "synthesis")
    graph.add_edge("synthesis", "evaluation")
    graph.add_edge("evaluation", END)

    return graph.compile()


def run_turn(state, provider=None):
    """Runs the compiled graph once. Returns (response, final_state):
    `response` is the compact Final Response shape (agent/nodes/final_response.py)
    safe to return to a caller/frontend; `final_state` is the full internal
    state (including raw tool results) so agent/service.py can extract
    identifiers for AgentSessions bookkeeping without persisting the raw
    payload itself.
    """
    compiled = build_graph(provider=provider)
    final_state = compiled.invoke(state)
    return final_response.run(final_state), final_state
