from pathlib import Path

from scripts.check_migrations import find_violations


def write(root: Path, name: str, body: str) -> None:
    folder = root / "demo" / "migrations"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(body)


def test_repo_migrations_are_expand_only() -> None:
    apps = Path(__file__).resolve().parent.parent / "apps"
    assert find_violations(apps) == []


def test_detects_drops_and_renames(tmp_path: Path) -> None:
    write(tmp_path, "0002_a.py", "operations = [migrations.RemoveField(model_name='x', name='y')]")
    write(tmp_path, "0003_b.py", "operations = [migrations.RenameField('x', 'a', 'b')]")
    write(tmp_path, "0004_c.py", "operations = [migrations.DeleteModel('x')]")
    write(tmp_path, "0005_d.py", 'sql = "ALTER TABLE t DROP COLUMN c"')
    write(tmp_path, "0006_e.py", 'sql = "alter table t rename column a to b"')
    assert len(find_violations(tmp_path)) == 5


def test_adds_and_index_drops_are_allowed(tmp_path: Path) -> None:
    write(tmp_path, "0002_ok.py", "operations = [migrations.AddField('x', 'y', None)]")
    write(tmp_path, "0003_idx.py", 'reverse_sql = "ALTER TABLE t DROP INDEX i"')
    assert find_violations(tmp_path) == []


def test_marker_allows_a_deliberate_contract_step(tmp_path: Path) -> None:
    write(
        tmp_path,
        "0002_contract.py",
        "# allow-contract: old_field unused since release 2026-12-01\n"
        "operations = [migrations.RemoveField(model_name='x', name='old_field')]",
    )
    assert find_violations(tmp_path) == []
