"""Run one document and print what each node changed.

    python -m app.demo samples/mismatch.txt
"""

import sys

from app.graph import build_graph


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: python -m app.demo <document>")

    inputs = {
        "document_path": sys.argv[1],
        "user_request": "Verify this invoice and tell me whether to approve it.",
    }
    # stream_mode="updates" yields exactly what each node returned.
    for step in build_graph().stream(inputs, stream_mode="updates"):
        for node_name, update in step.items():
            print(f"\n[{node_name}]")
            for key, value in update.items():
                print(f"  {key} = {value}")


if __name__ == "__main__":
    main()
