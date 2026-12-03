"""Tests for the retailer and carrier email parsers.

Every email here is synthetic: just enough markup to walk each parser's
branches. Real saved emails stay in the gitignored .data/fixtures folder and
are checked with scripts/run_parsers.py.
"""
from __future__ import annotations

from typing import Any

import pytest

from custom_components.tracking_numbers import parsers_list
from custom_components.tracking_numbers.const import (
    EMAIL_ATTR_BODY,
    EMAIL_ATTR_DATE,
    EMAIL_ATTR_FROM,
    EMAIL_ATTR_SUBJECT,
)

PARSERS = {parser.__name__: parser for _, _, parser in parsers_list.parsers}


def links(*hrefs: str) -> str:
    """Anchors for each href (each twice, to hit the dedupe), plus one without href."""
    anchors = "".join(f'<a href="{href}">Track</a><a href="{href}">Track</a>' for href in hrefs)
    return f"<html><body><a>no link</a>{anchors}</body></html>"


def numbers(result: list[Any]) -> list[str]:
    """Tracking numbers out of a parser result (strings or dicts)."""
    return [item["tracking_number"] if isinstance(item, dict) else item for item in result]


def email(body: str, subject: str = "", sender: str = "", date: str | None = None) -> dict[str, Any]:
    """An email dict the way the coordinator hands it to parsers."""
    return {
        EMAIL_ATTR_FROM: sender,
        EMAIL_ATTR_SUBJECT: subject,
        EMAIL_ATTR_BODY: body,
        EMAIL_ATTR_DATE: date,
    }


# (parser, subject, body, expected tracking numbers)
CASES: list[tuple[str, str, str, list[str]]] = [
    ("parse_zazzle", "", links("https://www.zazzle.com/t?trackNums=ZZ123"), ["ZZ123"]),
    ("parse_western_digital", "", links("https://wd.com/t?tracknum=WD123"), ["WD123"]),
    ("parse_sylvane", "", links("https://fedex.com/t?trknbr=SY123"), ["SY123"]),
    ("parse_swiss_post", "", links("https://post.ch/t?formattedParcelCodes=99123"), ["99123"]),
    ("parse_prusa", "", links("https://fedex.com/t?trknbr=PR123"), ["PR123"]),
    ("parse_paypal", "", links("https://paypal.com/t?origTrackNum=PP123"), ["PP123"]),
    ("parse_nintendo", "", links("https://ups.com/t?trackNums=NI123"), ["NI123"]),
    ("parse_monoprice", "", links("https://ups.com/t?TRK=MO123&x=1"), ["MO123"]),
    ("parse_manta_sleep", "", links("https://ups.com/t?trackingnumber=MS123"), ["MS123"]),
    ("parse_bh_photo", "", links("https://fedex.com/t?tracknumbers=BH123"), ["BH123"]),
    ("parse_timeless", "", links("https://usps.com/TrackConfirmAction.action?tLabels=TL123"), ["TL123"]),
    (
        "parse_guitar_center",
        "",
        "<table><tr><td>Tracking: <a>GC123</a></td><td>Tracking: <a>GC123</a></td></tr></table>",
        ["GC123"],
    ),
    ("parse_dhl", "", '<a href="x?idc=DH123">a</a><a href="x?idc=DH123">b</a>', ["DH123"]),
    ("parse_hue", "", "tracking number is: HU123<br>tracking number is: HU123<br>", ["HU123"]),
    ("parse_sony", "", "x?tracking_numbers=SO123&a x?tracking_numbers=SO123&b", ["SO123"]),
    ("parse_bespoke_post", "", "Tracking Number BP123 and Tracking Number BP123 again", ["BP123"]),
    ("parse_adafruit", "", "Delivery Confirmation ID is AF123 and Delivery Confirmation ID is AF123 ", ["AF123"]),
    ("parse_gamestop", "", "tracking_numbers=12345 tracking_numbers=12345", ["12345"]),
    (
        "parse_reolink",
        "",
        links("https://ups.com/t?trackNums=RL1", "https://usps.com/t?qtc_tLabels1=RL2"),
        ["RL1", "RL2"],
    ),
    (
        "parse_dollar_shave_club",
        "",
        '<a href="x">no title</a>'
        '<a title="Other" href="x?x=NO%7c">o</a>'
        '<a title="Track Package" href="t?x=DS123%7cy">t</a>'
        '<a title="Track Package" href="t?x=DS123%7cy">t</a>',
        ["DS123"],
    ),
    (
        "parse_adam_and_eve",
        "",
        '<a href="x">12345678901234567890123456</a>'
        '<a href="t?trackingnumber=12345678901234567890123499"></a>'
        '<a href="t?trackingnumber=12345678901234567890123456">12345678901234567890123456</a>',
        ["12345678901234567890123456", "12345678901234567890123499"],
    ),
    (
        "parse_rockauto",
        "",
        links("https://fedex.com/t?tracknumbers=RA1", "https://ups.com/t?trknbr=RA2", "https://x.com"),
        ["RA1", "RA2"],
    ),
    (
        "parse_nuleaf",
        "",
        '<a>none</a><a href="x/emailtrk/1">NL123</a><a href="x/emailtrk/2">NL123</a>'
        '<a href="x/emailtrk/3"></a><a href="x/other">skip</a>',
        ["NL123"],
    ),
    (
        "parse_lowes",
        "Your order #55512 shipped",
        '<span>Tracking # <a href="https://lowes.com/t/1">track</a></span><span>other</span>',
        ["55512"],
    ),
    (
        "parse_groupon",
        "",
        '<a>none</a><a href="g/track_order/1">here</a><a href="g/track_order/2">GR123</a>'
        '<a href="g/track_order/3">GR123</a><a href="g/other">x</a>',
        ["GR123"],
    ),
    (
        "parse_google_express",
        "",
        '<div><img alt="UPS"><a href="x">1ZGE</a></div><div><img alt="UPS"><a href="x">1ZGE</a></div>'
        '<div><img alt="UPS"></div><div><img alt="FedEx"></div>',
        ["1ZGE"],
    ),
    (
        "parse_wyze",
        "",
        links("https://wyze.com/t?tracking_numbers=WY1&a") + "raw tracking_numbers=WY2&b",
        ["WY1", "WY2"],
    ),
    (
        "parse_pledgebox",
        "",
        "<table><tr><td>123456789012</td><td>123456789012</td><td></td><td>x</td></tr></table>"
        "9400111899223344556677 9400111899223344556677",
        ["123456789012", "9400111899223344556677"],
    ),
    (
        "parse_best_buy",
        "",
        '<a>none</a><a href="bb/shipment/tracking/1"> BB123 </a><a href="bb/shipment/tracking/1">BB123</a>'
        '<a href="bb/shipment/tracking/2"></a><a href="bb/other">x</a>',
        ["BB123"],
    ),
    (
        "parse_costway",
        "Shipped",
        "<p>Tracking Number: CW12345678</p><p>Tracking Number:=\nCW12345678</p>",
        ["CW12345678"],
    ),
    (
        "parse_cradlewise",
        "Shipped",
        "UPS tracking number: 1Z999AA10123456784 and UPS tracking number: 1z999aa10123456784",
        ["1Z999AA10123456784"],
    ),
    ("parse_cradlewise", "Shipped", "1z999aa10123456784", ["1Z999AA10123456784"]),
    (
        "parse_walmart",
        "Shipped",
        '<a href="https://w-mt.co/abc">123456789012</a><a href="https://w-mt.co/abc">123456789012</a>'
        '<a href="https://w-mt.co/def">Track</a><a href="https://other.com">123456789012</a>',
        ["123456789012"],
    ),
]

CASES += [
    (
        "parse_usps",
        "",
        links("https://usps.com/t?selectedTrckNum=9400A&x", "https://usps.com/t?tLabels=9400B&x"),
        ["9400A", "9400B"],
    ),
    (
        "parse_newegg",
        "",
        links("https://newegg.com/t?TrackingNumber=NE1&x")
        + "<strong></strong><strong>Order</strong>"
        "<strong>Tracking Number: <a>NE2</a><a></a><a>NE2</a></strong>",
        ["NE1", "NE2"],
    ),
    (
        "parse_ali_express",
        "",
        "<p></p><p>TRACKING NUMBER :AE1.</p><p>TRACKING NUMBER :AE1.</p>"
        + links("https://aliexpress.com/o?orderId=8001&x", "https://notice.aliexpress.com/x?a=1&o_ids=8002&b", "https://x.com/"),
        ["AE1", "8001", "8002"],
    ),
    (
        "parse_target",
        "",
        "<p></p><p>Target Local Delivery (TLMD) Tracking # TL1</p><p>Target Local Delivery (TLMD) Tracking # TL1</p>"
        "<p>United Parcel Service Tracking # 1Z999AA10123456784</p>"
        "<p>United Parcel Service Tracking # 1Z999AA10123456784</p><p>nothing</p>",
        ["TL1", "1Z999AA10123456784"],
    ),
    (
        "parse_giri_designs",
        "Shipped",
        '<p>FedEx tracking number: <a href="https://s/_t/1">123456789012</a></p>'
        '<p>FedEx tracking number: <a href="https://s/_t/1">123456789012</a></p>'
        '<p>Tracking number: <a href="https://s/_t/2">999999999999</a></p>'
        '<p>Reference <a href="https://s/x">555555555555</a></p>'
        '<p><a href="https://s/y">Shop</a></p>',
        ["123456789012", "999999999999"],
    ),
    (
        "parse_switchbot",
        "",
        "<p>Tracking number:=\nSB123ABC</p><p>Tracking number: SB123ABC</p>",
        ["SB123ABC"],
    ),
    ("parse_switchbot", "", "123456789012", ["123456789012"]),
    (
        "parse_inovelli",
        "Shipped",
        '<a href="s">9400111899223344556677</a><a href="s">9400111899223344556677</a>'
        '<a href="s">1Z999AA10123456784</a><a href="s">Shop</a><a></a>',
        ["9400111899223344556677", "1Z999AA10123456784"],
    ),
    (
        "parse_inovelli",
        "Shipped",
        "<p>FedEx tracking number: 123456789012 and DHL tracking number - JD0123456789</p>",
        ["123456789012", "JD0123456789"],
    ),
    (
        "parse_amazon_de",
        "Shipped",
        "Order: #302-111\n"
        '<a href="https://amazon.de/t/1">Track your package</a><a href="https://amazon.de/t/1">Track your package</a>'
        '<a href="x">Other</a>',
        ["302-111"],
    ),
    (
        "parse_amazon_de",
        "Your Amazon.de order of 302-222 has been dispatched!",
        '<a href="https://amazon.de/t/2">Track your package</a>',
        ["302-222"],
    ),
    ("parse_amazon_de", "Hello", "<p>nothing</p>", []),
    (
        "parse_canada_post",
        "Delivered: TRACKING 1234567890123456",
        links(
            "https://canadapost.ca/t?searchFor=1234567890123456",
            "https://canadapost.ca/t?p1=rn123456789ca",
            "https://canadapost.ca/t?p1=short",
        ),
        ["1234567890123456", "RN123456789CA"],
    ),
    (
        "parse_canada_post",
        "Your parcel",
        "<p>Tracking number: 1111222233334444</p>",
        ["1111222233334444"],
    ),
]

CASES += [
    (
        "parse_amazon",
        "Your Amazon.com order #111-2223334-4445556 has shipped",
        '<a href="https://amazon.com/t/1">Track package</a><a href="https://amazon.com/t/1">Track package</a><a>Other</a>',
        ["111-2223334-4445556"],
    ),
    (
        "parse_amazon",
        "Your AmazonSmile order #111-0000000-0000001 has shipped",
        '<a href="https://amazon.com/t/2">Track package</a>',
        ["111-0000000-0000001"],
    ),
    (
        "parse_amazon",
        "Shipped: \"Widget\"",
        'Order # <b>112-1234567-7654321</b><a href="https://amazon.com/t/3">Track package</a>',
        ["112-1234567-7654321"],
    ),
    ("parse_amazon", "Delivered: thing", "<p>no order here</p>", []),
    ("parse_amazon", "Your receipt", "<p>Order # 112-1234567-7654321</p>", []),
    (
        "parse_fedex",
        "FedEx Shipment 111111111111: Your package is on its way",
        links(
            "https://fedex.com/t?tracknumbers=222222222222&cntry=US",
            "https://fedex.com/t?trknbr=333333333333,444444444444",
            "https://fedex.com/t?tracknumbers=abc&x",
        ),
        ["222222222222", "333333333333", "444444444444", "111111111111"],
    ),
    ("parse_fedex", "Delivered", "<p>Package 555555555555 was delivered</p>", ["555555555555"]),
    (
        "parse_navimow",
        "A shipment from order #1001 is on the way",
        "<p>US-FedEx Ground-WH tracking number: 777777777777</p>"
        "<p>Tracking number: 1Z999AA10123456784</p><p>Tracking number: 9400111899223344556677</p>"
        "<p>Tracking number: ABCDEFGHIJKL</p><p>Tracking number: 777777777777</p><p>Tracking number: AB12345678CD</p>",
        ["777777777777", "1Z999AA10123456784", "9400111899223344556677", "AB12345678CD"],
    ),
    ("parse_navimow", "Delivered", "<p>Your package 1Z999AA10123456784 arrived</p>", ["1Z999AA10123456784"]),
    (
        "parse_loog_guitars",
        "",
        '<a href="https://track.shipveho.com/#/trackingId/VEHO1234">t</a>'
        '<a href="https://track.shipveho.com/#/trackingId/VEHO1234">t</a>'
        '<p>Other tracking number: <a href="https://x">OTHER5678</a></p>'
        '<p>Reference <a href="https://y">REF12345678</a></p><a href="https://z">Shop</a>',
        ["VEHO1234", "OTHER5678"],
    ),
    (
        "parse_etsy",
        "Your Etsy order #12345 shipped",
        '<a href="x">Other</a><a>Track package</a><a href="https://etsy.com/t?a=3D1&b=\n2">Track package</a>',
        ["12345"],
    ),
    ("parse_etsy", "Shipped", '<p>Order # 67890</p><a>Track package</a>', []),
    ("parse_etsy", "Hello", "<p>nothing</p>", []),
    (
        "parse_mixbook",
        "Your order #42 shipped",
        '<a href="https://x.com/?a=b">x</a><a href="https://www.mixbook.com/my/shipments/abc?oid=777">Track</a>',
        ["777"],
    ),
    (
        "parse_mixbook",
        "Your order #42 shipped",
        '<a href="https://x.com/">x</a> see https://www.mixbook.com/my/shipments/def',
        ["42"],
    ),
    ("parse_mixbook", "Shipped", "<p>see https://www.mixbook.com/my/shipments/ghi</p>", []),
    ("parse_mixbook", "Shipped", "<p>nothing</p>", []),
]

CASES += [
    (
        "parse_stride_rite",
        "Your order SR12345 has shipped",
        '<a href="https://striderite.com/account/orders/1">View your order</a><a href="">x</a>'
        "<p>UPS tracking number: 1Z999AA10123456784</p><p>UPS tracking number: 1Z999AA10123456784</p>",
        ["1Z999AA10123456784"],
    ),
    (
        "parse_stride_rite",
        "Shipped",
        "<p>Order #SR777</p><p>1Z999AA10123456784</p>",
        ["1Z999AA10123456784"],
    ),
    (
        "parse_alibaba",
        "Your order is on its way",
        '<a href="https://biz.alibaba.com/ta/detail.htm?x=1&orderId=123456789012">Order</a>'
        "<p>1Z999AA10123456784 and 1Z999AA10123456784</p>",
        ["1Z999AA10123456784"],
    ),
    (
        "parse_alibaba",
        "Order (123456789012) has shipped",
        '<a href="https://other">x</a><p>nothing yet</p>',
        ["123456789012"],
    ),
    ("parse_alibaba", "Message from seller", "<p>Hi</p>", []),
    (
        "parse_smartwings",
        "A shipment from order #1234 is on the way",
        "<p>UPS® tracking number: 1Z999AA10123456784</p><p>Tracking number: 9400111899223344556677</p>"
        "<p>Tracking number: ABCDEFGHIJK</p><p>Tracking number: 1Z999AA10123456784</p><p>Tracking number: X123456789</p>",
        ["1Z999AA10123456784", "9400111899223344556677", "X123456789"],
    ),
    ("parse_smartwings", "Delivered", "<p>Your package 1Z999AA10123456784</p>", ["1Z999AA10123456784"]),
    ("parse_smartwings", "Order #5678 confirmed", "<p>Thanks</p>", ["5678"]),
    ("parse_smartwings", "Newsletter", "<p>Sale</p>", []),
    (
        "parse_steiff",
        "Your order is on the way",
        '<a href="https://tools.usps.com/go?tLabels=9400111899223344556677">t</a>'
        '<a href="https://tools.usps.com/go?tLabels=9400111899223344556677">t</a>'
        '<a href="https://steiff.com/">shop</a>',
        ["9400111899223344556677"],
    ),
    (
        "parse_steiff",
        "Your order has shipped",
        '<a href="https://www.ups.com/track">Track</a><p>1Z999AA10123456784</p>',
        ["1Z999AA10123456784"],
    ),
    ("parse_steiff", "Your order has shipped", "<p>1Z999AA10123456784</p>", ["1Z999AA10123456784"]),
    (
        "parse_steiff",
        "Update",
        '<p>Your order #12345678 was forwarded to our shipping partner</p><a href="https://fedex.com/x">t</a>',
        ["12345678"],
    ),
    ("parse_steiff", "Update", "<p>Your order #12345678 was forwarded to our shipping partner</p>", []),
    ("parse_steiff", "Welcome", "<p>Hi</p>", []),
    (
        "parse_sparkfun",
        "Your order has shipped",
        '<a href="mailto:x">mail</a><a href="https://sparkfun.com/tracking/1">Tracking</a>'
        '<a href="https://ups.com/t?n=1Z999AA10123456784">1Z999AA10123456784</a>'
        "<p>1Z999AA10123456784 and 9400111899223344556677</p>",
        ["1Z999AA10123456784", "9400111899223344556677"],
    ),
    (
        "parse_sparkfun",
        "Ship Notification",
        "<p>Tracking Number: LX123456789012CN</p>",
        ["LX123456789012CN"],
    ),
    ("parse_sparkfun", "Ship Notification", "<p>Tracking Number: pending</p>", []),
    ("parse_sparkfun", "Ship Notification", "<p>Thanks</p>", []),
    ("parse_sparkfun", "Receipt", "<p>1Z999AA10123456784</p>", []),
]

CASES += [
    (
        "parse_wayfair",
        "Your order is on the way",
        "<p>Order Number 1234567890</p>"
        '<a href="https://wayfair.com/other">x</a><a href="https://wayfair.com/track_package?a">Track</a>'
        '<a href="https://wayfair.com/track-package?b">Track</a>',
        ["1234567890"],
    ),
    (
        "parse_wayfair",
        "Track your package",
        '<a href="https://wayfair.com/track_package?order_id=3D555">Track</a>',
        ["555"],
    ),
    (
        "parse_wayfair",
        "Has shipped",
        '<a href="https://wayfair.com/track_package?order_id=666">Track</a>',
        ["666"],
    ),
    (
        "parse_wayfair",
        "Has shipped",
        '<a href="https://wayfair.com/track_package?x">Track</a><a href="https://wayfair.com/o?order_id=3D777">Order</a>',
        ["777"],
    ),
    ("parse_wayfair", "Has shipped", '<a href="https://wayfair.com/track_package?x">Track</a>', []),
    ("parse_wayfair", "Sale", "<p>nothing</p>", []),
    (
        "parse_dsw",
        "",
        '<a href="https://dsw.com/x">shop</a>'
        '<a href="https://t.dsw.com/ftracking/fedex/?tracking_numbers=3D111111111111">t</a>'
        '<a href="https://t.dsw.com/ftracking/lasership/?tracking_numbers=3DLS1">t</a>'
        '<a href="https://t.dsw.com/x/?tracking_numbers=3D111111111111">t</a>',
        ["111111111111", "LS1"],
    ),
    ("parse_dsw", "", "<p>see tracking_numbers%3D222222222222&amp;x</p>", ["222222222222"]),
    (
        "parse_ubiquiti",
        "A shipment from order #1001 is on the way",
        '<a>x</a><a href="https://shop.example/12345678901234567890123456/orders/abc">Order</a>',
        ["1001"],
    ),
    (
        "parse_ubiquiti",
        "Order US123 confirmed",
        '<a href="https://store.ui.com/us/en/other">x</a><a href="https://store.ui.com/us/en/order/5">Order</a>',
        ["US123"],
    ),
    (
        "parse_ubiquiti",
        "Order US124 shipped",
        '<a href="https://account.ui.com/x">x</a><a href="https://account.ui.com/orders/5">Order</a>',
        ["US124"],
    ),
    ("parse_ubiquiti", "Order US125 shipped", '<a href="https://ui.com/">x</a>', []),
    ("parse_ubiquiti", "Hello", "<p>x</p>", []),
    (
        "parse_moen",
        "Your Moen order 778899 has shipped",
        '<a href="https://moen.com/x">shop</a>'
        '<a href="https://tools.usps.com/go/TrackConfirmAction?qtc_tLabels1">9400111899223344556677</a>',
        ["9400111899223344556677"],
    ),
    (
        "parse_moen",
        "Your Moen order 778899 has shipped",
        '<a href="https://tools.usps.com/go/TrackConfirmAction?x=1">Track</a>',
        ["778899"],
    ),
    ("parse_moen", "Your Moen order 778899 has shipped", "<p>no links</p>", []),
    ("parse_moen", "Welcome", "<p>x</p>", []),
    (
        "parse_smartest_house",
        "",
        '<p>Tracking 9400 1118 9922 3344 5566 77 shipped</p>'
        '<a href="https://x?tracking_number=123456789012">123456789012</a>'
        "<a href=3D\"https://ups.com/t?n=3D1Z999AA10123456784\">1Z999AA10123456784</a><a></a>=\n",
        ["9400111899223344556677", "1Z999AA10123456784", "123456789012"],
    ),
]

CASES += [
    (
        "parse_chewy",
        "",
        '<a href="https://www.chewy.com/app/account/order-details/track?orderId=111&amp;packageId=222&amp;utm=x">t</a>'
        '<a href="https://www.chewy.com/app/account/order-details/track?orderId=111&amp;packageId=222">t</a>'
        '<a href="https://www.chewy.com/app/account/order-details/track?utm=1">t</a>',
        ["111-222", "https://www.chewy.com/app/account/order-details/track?utm=1"],
    ),
    ("parse_chewy", "", "<p>Order # 333</p><p>Order #333</p><p>Order # 444</p>", ["333", "444"]),
    ("parse_chewy", "", "<p>Thanks</p>", []),
    (
        "parse_house_of_noa",
        "",
        '<a href="https://ups.com/t?tracknums%3D1Z999AA10123456784">t</a>'
        '<a href="https://ups.com/t?tracknums%3DBADNUMBER">t</a>'
        '<a href="https://noa.com/">shop</a><a href="">x</a>'
        "<p>1Z999AA10123456784 and 1Z999AA10123456799</p>",
        ["1Z999AA10123456784", "1Z999AA10123456799"],
    ),
    (
        "parse_tcgplayer",
        "Your order has shipped",
        '<a href="https://store.tcgplayer.com/myaccount/orderhistory?SearchString=ABC-123">Order</a>'
        "<a>Track Your Package - 9400111899223344556677</a>"
        '<a href="https://shipment.co/track/XYZ987">Track</a>'
        '<a href="https://shipment.co/track/XYZ987">Track</a>',
        ["9400111899223344556677", "XYZ987"],
    ),
    (
        "parse_tcgplayer",
        "Order Number: DEF-456",
        "<p>Shipped via 1Z999AA10123456784</p>",
        ["1Z999AA10123456784"],
    ),
    (
        "parse_tcgplayer",
        "Your TCGplayer order has shipped",
        '<a href="https://store.tcgplayer.com/myaccount/orderhistory?SearchString=GHI-789">Order</a>',
        ["GHI-789"],
    ),
    ("parse_tcgplayer", "Hello", "<p>nothing</p>", []),
]

CASES += [
    (
        "parse_ebay",
        "",
        "<style>Tracking number</style>"
        "<div>Tracking number: <a href='x'>9400111899223344556677</a></div>"
        "<div>Tracking number: <a href='x'>9400111899223344556677</a></div>"
        "<div>Tracking number: <a href='x'>ABCDEFGHIJKL</a></div>"
        "<div>Tracking number: <a href='x'>NOPE</a></div>"
        "<div>Tracking number: <a href='x'></a></div>"
        "<div>Tracking number: <span>none</span></div>",
        ["9400111899223344556677"],
    ),
    ("parse_ebay", "", "<p>Tracking number: 1Z999AA10123456784</p>", ["1Z999AA10123456784"]),
    (
        "parse_ebay",
        "",
        "<p>Order number: 12-34567-89012</p><p>Order number: 12-34567-89012</p><p>Order number: 98-76543-21098</p>"
        '<a href="https://ebay.com/other">x</a><a href="https://order.ebay.com/ord/vod/FetchOrderDetails?x">Track package</a>',
        ["12-34567-89012"],
    ),
    ("parse_ebay", "", "<p>Order number: 12-34567-89012</p>", ["12-34567-89012"]),
    ("parse_ebay", "", "<p>Thanks for shopping</p>", []),
    (
        "parse_thrift_books",
        "Your order shipped",
        '<a href="https://shop.com/x">shop</a><a>none</a>'
        '<a href="https://thriftbooks.narvar.com/a">Help</a>'
        '<a href="https://thriftbooks.narvar.com/longer-link">More</a>'
        '<a href="https://thriftbooks.narvar.com/b">Tracking</a>'
        '<a href=3D"https://spmailtechno.com/c=\n">Track my package</a>'
        "<p>9400111899223344556677</p><p>Order #: 123456</p>"
        "<p>Track Package Nov 14, 2026</p>",
        ["9400111899223344556677", "123456"],
    ),
    (
        "parse_thrift_books",
        "Your order shipped",
        "<p>Order Number</p><!-- 999999 --><style>.a{width:888888px}</style><p>7654321</p>"
        "<p>Track Package soon</p><p>Track Package Nov 15</p>",
        ["7654321"],
    ),
    ("parse_thrift_books", "Your order shipped", "<p>Order Number: TB12AB34CD</p>", ["TB12AB34CD"]),
    ("parse_thrift_books", "Your order shipped", "<p>No numbers here</p>", []),
]

CASES += [
    (
        "parse_home_depot",
        "",
        "<p>Order # WE12345678</p>"
        '<a href="https://link.order.homedepot.com/x?foo=1&amp;tracking=1Z999AA10123456784">Track</a>'
        '<a href="https://link.order.homedepot.com/x?tracking=nope">Track</a>'
        '<a href=3D"https://example.com/t=\n?a=3Db">9400 1118 9922 3344 5566 77 more</a>'
        '<a href="https://example.com/q">1Z999 AA1 0123456799 , x</a><a>no href</a>'
        "<p>Tracking Number: 1Z999AA10123456784</p>"
        "<p>Tracking number: 123456789, 1Z999AA10123456800 extra, , pending</p>",
        ["1Z999AA10123456784", "9400111899223344556677", "1Z999AA10123456799", "123456789", "1Z999AA10123456800"],
    ),
    ("parse_home_depot", "", "<p>Order # WE1 and Tracking ID: shortone</p>", []),
    (
        "parse_litter_robot",
        "",
        '<a href="https://ups.com/track">1Z999AA10123456784</a>'
        '<a href="https://shop.com/">9400 1118 9922 3344 5566 77</a>'
        '<a href="https://shop.com/"></a>'
        "<div><p>Tracking Number</p><p>1Z999AA10123456799 , end</p></div>"
        "<p>1Z999AA10123456784</p>",
        ["1Z999AA10123456784", "9400111899223344556677", "1Z999AA10123456799"],
    ),
    ("parse_litter_robot", "", "Tracking number 1Z999AA10123456784", ["1Z999AA10123456784"]),
    ("parse_litter_robot", "", "<p>Your order 1Z999 AA10123456784 shipped</p>", ["1Z999AA10123456784"]),
]

CASES += [
    # links() repeats each anchor and adds one without an href
    ("parse_ups", "", links("https://www.ups.com/track?tracknum=1Z999AA10123456784&x=1"), ["1Z999AA10123456784"]),
    (
        "parse_moen",
        "Your Moen order 778899 has shipped",
        '<a href="">empty</a>'
        '<a href="https://tools.usps.com/go/TrackConfirmAction?qtc_tLabels1=OLD">9400111899223344556677</a>',
        ["9400111899223344556677"],
    ),
    (
        "parse_generic",
        "",
        "<p>1Z999AA10123456784 and 9400111899223344556677</p>",
        ["1Z999AA10123456784", "9400111899223344556677"],
    ),
    (
        "parse_thrift_books",
        "Your order shipped",
        '<a href=\'3D"https://thriftbooks.narvar.com/t"\'>Track my package</a>'
        "<p>9400111899223344556677</p><p>again 9400111899223344556677</p>",
        ["9400111899223344556677"],
    ),
    (
        "parse_thrift_books",
        "Your order shipped",
        "<p>Your order number is below</p><p>Thanks</p><!-- 111111 -->"
        "<style>.a{color:#888888;}</style><p>Ref 7654321</p>",
        ["7654321"],
    ),
]

EMPTY_BODY_PARSERS = ["parse_home_depot", "parse_litter_robot", "parse_thrift_books", "parse_chewy", "parse_house_of_noa", "parse_tcgplayer", "parse_dsw", "parse_smartest_house", "parse_stride_rite", "parse_alibaba", "parse_smartwings", "parse_steiff", "parse_sparkfun", "parse_navimow", "parse_mixbook", "parse_costway", "parse_cradlewise", "parse_walmart", "parse_giri_designs", "parse_inovelli"]


@pytest.mark.parametrize(("parser", "subject", "body", "expected"), CASES)
def test_parser(parser: str, subject: str, body: str, expected: list[str]) -> None:
    """Each parser finds the tracking numbers in its email."""
    assert numbers(PARSERS[parser](email=email(body, subject))) == expected


@pytest.mark.parametrize("parser", EMPTY_BODY_PARSERS)
def test_parser_empty_body(parser: str) -> None:
    """Parsers that check for an empty body return nothing."""
    assert PARSERS[parser](email=email("")) == []


def test_georgia_power_usage() -> None:
    """The Georgia Power parser reads usage figures, not tracking numbers."""
    body = (
        "<table><tr><td>Yesterday's Energy</td><td> 20 kWh </td>"
        "<td>Yesterday's estimated cost</td><td> $3 </td>"
        "<td>Monthly Energy</td><td> 400 kWh </td>"
        "<td>Monthly estimated cost</td><td> $60 </td></tr></table>"
    )
    assert PARSERS["parse_georgia_power"](email=email(body)) == [
        {"yesterday_use": "20 kWh", "yesterday_cost": "$3", "monthly_use": "400 kWh", "monthly_cost": "$60"}
    ]


def test_moen_decodes_bytes() -> None:
    """Moen bodies may arrive as bytes or decode to nothing."""
    from custom_components.tracking_numbers.parsers.moen import _decode_body

    assert _decode_body(None) == ""
    assert _decode_body(b"caf=C3=A9") == "café"
    assert _decode_body("=\n") == "=\n"
    assert _decode_body(b"=\n") == "=\n"


def test_house_of_noa_helpers() -> None:
    """Tracking numbers normalize to UPS format or nothing."""
    from custom_components.tracking_numbers.parsers.house_of_noa import (
        _normalize_tracking_number,
    )

    assert _normalize_tracking_number("") == ""
    assert _normalize_tracking_number("--") == ""
    assert _normalize_tracking_number("1z999aa1-0123456784") == "1Z999AA10123456784"


def test_chewy_rejects_foreign_links() -> None:
    """Only chewy.com /track links become entries."""
    from custom_components.tracking_numbers.parsers.chewy import _entry_from_link

    assert _entry_from_link("https://example.com/track?orderId=1") is None
    assert _entry_from_link("https://www.chewy.com/app/orders?orderId=1") is None


def test_home_depot_helpers() -> None:
    """Home Depot candidate extraction tolerates blanks and foreign links."""
    from custom_components.tracking_numbers.parsers import home_depot

    assert home_depot._extract_order_numbers("") == set()
    assert home_depot._extract_from_link("https://example.com/?tracking=1Z999AA10123456784") is None
    assert home_depot._extract_tracking_candidates("", require_label=True) == ()
    assert home_depot._normalize_tracking_candidate("") is None


def test_litter_robot_helpers() -> None:
    """Litter-Robot matching tolerates blanks."""
    from custom_components.tracking_numbers.parsers import litter_robot

    assert litter_robot._extract_tracking_numbers("") == []
    assert litter_robot._matches_tracking("") is False


def test_thrift_books_unquotes_href() -> None:
    """A quoted-printable 3D"..." href is unwrapped before it's used."""
    result = PARSERS["parse_thrift_books"](
        email=email(
            '<a href=\'3D"https://thriftbooks.narvar.com/t"\'>Track my package</a>'
            "<p>9400111899223344556677</p>"
        )
    )
    assert result[0]["link"] == "https://thriftbooks.narvar.com/t"


def test_retailer_display_name() -> None:
    """Known slugs get their display name, others are title-cased."""
    assert parsers_list.retailer_display_name("") == "Unknown"
    assert parsers_list.retailer_display_name("bh_photo") == "B&H Photo"
    assert parsers_list.retailer_display_name("some-shop_name") == "Some Shop Name"


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        (None, None),
        ("   ", None),
        ("https://www.ups.com/track?x=1", "UPS"),
        ("tools.usps.com/go/TrackConfirmAction", "USPS"),
        ("https://example.com/track", None),
    ],
)
def test_carrier_from_link(link: str | None, expected: str | None) -> None:
    """The carrier is read off the tracking link's host or path."""
    assert parsers_list._carrier_from_link(link) == expected


@pytest.mark.parametrize(
    ("group", "email_domain", "carrier", "link"),
    [
        # A tracking "number" that is really a link
        (
            {"tracking_number": "https://www.fedex.com/fedextrack/?x=1"},
            "",
            "FedEx",
            "https://www.fedex.com/fedextrack/?x=1",
        ),
        # Carrier from the link the parser found
        (
            {"tracking_number": "ABC123", "link": "https://tools.usps.com/go/x"},
            "shop.example",
            "USPS",
            "https://tools.usps.com/go/x",
        ),
        # Carrier from the sending domain
        ({"tracking_number": "ABC123"}, "ups.com", "UPS", "https://www.ups.com/track?loc=en_US&tracknum=ABC123"),
        # Carrier from the number's shape
        (
            {"tracking_number": "9400111899223344556677"},
            "",
            "USPS",
            "https://tools.usps.com/go/TrackConfirmAction?qtc_tLabels1=9400111899223344556677",
        ),
        (
            {"tracking_number": "1Z999AA10123456784"},
            "",
            "UPS",
            "https://www.ups.com/track?loc=en_US&tracknum=1Z999AA10123456784",
        ),
        (
            {"tracking_number": "123456789012"},
            "",
            "FedEx",
            "https://www.fedex.com/apps/fedextrack/?tracknumbers=123456789012",
        ),
        # Digit runs no carrier regex knows, by length
        ({"tracking_number": "1" * 30}, "", "USPS", "https://tools.usps.com/go/TrackConfirmAction?qtc_tLabels1=" + "1" * 30),
        (
            {"tracking_number": "1" * 27},
            "",
            "DHL",
            "https://www.logistics.dhl/us-en/home/tracking/tracking-parcel.html?submit=1&tracking-id=" + "1" * 27,
        ),
        # Nothing to go on, falls back to the domain and a web search
        ({"tracking_number": "ORDER-1"}, "shop.example", "shop.example", "https://www.google.com/search?q=ORDER-1"),
        ({"tracking_number": "ORDER-1"}, "", "Unknown", "https://www.google.com/search?q=ORDER-1"),
        # A USPS link missing its "=" gets the number filled in
        (
            {"tracking_number": "9400111899223344556677", "link": "https://tools.usps.com/go/TrackConfirmAction?qtc_tLabels1"},
            "",
            "USPS",
            "https://tools.usps.com/go/TrackConfirmAction?qtc_tLabels1=9400111899223344556677",
        ),
    ],
)
def test_find_carrier(group: dict[str, str], email_domain: str, carrier: str, link: str) -> None:
    """Carrier and link come from the parser, the link, the domain or the number."""
    pkg = parsers_list.find_carrier(group, email_domain)
    assert pkg["carrier"] == carrier
    assert pkg["link"] == link
