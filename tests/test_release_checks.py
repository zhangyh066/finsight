from scripts.check_docs import find_missing_links, markdown_files


def test_link_checker_accepts_existing_and_external_links(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "README.md").write_text(
        "[架构](docs/架构图.md) [外部](https://example.com) [锚点](#section)",
        encoding="utf-8",
    )
    (tmp_path / "docs" / "架构图.md").write_text("[首页](../README.md)", encoding="utf-8")
    checked, missing = find_missing_links(tmp_path)
    assert checked == 2
    assert missing == []


def test_link_checker_reports_missing_and_decodes_paths(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "README.md").write_text(
        "[存在](docs/存在文档.md) [不存在](docs/不存在文档.md)",
        encoding="utf-8",
    )
    (tmp_path / "docs" / "存在文档.md").write_text("[首页](../README.md)", encoding="utf-8")
    checked, missing = find_missing_links(tmp_path)
    assert checked == 3
    assert missing == [{"file": "README.md", "target": "docs/不存在文档.md"}]
    assert [file.name for file in markdown_files(tmp_path)] == ["README.md", "存在文档.md"]
