"""
Shop Readiness: the top-five list, next actions, parts on the list, and the sales handoff.
Everything goes through the real HTTP routes with a signed-in client.
"""
import re
from datetime import date, timedelta
from urllib.parse import unquote

from app.models.enums import UnitStatus
from app.models.shop import ShopOrderLine
from app.models.shop_readiness import ShopAction, ShopPriority
from app.models.unit import Unit
from tests.test_shop_parts import mkbin, mkunit, order, receive

HOME = "/shop/readiness/"
SOON = (date.today() + timedelta(days=3)).isoformat()


def mark(client, unit):
    return client.post(HOME + "mark", data={"unit_id": str(unit.id)}, follow_redirects=False)


def act(client, unit, description="Replace front brake pads", owner="Trevor", due=SOON):
    return client.post(f"{HOME}vehicles/{unit.id}/action", follow_redirects=False,
                       data={"description": description, "owner_name": owner, "due_date": due})


def said(response):
    assert response.status_code == 303
    return unquote(response.headers["location"])


def page(client):
    r = client.get(HOME)
    assert r.status_code == 200
    html = r.text
    top, handoff = html.split('id="handoff"')
    return top, handoff


def flat(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def status_of(db, unit):
    db.expire_all()
    return db.query(Unit).filter(Unit.id == unit.id).one().status


def test_five_cars_can_be_marked_and_a_sixth_is_refused(employee_client, db):
    units = [mkunit(db, n) for n in range(1, 7)]
    for u in units[:5]:
        assert "Added" in said(mark(employee_client, u))
    assert "already has 5 cars" in said(mark(employee_client, units[5]))
    assert "already on the list" in said(mark(employee_client, units[0]))
    top, _ = page(employee_client)
    assert "5 of 5" in top and "The list is full" in top
    assert [int(x) for x in re.findall(r'id="car-(\d+)"', top)] == [u.id for u in units[:5]]
    assert db.query(ShopPriority).count() == 5


def test_only_a_car_in_progress_can_be_marked(employee_client, db):
    sold = mkunit(db, 1, status=UnitStatus.sold)
    assert "only a vehicle still in progress" in said(mark(employee_client, sold))
    top, _ = page(employee_client)
    assert f'value="{sold.id}"' not in top


def test_next_action_has_an_owner_and_a_due_date(employee_client, db):
    u = mkunit(db)
    mark(employee_client, u)
    assert "who owns" in said(act(employee_client, u, owner=""))
    assert "due date" in said(act(employee_client, u, due=""))
    assert "what the next action" in said(act(employee_client, u, description=" "))
    assert "saved" in said(act(employee_client, u))
    top, _ = page(employee_client)
    text = flat(top)
    assert "Replace front brake pads" in text and "Owner: Trevor" in text and "Due " in text and "Overdue" not in text
    # one open action at a time
    assert "already has a next action" in said(act(employee_client, u, description="Second thing"))
    assert db.query(ShopAction).count() == 1


def test_an_overdue_action_is_flagged(employee_client, db):
    u = mkunit(db)
    mark(employee_client, u)
    act(employee_client, u, due=(date.today() - timedelta(days=1)).isoformat())
    assert "Overdue" in page(employee_client)[0]


def test_outstanding_parts_expected_arrival_and_bin_are_shown(employee_client, db):
    u = mkunit(db)
    b3 = mkbin(db)
    mark(employee_client, u)
    order(employee_client, u, description="Front brake rotor", quantity="2")
    order(employee_client, u, description="Wiper blade", quantity="1", ref="ORD-1002")
    rotor = db.query(ShopOrderLine).filter(ShopOrderLine.description == "Front brake rotor").one()
    text = flat(page(employee_client)[0])
    assert "2 outstanding: Front brake rotor" in text and "no arrival date recorded" in text and "Received:" not in text

    expected = date.today() + timedelta(days=2)
    r = employee_client.post(f"/shop/lines/{rotor.id}/shipments", follow_redirects=False,
                             data={"tracking": "1ZTEST", "expected_date": expected.isoformat(), "quantity": "2"})
    assert r.status_code == 303
    assert receive(employee_client, rotor, 1, b3).status_code == 303
    text = flat(page(employee_client)[0])
    assert "1 outstanding: Front brake rotor" in text
    assert f"expected {expected.strftime('%b %-d')}" in text
    assert "1 outstanding: Wiper blade no arrival date recorded" in text
    assert "Received: 1 in Bin B3" in text


def test_finishing_the_action_and_receiving_the_last_part_do_not_make_a_car_frontline_ready(employee_client, db):
    u = mkunit(db, status=UnitStatus.waiting_parts)
    b3 = mkbin(db)
    mark(employee_client, u)
    order(employee_client, u, quantity="1")
    act(employee_client, u)
    line = db.query(ShopOrderLine).one()
    assert receive(employee_client, line, 1, b3).status_code == 303
    action = db.query(ShopAction).one()
    done = said(employee_client.post(f"{HOME}actions/{action.id}/done", follow_redirects=False))
    assert "status has not changed" in done

    assert status_of(db, u) == UnitStatus.waiting_parts
    top, handoff = page(employee_client)
    assert f'id="car-{u.id}"' in top and f'id="ready-{u.id}"' not in handoff
    text = flat(top)
    assert "No parts outstanding" in text and "No next action" in text and "Last done: Replace front brake pads" in text
    assert "still Waiting parts" in text and "No car is Frontline ready" in flat(handoff)
    # done twice is refused, and still changes nothing
    assert "already closed" in said(employee_client.post(f"{HOME}actions/{action.id}/done", follow_redirects=False))
    assert status_of(db, u) == UnitStatus.waiting_parts


def test_a_frontline_ready_car_is_shown_separately_for_the_sales_handoff(employee_client, db):
    units = [mkunit(db, n) for n in range(1, 7)]
    never_marked = mkunit(db, 9, status=UnitStatus.frontline_ready)
    for u in units[:5]:
        mark(employee_client, u)
    act(employee_client, units[0])
    # The status is set where it has always been set (the Units page); here it is set directly.
    units[0].status = UnitStatus.frontline_ready
    db.commit()

    top, handoff = page(employee_client)
    assert f'id="car-{units[0].id}"' not in top and "4 of 5" in top
    assert f'id="ready-{units[0].id}"' in handoff and f'id="ready-{never_marked.id}"' in handoff
    assert "Ready for the sales handoff (2)" in flat(handoff)
    assert "Open action: Replace front brake pads" in flat(handoff)       # unfinished work stays visible
    # its place is free for another car
    assert "Added" in said(mark(employee_client, units[5]))
    assert "5 of 5" in page(employee_client)[0]


def test_cars_can_be_reordered_and_taken_off_with_history_kept(employee_client, db):
    a, b, c = (mkunit(db, n) for n in (1, 2, 3))
    for u in (a, b, c):
        mark(employee_client, u)
    pc = db.query(ShopPriority).filter(ShopPriority.unit_id == c.id).one()
    employee_client.post(f"{HOME}priorities/{pc.id}/move", data={"direction": "up"}, follow_redirects=False)
    ids = lambda: [int(x) for x in re.findall(r'id="car-(\d+)"', page(employee_client)[0])]
    assert ids() == [a.id, c.id, b.id]
    employee_client.post(f"{HOME}priorities/{pc.id}/move", data={"direction": "down"}, follow_redirects=False)
    assert ids() == [a.id, b.id, c.id]

    pa = db.query(ShopPriority).filter(ShopPriority.unit_id == a.id).one()
    assert "Taken off" in said(employee_client.post(f"{HOME}priorities/{pa.id}/remove", follow_redirects=False))
    assert ids() == [b.id, c.id]
    db.expire_all()
    assert db.query(ShopPriority).count() == 3 and db.query(ShopPriority).filter(ShopPriority.removed_at.isnot(None)).count() == 1
    assert "Added" in said(mark(employee_client, a))                      # it can come back


def test_an_action_can_be_cancelled_with_a_reason(employee_client, db):
    u = mkunit(db)
    mark(employee_client, u)
    act(employee_client, u)
    action = db.query(ShopAction).one()
    assert "reason is required" in said(employee_client.post(f"{HOME}actions/{action.id}/cancel", data={"reason": ""}, follow_redirects=False))
    assert "cancelled" in said(employee_client.post(f"{HOME}actions/{action.id}/cancel", data={"reason": "Wrong car"}, follow_redirects=False))
    assert "saved" in said(act(employee_client, u, description="Detail the interior", owner="Steve"))
    assert "Owner: Steve" in flat(page(employee_client)[0])
    assert status_of(db, u) == UnitStatus.in_repair


def test_sign_in_is_required_and_admins_can_use_it_too(anon_client, admin_client, db):
    assert anon_client.get(HOME, follow_redirects=False).status_code in (302, 303, 401)
    assert anon_client.post(HOME + "mark", data={"unit_id": "1"}, follow_redirects=False).status_code in (302, 303, 401, 403)
    u = mkunit(db)
    assert "Added" in said(mark(admin_client, u))
    assert 'href="/shop/readiness/"' in admin_client.get(HOME).text


# --- Benchmark C-02B (2026-12-06) -----------------------------------------------------------------------------------

def ship(client, line, tracking, expected, quantity):
    r = client.post(f"/shop/lines/{line.id}/shipments", follow_redirects=False,
                    data={"tracking": tracking, "expected_date": expected.isoformat(), "quantity": str(quantity)})
    assert r.status_code == 303


def test_an_arrived_shipment_no_longer_makes_the_part_look_late(employee_client, db):
    from app.models.shop import ShopShipment
    u = mkunit(db)
    b3 = mkbin(db)
    mark(employee_client, u)
    order(employee_client, u, description="Front brake rotor", quantity="2")
    rotor = db.query(ShopOrderLine).one()
    first, second = date.today() - timedelta(days=5), date.today() + timedelta(days=2)
    ship(employee_client, rotor, "1ZFIRST", first, 1)
    ship(employee_client, rotor, "1ZSECOND", second, 1)
    assert f"expected {first.strftime('%b %-d')} (late)" in flat(page(employee_client)[0])     # truly late before it arrives
    s1 = db.query(ShopShipment).filter(ShopShipment.tracking == "1ZFIRST").one()
    assert receive(employee_client, rotor, 1, b3, shipment_id=str(s1.id)).status_code == 303
    text = flat(page(employee_client)[0])
    assert "1 outstanding: Front brake rotor" in text
    assert f"expected {second.strftime('%b %-d')}" in text and "(late)" not in text           # the open shipment's date
    assert "Received: 1 in Bin B3" in text


def test_a_receipt_without_a_shipment_closes_shipments_only_when_everything_shipped_arrived(employee_client, db):
    u = mkunit(db)
    b3 = mkbin(db)
    mark(employee_client, u)
    order(employee_client, u, description="Wiper blade", quantity="3")
    line = db.query(ShopOrderLine).one()
    late = date.today() - timedelta(days=3)
    ship(employee_client, line, "1ZONLY", late, 2)
    assert receive(employee_client, line, 1, b3).status_code == 303       # which shipment? not said: still possibly late
    assert "(late)" in flat(page(employee_client)[0])
    assert receive(employee_client, line, 1, b3).status_code == 303       # both shipped units have now arrived
    text = flat(page(employee_client)[0])
    assert "1 outstanding: Wiper blade" in text and "(late)" not in text and "no arrival date recorded" in text


def test_the_sales_handoff_shows_where_received_parts_are(employee_client, db):
    u = mkunit(db)
    b3 = mkbin(db)
    order(employee_client, u, description="Floor mats", quantity="1")
    line = db.query(ShopOrderLine).one()
    assert receive(employee_client, line, 1, b3).status_code == 303
    u.status = UnitStatus.frontline_ready
    db.commit()
    handoff = flat(page(employee_client)[1])
    assert "Parts received for this car: 1 in Bin B3" in handoff and f"/shop/vehicles/{u.id}" in page(employee_client)[1]

