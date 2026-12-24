"""Wires the nodes together. All control flow lives in this file."""

from typing import Literal

from langgraph.graph import END, START, StateGraph

from app import nodes
from app.state import InvoiceState


def route_after_validation(
    state: InvoiceState,
) -> Literal["human_review", "generate_report"]:
    """Routing functions only choose the next node. They never change state."""
    return "human_review" if state["discrepancies"] else "generate_report"


def build_graph():
    builder = StateGraph(InvoiceState)

    builder.add_node("classify", nodes.classify_document)
    builder.add_node("extract", nodes.extract_information)
    builder.add_node("search_database", nodes.search_database)
    builder.add_node("validate", nodes.validate_invoice)
    builder.add_node("human_review", nodes.human_review)
    builder.add_node("generate_report", nodes.generate_report)

    builder.add_edge(START, "classify")
    builder.add_edge("classify", "extract")
    builder.add_edge("extract", "search_database")
    builder.add_edge("search_database", "validate")
    # The Literal return type tells LangGraph the possible destinations.
    builder.add_conditional_edges("validate", route_after_validation)
    builder.add_edge("human_review", "generate_report")
    builder.add_edge("generate_report", END)

    return builder.compile()
