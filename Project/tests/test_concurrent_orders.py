"""Exercise simultaneous offers, acceptance, confirmation and reconnects."""
import struct
import sys
import traceback
from pathlib import Path

from transaction_support import (
    ACCEPTED, AVAILABLE, BUYERS, COMPLETED, INVALIDATED, PENDING, RESERVED, SELLER,
    Server, decode_record, run_together,
)


def expect(label, actual, expected):
    if actual != expected:
        raise AssertionError(f"{label}: expected={expected!r} actual={actual!r}")


def concurrent_offers(buyers, items):
    """One logged-in connection per worker. Prices identify the submitting buyer."""
    def submit(buyer, item):
        price = 5000 + buyer.user_id
        offer = buyer.offer(item.item_id, price)
        expect("submitted offer", (offer.item_id, offer.buyer_id, offer.price_cents,
                                  offer.state, offer.trade_id),
               (item.item_id, buyer.user_id, price, PENDING, 0))
        return offer

    expect("one item per buyer", len(items), len(buyers))
    offers = run_together([lambda b=b, i=i: submit(b, i) for b, i in zip(buyers, items)])
    expect("unique offer IDs", len({o.offer_id for o in offers}), len(buyers))
    return offers


def single_item(seller, buyers):
    item = seller.post()
    offers = concurrent_offers(buyers, [item] * len(buyers))
    return item, offers


def ordered(offers):
    return sorted(offers, key=lambda offer: offer.offer_id)


def c01(server, seller, buyers):
    item, offers = single_item(seller, buyers)
    for buyer, offer in zip(buyers, offers):
        expect("buyer sees exactly own pending offer", buyer.records("offers", role=1), [offer])
    expect("all pages of pending offers", seller.records("offers"), ordered(offers))
    expect("item stays available", seller.records("items"), [item._replace(state=AVAILABLE)])
    expect("no sale yet", seller.records("trades"), [])
    return f"{len(offers)} distinct pending offers, available item, 0 trades"


def c02(server, seller, buyers):
    item, offers = single_item(seller, buyers)
    chosen = offers[0]
    body = struct.pack("!I", chosen.offer_id)
    first = seller.call(0x21, body)
    request_id = seller.rid
    trade = decode_record("trades", first)
    expect("reserved trade matches offer", (trade.item_id, trade.offer_id, trade.buyer_id,
           trade.price_cents, trade.seller_id, trade.state),
           (item.item_id, chosen.offer_id, chosen.buyer_id, chosen.price_cents, seller.user_id, RESERVED))
    for other in offers[1:]:
        seller.accept(other.offer_id, status=2003)
    expect("fresh duplicate request", seller.accept(chosen.offer_id), trade)
    expect("initial confirmation bits", (trade.seller_confirmed, trade.buyer_confirmed), (0, 0))
    expect("same request ID replays identical response",
           seller.call(0x21, body, request_id=request_id), first)
    expected = [chosen._replace(state=ACCEPTED, trade_id=trade.trade_id)]
    expected.extend(o._replace(state=INVALIDATED) for o in offers[1:])
    expect("all 20 offer states", seller.records("offers"), ordered(expected))
    expect("single reserved trade", seller.records("trades"), [trade])
    expect("reserved item", seller.records("items"), [item._replace(state=RESERVED)])
    return f"trade={trade.trade_id}, 1 accepted, {len(offers)-1} invalidated, replay identical"


def c03(server, seller, buyers):
    item, offers = single_item(seller, buyers)
    trade = seller.accept(offers[0].offer_id)
    buyer = buyers[0]
    done = trade._replace(state=COMPLETED, seller_confirmed=1, buyer_confirmed=1)
    replies = run_together([lambda: seller.confirm(trade.trade_id), lambda: buyer.confirm(trade.trade_id)])
    expect("two confirmation transitions", sorted(r.state for r in replies), [RESERVED, COMPLETED])
    partial = next(r for r in replies if r.state == RESERVED)
    first_party = "seller_confirmed" if replies[0] == partial else "buyer_confirmed"
    expect("first confirmation bit", partial, trade._replace(**{first_party: 1}))
    expect("second confirmation completes", next(r for r in replies if r.state == COMPLETED), done)
    for peer in (seller, buyer):
        expect("repeated confirmation", peer.confirm(trade.trade_id), done)
    buyers[1].confirm(trade.trade_id, status=2004)
    for peer in (seller, buyer):
        expect("same completed transaction", peer.records("trades"), [done])
    expect("item completed", seller.records("items"), [item._replace(state=COMPLETED)])
    return f"trade={trade.trade_id}, both bits 1, repeats stable, third party rejected (2004)"


def c04(server, seller, buyers):
    a, b = seller.post(title="商品 A"), seller.post(title="商品 B")
    half = len(buyers) // 2
    offers = concurrent_offers(buyers, [a] * half + [b] * half)
    ta = seller.accept(offers[0].offer_id)
    expect("item B still available", seller.records("items"), [a._replace(state=RESERVED), b])
    expect("item B offers untouched", seller.records("offers", item=b.item_id), ordered(offers[half:]))
    expect("no item B trade yet", seller.records("trades", item=b.item_id), [])
    a_offers = seller.records("offers", item=a.item_id)
    tb = seller.accept(offers[half].offer_id)
    expect("distinct trades", len({ta.trade_id, tb.trade_id}), 2)
    for index, item, trade in [(0, a, ta), (half, b, tb)]:
        pick = offers[index]
        expect("trade linked to correct item, buyer and offer",
               (trade.item_id, trade.offer_id, trade.buyer_id, trade.price_cents, trade.state),
               (item.item_id, pick.offer_id, buyers[index].user_id, pick.price_cents, RESERVED))
        expect("one trade per item", seller.records("trades", item=item.item_id), [trade])
    expect("initial confirmation bits", (tb.seller_confirmed, tb.buyer_confirmed), (0, 0))
    partial = tb._replace(seller_confirmed=1)
    expect("seller confirms before disconnect", seller.confirm(tb.trade_id), partial)
    buyers[half].close()
    buyers[half] = server.relogin(BUYERS[half])
    expect("relogin preserves trade and bits", buyers[half].records("trades"), [partial])
    run_together([lambda: buyers[half].confirm(tb.trade_id), lambda: seller.confirm(tb.trade_id)])
    done = tb._replace(state=COMPLETED, seller_confirmed=1, buyer_confirmed=1)
    expect("seller sees both trades", seller.records("trades"), [ta, done])
    expect("states isolated", seller.records("items"), [a._replace(state=RESERVED), b._replace(state=COMPLETED)])
    expect("item A offers untouched", seller.records("offers", item=a.item_id), a_offers)
    for index, peer in enumerate(buyers):
        own = {0: [ta], half: [done]}.get(index, [])
        expect("buyer sees only own trade", peer.records("trades"), own)
    return f"{len(offers)} offers across 2 items, 2 isolated trades, restored buyer confirmed"


GROUPS = [
    ("C01", "concurrent offers", "20 pending, no sale", c01),
    ("C02", "accept conflict and replay", "one reserved trade", c02),
    ("C03", "concurrent and duplicate confirmation", "one completed trade", c03),
    ("C04", "relogin and item isolation", "two isolated trades", c04),
]


def main(binary):
    passed = 0
    for name, action, goal, scenario in GROUPS:
        clients = 0
        try:
            with Server(binary) as server:
                seller = server.peer(SELLER)
                clients += 1
                buyers = []
                for username in BUYERS:
                    buyers.append(server.peer(username))
                    clients += 1
                actual = scenario(server, seller, buyers)
        except Exception as error:
            print(f"[{name}] clients={clients} action={action} expected={goal} actual={error} FAIL", flush=True)
            traceback.print_exc()
        else:
            print(f"[{name}] clients={clients} action={action} expected={goal} actual={actual} PASS", flush=True)
            passed += 1
    print(f"SUMMARY passed={passed}/{len(GROUPS)}", flush=True)
    return 0 if passed == len(GROUPS) == 4 else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: test_concurrent_orders.py TEST_SERVER")
    sys.exit(main(Path(sys.argv[1])))
