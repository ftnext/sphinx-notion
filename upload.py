# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "notion-client",
# ]
# ///

import argparse
import json
import os
from pathlib import Path

CHILDREN_LIMIT = 100


def batches(blocks):
    for start in range(0, len(blocks), CHILDREN_LIMIT):
        end = start + CHILDREN_LIMIT
        yield blocks[start:end]


def append_blocks(notion, block_id, blocks):
    for batch in batches(blocks):
        payload = []
        descendants = {}
        for index, block in enumerate(batch):
            block_type = block["type"]
            content = block[block_type].copy()
            children = content.pop("children", [])
            if children:
                descendants[index] = children
            payload.append({**block, block_type: content})

        result = notion.blocks.children.append(
            block_id=block_id, children=payload
        )
        for index, children in descendants.items():
            append_blocks(notion, result["results"][index]["id"], children)


def upload(notion, parent_page_id, title, contents):
    for index, chunk in enumerate(batches(contents) if contents else [[]], 1):
        page_title = (
            f"{title}-{index}" if len(contents) > CHILDREN_LIMIT else title
        )
        new_page = notion.pages.create(
            parent={"type": "page_id", "page_id": parent_page_id},
            properties={
                "title": {"title": [{"text": {"content": page_title}}]}
            },
        )
        page_id = new_page["id"]
        append_blocks(notion, page_id, chunk)
        yield page_title, page_id


if __name__ == "__main__":
    from notion_client import Client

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
