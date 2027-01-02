from socrtl.services.findings_page import display_order, page, summarize


def row(check, sev, inst, waived=False, endpoint=None):
    return {"check_id": check, "severity": sev, "category": "c", "title": check + " title", "message": "m " + check,
            "instance_path": inst, "endpoint_path": endpoint, "file": None, "waived": waived}


ROWS = display_order([row("B", "warning", "soc.u_a"), row("A", "error", "soc.u_b"), row("A", "error", "soc.u_a.x"),
                      row("C", "note", None, endpoint="soc.u_a.p"), row("D", "error", "soc.u_ab", waived=True)])


def test_summary_counts_active_findings_and_rolls_up_instances():
    s = summarize(ROWS)
    assert (s["total"], s["active"], s["waived"]) == (5, 4, 1)
    assert s["issues"] == {"error": 2, "warning": 1, "note": 1}
    assert s["inst_issues"]["soc.u_a"] == {"error": 1, "warning": 1}
    assert "soc.u_ab" not in s["inst_issues"]
    assert {c["check_id"]: (c["active"], c["waived"]) for c in s["by_check"]}["D"] == (0, 1)


def test_page_filters_and_pages():
    assert [r["instance_path"] for r in page(ROWS, limit=2)["items"]] == ["soc.u_a.x", "soc.u_b"]
    assert page(ROWS, offset=2, limit=2)["filtered"] == 4
    assert page(ROWS, waived=True)["filtered"] == 5
    assert page(ROWS, severity="warning,note")["filtered"] == 2
    assert page(ROWS, severity="")["filtered"] == 0
    assert page(ROWS, instance="soc.u_a")["filtered"] == 2
    assert page(ROWS, scope="soc.u_a")["filtered"] == 3
    assert page(ROWS, q="m B")["filtered"] == 1


def test_groups_stay_together_and_report_their_size():
    p = page(ROWS, group="check", limit=1)
    assert p["items"][0]["check_id"] == "A" and p["groups"] == {"A \u00b7 A title": 2}
