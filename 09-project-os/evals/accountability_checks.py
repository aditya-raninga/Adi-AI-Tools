"""Task-level accountability regressions, using fictional workspaces only."""
import copy
import json
from projectos import accountability, io_formats, generator
from projectos.boards import Store


def checks(make_app, bid, tmp):
    def board(app):
        return app.store.board(bid)
    def first(app):
        return board(app)["items"][0]
    def set_a(app, body, iid=None):
        return app.api("POST", ["accountability", bid, iid or first(app)["id"]], {}, body)

    def no_raci():
        app = make_app(); b = board(app); b["raci"] = []
        rows = accountability.gaps(app.store.data["people"], b)
        assert len(rows) == len(b["items"])
        assert all(r["issue"] == "missing" for r in rows)
        assert app.board_summary(b)["accountability_gaps"] == len(b["items"])
        assert app.api("GET", ["accountability"], {}, {})[1]["gaps"]

    def group_inheritance():
        app = make_app(); b = board(app); it = first(app)
        result = accountability.resolve(app.store.data["people"], b, it)
        assert result["person"] == "aditya" and result["source"] == "raci_group" and result["issue"] is None
        # Responsible/Owner remains a different field.
        assert it["values"]["owner"] != "aditya"
        b["raci"] = []; assert accountability.resolve(app.store.data["people"], b, it)["issue"] == "missing"

    def explicit_and_clear():
        app = make_app()
        assert set_a(app, {"person": "sofia"})[0] == 200
        a = app.board_view(bid)["items"][0]["accountability"]
        assert a["person"] == "sofia" and a["source"] == "task"
        result = set_a(app, {"person": None})
        assert result[0] == 200 and result[1]["board"]["summary"]["accountability_gaps"] == 1
        assert first(app)["accountable"] is None
        assert set_a(app, {"inherit": True})[1]["board"]["summary"]["accountability_gaps"] == 0
        assert "accountable" not in first(app)

    def task_specific():
        app = make_app(); b = board(app); it = first(app)
        b["raci"].append({"deliverable": it["name"], "A": "sofia", "R": ["sofia"], "C": [], "I": []})
        a = accountability.resolve(app.store.data["people"], b, it)
        assert a["person"] == "sofia" and a["source"] == "raci_task"
        b["raci"][-1]["A"] = None
        assert accountability.resolve(app.store.data["people"], b, it)["issue"] == "invalid_person"

    def ambiguity():
        app = make_app(); b = board(app)
        b["raci"].append(dict(b["raci"][0], A="sofia"))
        a = accountability.resolve(app.store.data["people"], b, first(app))
        assert a["issue"] == "ambiguous" and a["person"] is None
        assert set_a(app, {"person": "aditya"})[1]["board"]["items"][0]["accountability"]["issue"] is None
        first(app)["accountable"] = "removed-person"
        assert accountability.resolve(app.store.data["people"], b, first(app))["issue"] == "invalid_person"

    def movement_and_new_tasks():
        app = make_app(); b = board(app)
        b["groups"].append({"id": "g99", "title": "Uncovered", "color": "#5e9cf5"})
        app.store.move_item(bid, first(app)["id"], "g99")
        assert app.board_summary(b)["accountability_gaps"] == 1
        added, errors = app.store.add_item(bid, "New task", "g99")
        assert not errors and app.board_summary(b)["accountability_gaps"] == 2
        set_a(app, {"person": "sofia"}, added["id"])
        assert app.board_summary(b)["accountability_gaps"] == 1

    def imports_and_empty_team():
        app = make_app(); b = board(app)
        counts = io_formats.import_csv(app.store, bid, "Name,Group,Owner\nImported task,Uncovered,Sofia Rahman\n")
        assert counts["items"] == 1
        imported = b["items"][-1]
        assert accountability.resolve(app.store.data["people"], b, imported)["issue"] == "missing"
        app.store.data["people"] = []
        assert accountability.resolve([], b, first(app))["issue"] == "invalid_person"

    def imported_jira():
        app = make_app()
        code, result = app.api("POST", ["import", "sample"], {}, {})
        assert code == 200 and result["ok"]
        b = app.store.board(result["board"])
        assert len(accountability.gaps(app.store.data["people"], b)) == len(b["items"])
        iid = b["items"][0]["id"]
        result = app.api("POST", ["accountability", b["id"], iid], {}, {"person": "aditya"})
        assert result[0] == 200 and result[1]["board"]["summary"]["accountability_gaps"] == len(b["items"]) - 1

    def live_links_are_local():
        app = make_app(); it = first(app); it["jira_key"] = "BW-1"
        from projectos.jira_sync import local_values
        before = local_values(app.store, board(app), it)
        set_a(app, {"person": "sofia"})
        assert local_values(app.store, board(app), it) == before

    def restart_and_export():
        app = make_app(); set_a(app, {"person": "sofia"})
        # Ensure an accountable person who is not any task's Owner is included in reference exports.
        for it in board(app)["items"]:
            it["values"].pop("owner", None)
        app.store.save(); path = app.store.path
        app.store = Store.open(path, now=app.now)
        assert app.board_view(bid)["items"][0]["accountability"]["person"] == "sofia"
        exported = io_formats.write_export(app.store, board(app), "json", tmp / "accountability-exports", "test")
        data = json.loads(exported.read_text())
        assert data["board"]["items"][0]["accountable"] == "sofia"
        assert {p["id"] for p in data["people"]} >= {"sofia", "aditya"}

    def invalid_requests_are_atomic():
        app = make_app(); before = copy.deepcopy(app.store.data)
        for body in ({"person": "unknown"}, {"person": ["aditya"]}, {"person": "aditya", "inherit": True}, {}):
            assert set_a(app, body)[0] == 400
            assert app.store.data == before
        assert set_a(app, {"person": "aditya"}, "missing-task")[0] == 404
        assert app.store.data == before

    def complete_tasks_and_latest():
        app = make_app(); b = board(app); b["raci"] = []
        d = app.dashboard(); rows = [x for x in d["accountability_gaps"] if x["board"] == bid]
        assert len(rows) == len(b["items"]) and d["totals"]["accountability_gaps"] == len(rows)
        # Completed tasks are audited too, not silently excluded.
        assert any(i["values"].get("status") == "Done" and i["id"] in {r["item"] for r in rows} for i in b["items"])
        assert app.write_latest()["accountability_gaps"] == d["accountability_gaps"]

    def raci_correction_refreshes_report():
        app = make_app(); b = board(app)
        b["raci"][0]["A"] = "removed-person"
        assert app.write_latest()["totals"]["accountability_gaps"] > 0
        code, result = app.api("POST", ["raci", bid], {}, {"row": 0, "role": "A", "person": "aditya"})
        assert code == 200 and result["ok"]
        latest = json.loads((app.out_dir / "latest.json").read_text())
        assert latest["totals"]["accountability_gaps"] == 0 and latest["accountability_gaps"] == []

    def board_specs_preserve_assignments():
        app = make_app()
        spec = generator.template_spec("client_delivery", app.store.data["people"], "aditya", app.now().date(), "Assignment spec")
        spec["items"][0]["accountable"] = "not-on-team"
        before = copy.deepcopy(app.store.data)
        assert app.api("POST", ["board"], {}, {"spec": spec})[0] == 400
        assert app.store.data == before
        spec["items"][0]["accountable"] = None
        code, result = app.api("POST", ["board"], {}, {"spec": spec})
        assert code == 200
        created = app.board_view(result["board"])
        assert created["items"][0]["accountable"] is None
        assert created["items"][0]["accountability"]["issue"] == "missing"

    return [("Every task is flagged when a board has no RACI", no_raci),
            ("Matching group RACI covers tasks; task Owner does not imply Accountable", group_inheritance),
            ("Explicit assignment, clear and inherit resolve or expose gaps immediately", explicit_and_clear),
            ("Task-specific RACI takes precedence and invalid A is not hidden by group coverage", task_specific),
            ("Conflicting RACI rows and removed team members are flagged", ambiguity),
            ("Moving and adding tasks to an uncovered group creates gaps", movement_and_new_tasks),
            ("CSV imports and empty teams are audited", imports_and_empty_team),
            ("Imported Jira tasks without RACI are flagged and can be assigned locally", imported_jira),
            ("Task accountability does not change Jira sync field projections", live_links_are_local),
            ("Overrides survive restart and JSON exports include accountable/RACI people", restart_and_export),
            ("Bad assignments and unknown tasks are rejected without mutation", invalid_requests_are_atomic),
            ("Dashboard/latest reports audit completed tasks and expose gap counts", complete_tasks_and_latest),
            ("Correcting a RACI assignment also refreshes the saved gap report", raci_correction_refreshes_report),
            ("Board specs reject unknown people and retain an explicit unassigned task", board_specs_preserve_assignments)]
