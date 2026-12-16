from pathlib import Path
from runpy import run_path
from types import SimpleNamespace

import pytest

upload = run_path(str(Path(__file__).resolve().parents[1] / "upload.py"))[
    "upload"
]


def list_item(text, children=()):
    return {
        "object": "block",
        "type": "bulleted_list_item",
        "bulleted_list_item": {
            "rich_text": [{"type": "text", "text": {"content": text}}],
            **({"children": list(children)} if children else {}),
        },
    }


class StubNotion:
    def __init__(self):
        self.pages = SimpleNamespace(create=self.create_page)
        self.blocks = SimpleNamespace(
            children=SimpleNamespace(append=self.append)
        )
        self.children = {}
        self.blocks_by_id = {}
        self.requests = []

    def store(self, parent_id, children):
        assert len(children) <= 100
        siblings = self.children.setdefault(parent_id, [])
        created = []
        for block in children:
            content = block[block["type"]]
            assert "children" not in content
            text = content["rich_text"][0]["text"]["content"]
            block_id = f"block-{len(self.blocks_by_id)}"
            self.blocks_by_id[block_id] = text
            siblings.append(block_id)
            created.append({"id": block_id})
        return created

    def create_page(self, *, parent, properties):
        assert parent == {"type": "page_id", "page_id": "destination"}
        title = properties["title"]["title"][0]["text"]["content"]
        self.requests.append(("create", title, 0))
        page_id = "page-" + title
        self.children[page_id] = []
        return {"id": page_id}

    def append(self, *, block_id, children):
        assert block_id in self.blocks_by_id or block_id in self.children
        target = self.blocks_by_id.get(block_id, block_id)
        self.requests.append(("append", target, len(children)))
        return {"results": self.store(block_id, children)}

    def tree(self, parent_id):
        return [
            list_item(self.blocks_by_id[child], self.tree(child))
            for child in self.children.get(parent_id, [])
        ]


def test_upload_defers_deep_children():
    contents = [
        list_item("first", [list_item("shallow child")]),
        list_item(
            "level 1",
            [
                list_item(
                    "level 2", [list_item("level 3", [list_item("level 4")])]
                ),
                list_item("level 2 sibling"),
            ],
        ),
        list_item("last"),
    ]
    notion = StubNotion()

    assert list(upload(notion, "destination", "deep", contents)) == [
        ("deep", "page-deep")
    ]
    assert notion.requests == [
        ("create", "deep", 0),
        ("append", "page-deep", 3),
        ("append", "first", 1),
        ("append", "level 1", 2),
        ("append", "level 2", 1),
        ("append", "level 3", 1),
    ]
    assert notion.tree("page-deep") == contents


def test_upload_defers_wide_children():
    contents = [list_item("parent", [list_item(str(i)) for i in range(101)])]
    notion = StubNotion()

    assert list(upload(notion, "destination", "wide", contents)) == [
        ("wide", "page-wide")
    ]
    assert notion.requests == [
        ("create", "wide", 0),
        ("append", "page-wide", 1),
        ("append", "parent", 100),
        ("append", "parent", 1),
    ]
    assert notion.tree("page-wide") == contents


def test_upload_batches_more_than_a_thousand_blocks():
    contents = [
        list_item(f"parent {i}", [list_item(f"{i}.{j}") for j in range(25)])
        for i in range(50)
    ]
    notion = StubNotion()

    assert list(upload(notion, "destination", "large", contents)) == [
        ("large", "page-large")
    ]
    assert notion.requests == [
        ("create", "large", 0),
        ("append", "page-large", 50),
        *(("append", f"parent {i}", 25) for i in range(50)),
    ]
    assert notion.tree("page-large") == contents


@pytest.mark.parametrize("count", [0, 100, 101])
def test_upload_preserves_flat_page_batching(count):
    contents = [list_item(str(i)) for i in range(count)]
    notion = StubNotion()

    pages = list(upload(notion, "destination", "flat", contents))

    if count <= 100:
        assert pages == [("flat", "page-flat")]
        assert notion.requests == [
            ("create", "flat", 0),
            *([("append", "page-flat", count)] if count else []),
        ]
    else:
        assert pages == [("flat-1", "page-flat-1"), ("flat-2", "page-flat-2")]
        assert notion.requests == [
            ("create", "flat-1", 0),
            ("append", "page-flat-1", 100),
            ("create", "flat-2", 0),
            ("append", "page-flat-2", 1),
        ]
    assert [
        block for _, page_id in pages for block in notion.tree(page_id)
    ] == (contents)
