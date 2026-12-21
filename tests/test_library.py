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
