from scripts import benchmark
from tests.pdfs import simple


def test_error_rate():
    assert benchmark.error_rate("नमस्ते  दुनिया", "नमस्ते दुनिया") == 0
    assert benchmark.error_rate("abcd", "abed") == 0.25


def test_runs_on_a_pdf(tmp_path, capsys, monkeypatch):
    # The real .env would stay in os.environ and change later tests.
    monkeypatch.setattr(benchmark, "load_dotenv", lambda *args: None)
    (tmp_path / "truth.txt").write_text("The library opens at 8 am.", encoding="utf-8")
    benchmark.main([str(simple(tmp_path / "a.pdf")), "--truth", str(tmp_path / "truth.txt")])
    out = capsys.readouterr().out
    assert "1 pages" in out and "1 chunks" in out and "character error rate 0.0%" in out
