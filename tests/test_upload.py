from types import SimpleNamespace

import pytest

from sphinx_notion.upload import upload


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
            children=SimpleNamespace(append=self.append, list=self.list_blocks)
        )
        self.children = {}
        self.blocks_by_id = {}
        self.requests = []

    def store(self, parent_id, children, depth=1):
        assert len(children) <= 100
        assert depth <= 2
        siblings = self.children.setdefault(parent_id, [])
        created = []
        for block in children:
            content = block[block["type"]]
            text = content["rich_text"][0]["text"]["content"]
            block_id = f"block-{len(self.blocks_by_id)}"
            self.blocks_by_id[block_id] = text
            siblings.append(block_id)
            created.append({"id": block_id})
            if "children" in content:
                self.store(block_id, content["children"], depth + 1)
        return created

    def create_page(self, *, parent, properties, children):
        assert parent == {"type": "page_id", "page_id": "destination"}
        title = properties["title"]["title"][0]["text"]["content"]
        self.requests.append(("create", title, len(children)))
        page_id = "page-" + title
        self.store(page_id, children)
        return {"id": page_id}

    def list_blocks(self, *, block_id, page_size, start_cursor=None):
        assert page_size == 100
        self.requests.append(("list", block_id, start_cursor))
        offset = int(start_cursor or 0)
        children = self.children[block_id]
        stop = offset + 1
        page = children[offset:stop]
        return {
            "results": [{"id": child} for child in page],
            "has_more": offset + 1 < len(children),
            "next_cursor": str(offset + 1),
        }

    def append(self, *, block_id, children):
        assert block_id in self.blocks_by_id
        self.requests.append(
            ("append", self.blocks_by_id[block_id], len(children))
        )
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
        ("create", "deep", 3),
        ("list", "page-deep", None),
        ("list", "page-deep", "1"),
        ("append", "level 1", 2),
        ("append", "level 2", 1),
    ]
    assert notion.tree("page-deep") == contents


def test_upload_defers_wide_children():
    contents = [list_item("parent", [list_item(str(i)) for i in range(101)])]
    notion = StubNotion()

    assert list(upload(notion, "destination", "wide", contents)) == [
        ("wide", "page-wide")
    ]
    assert notion.requests == [
        ("create", "wide", 1),
        ("list", "page-wide", None),
        ("append", "parent", 100),
        ("append", "parent", 1),
    ]
    assert notion.tree("page-wide") == contents


@pytest.mark.parametrize("count", [0, 100, 101])
def test_upload_preserves_flat_page_batching(count):
    contents = [list_item(str(i)) for i in range(count)]
    notion = StubNotion()

    pages = list(upload(notion, "destination", "flat", contents))

    if count <= 100:
        assert pages == [("flat", "page-flat")]
        assert notion.requests == [("create", "flat", count)]
    else:
        assert pages == [("flat-1", "page-flat-1"), ("flat-2", "page-flat-2")]
        assert notion.requests == [
            ("create", "flat-1", 100),
            ("create", "flat-2", 1),
        ]
    assert [
        block for _, page_id in pages for block in notion.tree(page_id)
    ] == (contents)
