import argparse
import json
import os
from pathlib import Path
from typing import Any, Iterator

CHILDREN_LIMIT = 100
Block = dict[str, Any]


def _batches(blocks: list[Block]) -> Iterator[list[Block]]:
    for start in range(0, len(blocks), CHILDREN_LIMIT):
        end = start + CHILDREN_LIMIT
        yield blocks[start:end]


def _children(block: Block) -> list[Block]:
    return block[block["type"]].get("children", [])


def _prepare(
    blocks: list[Block],
) -> tuple[list[Block], dict[int, list[Block]]]:
    payload = []
    deferred = {}
    for index, block in enumerate(blocks):
        children = _children(block)
        if len(children) > CHILDREN_LIMIT or any(map(_children, children)):
            block_type = block["type"]
            content = block[block_type].copy()
            del content["children"]
            block = {**block, block_type: content}
            deferred[index] = children
        payload.append(block)
    return payload, deferred


def _append_children(
    notion: Any, block_id: str, children: list[Block]
) -> None:
    for batch in _batches(children):
        payload, deferred = _prepare(batch)
        result = notion.blocks.children.append(
            block_id=block_id, children=payload
        )
        for index, descendants in deferred.items():
            _append_children(
                notion, result["results"][index]["id"], descendants
            )


def upload(
    notion: Any, parent_page_id: str, title: str, contents: list[Block]
) -> Iterator[tuple[str, str]]:
    batches = _batches(contents) if contents else iter([[]])
    for index, batch in enumerate(batches, start=1):
        page_title = (
            f"{title}-{index}" if len(contents) > CHILDREN_LIMIT else title
        )
        payload, deferred = _prepare(batch)
        page = notion.pages.create(
            parent={"type": "page_id", "page_id": parent_page_id},
            properties={
                "title": {"title": [{"text": {"content": page_title}}]}
            },
            children=payload,
        )
        page_id = page["id"]
        if deferred:
            offset = 0
            pagination: dict[str, Any] = {}
            while deferred:
                result = notion.blocks.children.list(
                    block_id=page_id, page_size=CHILDREN_LIMIT, **pagination
                )
                for position, block in enumerate(result["results"], offset):
                    if position in deferred:
                        _append_children(
                            notion, block["id"], deferred.pop(position)
                        )
                offset += len(result["results"])
                if not result["has_more"]:
                    break
                pagination["start_cursor"] = result["next_cursor"]
            if deferred:
                raise ValueError(f"Could not find created blocks on {page_id}")
        yield page_title, page_id


def main() -> None:
    from notion_client import Client  # type: ignore[import-not-found]

    parser = argparse.ArgumentParser(description="Upload to Notion")
    parser.add_argument(
        "-f", "--file", help="JSON File to upload", required=True, type=Path
    )
    parser.add_argument(
        "-p",
        "--parent_page_id",
        help="Parent page ID (integration connected)",
        required=True,
    )
    parser.add_argument(
        "-t", "--title", help="Title of the new page", required=True
    )
    args = parser.parse_args()

    with args.file.open("r", encoding="utf-8") as f:
        contents = json.load(f)

    notion = Client(auth=os.environ["NOTION_TOKEN"])
    for title, page_id in upload(
        notion, args.parent_page_id, args.title, contents
    ):
        print(f"Created {title}: https://notion.so/{page_id.replace('-', '')}")


if __name__ == "__main__":
    main()
