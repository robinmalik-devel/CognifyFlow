"""Wires the nodes together. All control flow lives in this file."""

from typing import Literal

import psycopg
from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from app import nodes
from app.state import InvoiceState

MAX_EXTRACTION_ATTEMPTS = 2


def route_after_classification(
    state: InvoiceState,
) -> Literal["extract", "human_review"]:
    return "extract" if state["document_type"] == "invoice" else "human_review"


def route_after_extraction(
    state: InvoiceState,
) -> Literal["extract", "search_database"]:
    """Loop back while there are problems, but never forever."""
    can_retry = state["extraction_attempts"] < MAX_EXTRACTION_ATTEMPTS
    if state["extraction_errors"] and can_retry:
        return "extract"
    return "search_database"


def route_after_validation(
    state: InvoiceState,
) -> Literal["human_review", "generate_report"]:
    """Routing functions only choose the next node. They never change state."""
    return "human_review" if state["discrepancies"] else "generate_report"


def build_graph(checkpointer=None):
    """The checkpointer stores state between steps. Pausing requires one."""
    builder = StateGraph(InvoiceState)

    builder.add_node("classify", nodes.classify_document)
    builder.add_node("extract", nodes.extract_information)
    builder.add_node(
        "search_database",
        nodes.search_database,
        # Only connection-type failures. A bug in our SQL would fail every time.
        retry_policy=RetryPolicy(max_attempts=3, retry_on=psycopg.OperationalError),
    )
    builder.add_node("validate", nodes.validate_invoice)
    builder.add_node("human_review", nodes.human_review)
    builder.add_node("generate_report", nodes.generate_report)

    builder.add_edge(START, "classify")
    # Each routing function's Literal return type tells LangGraph the possible
    # destinations.
    builder.add_conditional_edges("classify", route_after_classification)
    builder.add_conditional_edges("extract", route_after_extraction)
    builder.add_edge("search_database", "validate")
    builder.add_conditional_edges("validate", route_after_validation)
    builder.add_edge("human_review", "generate_report")
    builder.add_edge("generate_report", END)

    return builder.compile(checkpointer=checkpointer)
