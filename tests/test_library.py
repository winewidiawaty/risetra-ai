from uuid import uuid4
from app.database.store import Store, Library


def test_bookmark_survives_restart_and_is_isolated(tmp_path):
    file = tmp_path / "db.sqlite"
    sid = uuid4()
    paper = {"doi": "10.1234/test", "title": "Contoh", "url": None}
    store = Store(file)
    library = Library(store.engine, sid)
    assert library.toggle(paper)
    store.engine.dispose()
    store = Store(file)
    library = Library(store.engine, sid)
    assert library.list() == {"10.1234/test": paper}
    other = Library(store.engine, uuid4())
    assert not other.list()
    other.toggle(paper)
    assert not library.toggle(paper)
    assert not library.list()
    assert other.list()
    other.clear()
    assert not other.list()
    store.engine.dispose()


def test_library_comparison_does_not_invoke_writer():
    from app.orchestrator.planner import route, plan, AUDIT, READ, WRITE

    intent = route("Periksa DOI dan bandingkan metode 2 paper dari Pustaka.")
    assert plan(intent, False, True) == [[AUDIT, READ]]
    assert WRITE in route("Buat tinjauan pustaka")


def test_history_delete_removes_only_matching_session_row(tmp_path):
    from app.database.store import History
    from app.orchestrator.planner import Task

    store = Store(tmp_path / "db.sqlite")
    history = History(store)
    sid1, sid2 = uuid4(), uuid4()
    j1, j2 = uuid4(), uuid4()
    history.begin(j1, Task(session_id=sid1, instruction="Run 1"))
    history.begin(j2, Task(session_id=sid2, instruction="Run 2"))
    # Deleting with wrong session ID must not remove j2.
    history.delete(sid1, j2)
    assert len(history.list(sid2)) == 1
    history.delete(sid1, j1)
    assert history.list(sid1) == []
    assert len(history.list(sid2)) == 1
    store.engine.dispose()
