"""Try the workflow from the command line.

    python -m app.demo start samples/mismatch.txt
    python -m app.demo review THREAD_ID approve --reviewer Asha --reason "..."
    python -m app.demo review THREAD_ID reject --reviewer Asha
    python -m app.demo continue THREAD_ID      (after a failure)
"""

import argparse
import sys

from app import workflow


def main() -> None:
    args = parse_args()
    with workflow.open_graph() as graph:
        if args.command == "start":
            thread_id = workflow.new_thread_id()
            print(f"thread_id: {thread_id}")
            steps = workflow.start(
                graph, thread_id, args.document, "Should this invoice be approved?"
            )
        elif args.command == "review":
            decision = {
                "decision": args.decision,
                "reviewer": args.reviewer,
                "reason": args.reason,
            }
            steps = workflow.review(graph, args.thread_id, decision)
        else:
            steps = workflow.continue_after_failure(graph, args.thread_id)
        print_steps(steps)


def print_steps(steps) -> None:
    for step in steps:
        for node_name, update in step.items():
            if node_name == "__interrupt__":
                print("\nPAUSED: waiting for a reviewer")
                update = update[0].value
            else:
                print(f"\n[{node_name}]")
            for key, value in update.items():
                print(f"  {key} = {value}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.demo")
    commands = parser.add_subparsers(dest="command", required=True)

    start = commands.add_parser("start")
    start.add_argument("document")

    review = commands.add_parser("review")
    review.add_argument("thread_id")
    review.add_argument("decision", choices=["approve", "reject"])
    review.add_argument("--reviewer", required=True)
    review.add_argument("--reason")

    commands.add_parser("continue").add_argument("thread_id")
    return parser.parse_args()


if __name__ == "__main__":
    try:
        main()
    except workflow.WorkflowError as error:
        sys.exit(str(error))
