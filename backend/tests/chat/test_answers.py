"""AC1: an answer links only to records a read tool returned in that turn, and a turn that
returned no records replies that it cannot answer (R43–R45)."""

from datetime import UTC, datetime, timedelta

from app.chat.service import CANNOT_ANSWER, LOOK_IT_UP
from app.network.models import Activity, StatePeriod

from .conftest import URL, ScriptedModel, add_check, add_device, ask, call, say

PRINTER = "00:80:77:42:42:42"


def test_an_answer_names_the_devices_and_the_check_it_came_from(db, use_model, signed_in):
    printer = add_device(db, "Office printer", PRINTER, "192.168.1.42", state="down")
    add_device(db, "NAS", "00:11:32:aa:bb:cc", "192.168.1.10")
    add_check(db, datetime.now(UTC) - timedelta(seconds=20), answering=12)
    model = use_model(
        ScriptedModel(call("list_devices", which="down"), say("Office printer is down."))
    )

    question, answer = ask(signed_in, "what is down?")

    assert (question["author"], question["text"]) == ("chris", "what is down?")
    assert answer["author"] == "outpost"
    assert answer["text"] == "Office printer is down."
    assert answer["sources"][0] == {
        "label": "the record for Office printer",
        "link": f"/devices/{printer.id}",
    }
    assert answer["sources"][1]["label"].endswith("check of 12 devices")
    [result] = model.tool_results()
    assert [d["name"] for d in result["devices"]] == ["Office printer"]


def test_a_device_list_carries_the_real_totals_whatever_was_asked(db, use_model, signed_in):
    add_device(db, "Office printer", PRINTER, "192.168.1.42", state="down")
    add_device(db, "NAS", "00:11:32:aa:bb:cc", "192.168.1.10")
    add_device(db, None, "58:ef:68:00:00:01", "192.168.1.212", state="away", review_state="new")
    model = use_model(
        ScriptedModel(call("list_devices", which="down"), say("Office printer is down."))
    )

    ask(signed_in, "what is down?")

    [result] = model.tool_results()
    assert result["devices_known"] == 3
    assert result["devices_down"] == 1
    assert result["devices_away"] == 1
    assert result["devices_new"] == 1
    assert result["devices_not_recognized"] == 0


def test_an_outage_answer_links_the_outages_it_counted(db, use_model, signed_in):
    printer = add_device(db, "Office printer", PRINTER, "192.168.1.42")
    now = datetime.now(UTC)
    for days_ago, minutes in ((20, 47), (3, 192)):
        start = now - timedelta(days=days_ago)
        db.add(
            StatePeriod(
                device_id=printer.id,
                state="down",
                started_at=start,
                ended_at=start + timedelta(minutes=minutes),
            )
        )
    db.flush()
    model = use_model(
        ScriptedModel(
            call("device_outages", device="printer", days=30),
            say("Office printer has been down twice in the last 30 days."),
        )
    )

    _, answer = ask(signed_in, "has the printer done this before?")

    assert answer["sources"] == [
        {"label": "2 outages recorded for Office printer", "link": f"/devices/{printer.id}"}
    ]
    [result] = model.tool_results()
    assert [o["minutes"] for o in result["outages"]] == [47, 192]


def test_an_address_answer_links_the_device_that_has_it(db, use_model, signed_in):
    printer = add_device(db, "Office printer", PRINTER, "192.168.1.42")
    use_model(
        ScriptedModel(
            call("find_address", address="192.168.1.42"),
            say("192.168.1.42 is the Office printer."),
        )
    )

    _, answer = ask(signed_in, "which device is 192.168.1.42?")

    assert answer["sources"] == [
        {"label": "the record for Office printer", "link": f"/devices/{printer.id}"}
    ]


def test_a_joined_answer_links_the_activity_entries(db, use_model, signed_in):
    esp = add_device(db, None, "a4:cf:12:4f:2a:90", "192.168.1.83", review_state="new")
    db.add(
        Activity(
            at=datetime.now(UTC) - timedelta(hours=2),
            kind="device_new",
            device_id=esp.id,
            detail="Joined at 192.168.1.83.",
            source="monitor",
        )
    )
    db.flush()
    use_model(
        ScriptedModel(
            call("activity", kind="joined", hours=24),
            say("One device joined today, at 192.168.1.83."),
        )
    )

    _, answer = ask(signed_in, "what joined today?")

    assert answer["sources"] == [{"label": "1 Activity entry", "link": "/activity?kind=new"}]


def test_reasoning_the_model_sends_is_left_out_of_the_answer(db, use_model, signed_in):
    add_device(db, "Office printer", PRINTER, "192.168.1.42", state="down")
    use_model(
        ScriptedModel(
            call("list_devices", which="down"),
            say("The tool says the printer is down.\n</think>\n\nOffice printer is down."),
        )
    )

    _, answer = ask(signed_in, "what is down?")

    assert answer["text"] == "Office printer is down."


def test_a_turn_whose_tools_returned_no_records_cannot_answer(db, use_model, signed_in):
    add_device(db, "Office printer", PRINTER, "192.168.1.42")
    use_model(ScriptedModel(call("find_device", text="NAS"), say("The NAS used about 4 GB today.")))

    _, answer = ask(signed_in, "how much data did the NAS use today?")

    assert answer["text"] == CANNOT_ANSWER
    assert answer["sources"] == []


def test_an_answer_without_any_tool_call_cannot_answer(db, use_model, signed_in):
    use_model(ScriptedModel(say("Probably everything is fine.")))

    _, answer = ask(signed_in, "is everything fine?")

    assert answer["text"] == CANNOT_ANSWER
    assert answer["sources"] == []


def test_a_question_asked_again_is_looked_up_again(db, use_model, signed_in):
    add_device(db, "Office printer", PRINTER, "192.168.1.42", state="down")
    model = use_model(
        ScriptedModel(
            call("list_devices", which="down"),
            say("Office printer is down."),
            # The second time, the model repeats itself; asked once more, it looks.
            say("Office printer is down."),
            call("list_devices", which="down"),
            say("Office printer is still down."),
        )
    )
    ask(signed_in, "what is down?")

    _, answer = ask(signed_in, "what is down?")

    assert answer["text"] == "Office printer is still down."
    assert answer["sources"][0]["label"] == "the record for Office printer"
    assert LOOK_IT_UP not in model.requests[2]["messages"][-1]["content"]
    assert model.requests[3]["messages"][-1]["content"].endswith(LOOK_IT_UP)


def test_the_model_is_asked_to_look_only_once_more(db, use_model, signed_in):
    model = use_model(ScriptedModel(say("Probably fine."), say("Still fine."), say("Fine.")))

    _, answer = ask(signed_in, "is everything fine?")

    assert answer["text"] == CANNOT_ANSWER
    assert len(model.requests) == 2


def test_a_refusal_is_not_part_of_what_the_model_sees_next(db, use_model, signed_in):
    model = use_model(ScriptedModel(say("Probably fine."), say("Probably fine.")))
    ask(signed_in, "is everything fine?")

    ask(signed_in, "and now?")

    assert CANNOT_ANSWER not in [m["content"] for m in model.requests[-1]["messages"]]


def test_records_from_an_earlier_turn_are_not_linked_again(db, use_model, signed_in):
    add_device(db, "Office printer", PRINTER, "192.168.1.42", state="down")
    use_model(
        ScriptedModel(
            call("list_devices", which="down"),
            say("Office printer is down."),
            say("It is still down."),
        )
    )
    ask(signed_in, "what is down?")

    _, answer = ask(signed_in, "and now?")

    assert answer["text"] == CANNOT_ANSWER
    assert answer["sources"] == []


def test_the_history_holds_the_question_and_its_answer_in_order(db, use_model, signed_in):
    add_device(db, "Office printer", PRINTER, "192.168.1.42", state="down")
    use_model(ScriptedModel(call("list_devices", which="down"), say("Office printer is down.")))
    ask(signed_in, "what is down?")

    response = signed_in.get(URL)

    assert response.status_code == 200
    assert [(m["author"], m["text"]) for m in response.json()["messages"]] == [
        ("chris", "what is down?"),
        ("outpost", "Office printer is down."),
    ]


def test_a_blank_question_is_rejected(use_model, signed_in):
    use_model(ScriptedModel())

    response = signed_in.post(URL, json={"text": "   "})

    assert response.status_code == 422


def test_chat_needs_a_session(client):
    assert client.get(URL).status_code == 401
    assert client.post(URL, json={"text": "what is down?"}).status_code == 401
