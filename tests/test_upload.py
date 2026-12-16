import json
import sys
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace

import pytest

UPLOAD_SCRIPT = str(Path(__file__).resolve().parents[1] / "upload.py")
upload = run_path(UPLOAD_SCRIPT)["upload"]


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

    upload(notion, "destination", "deep", contents)
    assert notion.requests == [
        ("create", "deep", 0),
        ("append", "page-deep", 3),
        ("append", "first", 1),
        ("append", "level 1", 2),
        ("append", "level 2", 1),
        ("append", "level 3", 1),
    ]
    assert notion.tree("page-deep") == contents


def test_cli_prints_page_url_before_child_append_fails(
    tmp_path, monkeypatch, capsys
):
    notion = StubNotion()
    url_line = "Created nested: https://notion.so/pagenested\n"
    output_at_append = []

    def append(*, block_id, children):
        output_at_append.append(capsys.readouterr().out)
        if block_id == "block-0":
            raise RuntimeError("child append failed")
        return notion.append(block_id=block_id, children=children)

    notion.blocks.children.append = append
    source = tmp_path / "index.json"
    source.write_text(json.dumps([list_item("parent", [list_item("child")])]))
    monkeypatch.setitem(
        sys.modules,
        "notion_client",
        SimpleNamespace(Client=lambda **_: notion),
    )
    monkeypatch.setenv("NOTION_TOKEN", "stub")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            UPLOAD_SCRIPT,
            "-f",
            str(source),
            "-p",
            "destination",
            "-t",
            "nested",
        ],
    )

    with pytest.raises(RuntimeError, match="child append failed"):
        run_path(UPLOAD_SCRIPT, run_name="__main__")

    assert notion.requests == [
        ("create", "nested", 0),
        ("append", "page-nested", 1),
    ]
    assert output_at_append == [url_line, ""]
    assert capsys.readouterr().out == ""


def test_upload_defers_wide_children():
    contents = [list_item("parent", [list_item(str(i)) for i in range(101)])]
    notion = StubNotion()

    upload(notion, "destination", "wide", contents)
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

    upload(notion, "destination", "large", contents)
    assert notion.requests == [
        ("create", "large", 0),
        ("append", "page-large", 50),
        *(("append", f"parent {i}", 25) for i in range(50)),
    ]
    assert notion.tree("page-large") == contents


@pytest.mark.parametrize("count", [0, 100, 101])
def test_upload_preserves_flat_page_batching(count, capsys):
    contents = [list_item(str(i)) for i in range(count)]
    notion = StubNotion()

    upload(notion, "destination", "flat", contents)
    lines = capsys.readouterr().out.splitlines()

    if count <= 100:
        assert lines == ["Created flat: https://notion.so/pageflat"]
        page_ids = ["page-flat"]
        assert notion.requests == [
            ("create", "flat", 0),
            *([("append", "page-flat", count)] if count else []),
        ]
    else:
        assert lines == [
            "Created flat-1: https://notion.so/pageflat1",
            "Created flat-2: https://notion.so/pageflat2",
        ]
        page_ids = ["page-flat-1", "page-flat-2"]
        assert notion.requests == [
            ("create", "flat-1", 0),
            ("append", "page-flat-1", 100),
            ("create", "flat-2", 0),
            ("append", "page-flat-2", 1),
        ]
    assert [
        block for page_id in page_ids for block in notion.tree(page_id)
    ] == (contents)
