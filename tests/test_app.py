import json

import pytest
from fastapi.testclient import TestClient

from llmstxt_studio.cli import main, read_questions
from llmstxt_studio.generate import generate
from llmstxt_studio.web.app import create_app


@pytest.fixture
def snapshot(make_fetcher, shop, tmp_path):
    fetcher = make_fetcher(shop)
    text = generate("shop.test", fetcher).text
    shop["https://shop.test/llms.txt"] = text
    fetcher.recorded.pop("https://shop.test/llms.txt", None)
    fetcher.get("https://shop.test/llms.txt")
    path = tmp_path / "shop.json"
    fetcher.save_snapshot(path)
    return str(path)


def stream(reply):
    assert reply.status_code == 200
    return [json.loads(line) for line in reply.text.splitlines()]


def test_web_app(snapshot):
    app = TestClient(create_app([snapshot]))
    assert "Replaying pages recorded" in app.get("/").text
    events = stream(app.post("/api/validate", json={"target": "shop.test"}))
    report = events[-1]["result"]
    assert "progress" in events[0]
    assert report["scores"]["links"] == 100 and "# llms.txt report" in report["markdown"]
    made = stream(app.post("/api/generate", json={"site": "shop.test"}))[-1]["result"]
    assert made["pages_read"] == 4
    board = stream(app.post("/api/compare", json={"sites": ["shop.test", "none.test"]}))
    assert [r["found"] for r in board[-1]["result"]] == [True, False]
    fixed = app.post("/api/fix", json={"text": made["text"], "site": "https://shop.test/llms.txt"})
    assert fixed.json()["changes"] == []
    job = {"text": "# A\n\n## B\n\n- [C](https://shop.test/about)\n", "site": "https://shop.test/"}
    assert stream(app.post("/api/notes", json=job))[-1]["result"]["added"] == 1
    assert app.post("/api/check", json=job).json()["links"] == 1


def test_web_app_reports_errors_and_refuses_other_hosts(snapshot):
    app = TestClient(create_app([snapshot]))
    events = stream(app.post("/api/generate", json={"site": "nothing.test"}))
    assert "No readable pages" in events[-1]["error"]
    assert app.get("/", headers={"host": "evil.test"}).status_code == 400


def test_help_is_in_the_page(snapshot):
    page = TestClient(create_app([snapshot])).get("/").text
    assert 'id="help"' in page and "How it works" in page
    for part in ('id="tab-validate"', 'data-pane="agent"', 'id="v-notes"'):
        assert f"{part} data-tip=" in page


def test_cli(snapshot, tmp_path, capsys):
    out = tmp_path / "out" / "llms.txt"
    assert main(["generate", "shop.test", "--snapshot", snapshot, "--full", "-o", str(out)]) == 0
    assert out.read_text(encoding="utf-8").startswith("# Tea Shop")
    assert out.with_name("llms-full.txt").exists()

    report = tmp_path / "r.json"
    args = ["validate", "shop.test", "--snapshot", snapshot]
    assert main([*args, "--json", str(report), "--markdown", str(tmp_path / "r.md")]) == 0
    assert json.loads(report.read_text(encoding="utf-8"))["found"]
    assert main([*args, "--fail-under", "101"]) == 1
    assert main(["fix", str(out), "--site", "https://shop.test/llms.txt"]) == 0
    assert main(["notes", str(out), "--site", "https://shop.test/", "--snapshot", snapshot]) == 0

    sites = tmp_path / "sites.txt"
    sites.write_text("shop.test\n# a comment\n", encoding="utf-8")
    assert main(["compare", str(sites), "--snapshot", snapshot]) == 0
    assert "| 1 | https://shop.test/llms.txt |" in capsys.readouterr().out
    assert main(["fix", "missing.txt"]) == 2


def test_questions_file(tmp_path):
    path = tmp_path / "q.txt"
    path.write_text("# mine\nhow do I return tea | /returns\n", encoding="utf-8")
    assert read_questions(str(path)) == [("how do I return tea", "/returns")]
    path.write_text("no bar here\n", encoding="utf-8")
    with pytest.raises(ValueError, match="line 1"):
        read_questions(str(path))
