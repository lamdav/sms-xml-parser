import base64
import itertools
import xml.etree.ElementTree as ET

from parse_sms import (
    _build_labels,
    _extract_addrs,
    _extract_attachments,
    _extract_text,
    _parse_records,
    _timestamp,
)


def make_mms(
    *,
    date: str = "1000000000000",
    msg_box: str = "1",
    contact_name: str = "Alice",
    address: str = "+15550001111",
    parts: list[tuple[str, str]] = (),  # (ct, text)
    image_parts: list[tuple[str, str]] = (),  # (ct, base64 data)
    addrs: list[tuple[str, int]] = (),  # (address, type)
) -> ET.Element:
    el = ET.Element(
        "mms",
        attrib={
            "date": date,
            "msg_box": msg_box,
            "contact_name": contact_name,
            "address": address,
        },
    )
    parts_el = ET.SubElement(el, "parts")
    for ct, text in parts:
        ET.SubElement(parts_el, "part", attrib={"ct": ct, "text": text})
    for ct, data in image_parts:
        ET.SubElement(parts_el, "part", attrib={"ct": ct, "data": data})

    addrs_el = ET.SubElement(el, "addrs")
    for addr, kind in addrs:
        ET.SubElement(addrs_el, "addr", attrib={"address": addr, "type": str(kind)})

    return el


def make_root(*mms_elements: ET.Element) -> ET.Element:
    root = ET.Element("smses")
    for el in mms_elements:
        root.append(el)
    return root


# --- _timestamp ---


def test_timestamp_converts_ms_to_iso():
    assert _timestamp("0") == "1970-01-01T00:00:00+00:00"


def test_timestamp_known_value():
    assert _timestamp("1772046129000") == "2026-02-25T19:02:09+00:00"


# --- _extract_text ---


def test_extract_text_plain():
    mms = make_mms(parts=[("text/plain", "Hello world")])
    assert _extract_text(mms) == "Hello world"


def test_extract_text_multiple_parts_joined():
    mms = make_mms(parts=[("text/plain", "First"), ("text/plain", "Second")])
    assert _extract_text(mms) == "First\nSecond"


def test_extract_text_skips_non_plain():
    mms = make_mms(parts=[("application/smil", "<smil/>"), ("text/plain", "Real text")])
    assert _extract_text(mms) == "Real text"


def test_extract_text_skips_null_sentinel():
    mms = make_mms(parts=[("text/plain", "null")])
    assert _extract_text(mms) == "(attachment)"


def test_extract_text_no_parts_returns_attachment():
    mms = make_mms()
    assert _extract_text(mms) == "(attachment)"


def test_extract_text_only_smil_returns_attachment():
    mms = make_mms(parts=[("application/smil", "<smil/>")])
    assert _extract_text(mms) == "(attachment)"


# --- _extract_addrs ---


def test_extract_addrs_identifies_sender_and_receiver():
    mms = make_mms(addrs=[("+15550001111", 137), ("+15550009999", 151)])
    sender, receivers = _extract_addrs(mms)
    assert sender == "+15550001111"
    assert receivers == ["+15550009999"]


def test_extract_addrs_deduplicates_receivers():
    mms = make_mms(addrs=[("+15550001111", 137), ("+17070000000", 151), ("+17070000000", 151)])
    _, receivers = _extract_addrs(mms)
    assert receivers == ["+17070000000"]


def test_extract_addrs_no_addrs():
    mms = make_mms()
    sender, receivers = _extract_addrs(mms)
    assert sender is None
    assert receivers == []


# --- _build_labels ---


def test_build_labels_me_only():
    assert _build_labels("+15550001234", []) == {"+15550001234": "me"}


def test_build_labels_them():
    labels = _build_labels(None, ["+15550005678=Alice", "+15550009999=Bob"])
    assert labels == {"+15550005678": "Alice", "+15550009999": "Bob"}


def test_build_labels_me_and_them():
    labels = _build_labels("+15550001234", ["+15550005678=Alice"])
    assert labels == {"+15550001234": "me", "+15550005678": "Alice"}


def test_build_labels_empty():
    assert _build_labels(None, []) == {}


# --- _parse_records ---


def test_parse_records_direction_received():
    root = make_root(make_mms(msg_box="1"))
    assert _parse_records(root, {})[0]["direction"] == "received"


def test_parse_records_direction_sent():
    root = make_root(make_mms(msg_box="2"))
    assert _parse_records(root, {})[0]["direction"] == "sent"


def test_parse_records_applies_labels():
    mms = make_mms(
        msg_box="2",
        addrs=[("+15550009999", 137), ("+15550005678", 151)],
    )
    labels = {"+15550009999": "me", "+15550005678": "Alice"}
    records = _parse_records(make_root(mms), labels)
    assert records[0]["sender"] == "me"
    assert records[0]["receivers"] == ["Alice"]


def test_parse_records_unlabeled_numbers_unchanged():
    mms = make_mms(addrs=[("+15550001111", 137), ("+15550002222", 151)])
    records = _parse_records(make_root(mms), {})
    assert records[0]["sender"] == "+15550001111"
    assert records[0]["receivers"] == ["+15550002222"]


def test_parse_records_sorted_ascending():
    early = make_mms(date="1000000000000")
    late = make_mms(date="2000000000000")
    records = _parse_records(make_root(late, early), {})
    assert records[0]["date"] < records[1]["date"]


def test_parse_records_contact_name():
    root = make_root(make_mms(contact_name="Alice"))
    assert _parse_records(root, {})[0]["contact"] == "Alice"


# --- _extract_attachments ---


def test_extract_attachments_writes_image(tmp_path):
    raw = b"fake-jpeg-bytes"
    encoded = base64.b64encode(raw).decode()
    mms = make_mms(image_parts=[("image/jpeg", encoded)])
    out_dir = tmp_path / "out_attachments"

    paths = _extract_attachments(mms, "2026-02-27T16:23:03+00:00", out_dir, itertools.count())

    assert len(paths) == 1
    saved = tmp_path / paths[0]
    assert saved.read_bytes() == raw
    assert saved.suffix == ".jpg"


def test_extract_attachments_multiple_images_distinct_names(tmp_path):
    encoded1 = base64.b64encode(b"one").decode()
    encoded2 = base64.b64encode(b"two").decode()
    mms = make_mms(image_parts=[("image/jpeg", encoded1), ("image/heic", encoded2)])
    out_dir = tmp_path / "attach"

    paths = _extract_attachments(mms, "2026-02-27T16:23:03+00:00", out_dir, itertools.count())

    assert len(paths) == 2
    assert paths[0] != paths[1]
    assert paths[0].endswith(".jpg")
    assert paths[1].endswith(".heic")


def test_extract_attachments_skips_null_data(tmp_path):
    mms = make_mms(image_parts=[("image/jpeg", "null")])
    out_dir = tmp_path / "attach"

    paths = _extract_attachments(mms, "2026-02-27T16:23:03+00:00", out_dir, itertools.count())

    assert paths == []
    assert not out_dir.exists()


def test_extract_attachments_skips_missing_data(tmp_path):
    mms = make_mms()
    parts_el = mms.find("parts")
    ET.SubElement(parts_el, "part", attrib={"ct": "image/jpeg"})
    out_dir = tmp_path / "attach"

    paths = _extract_attachments(mms, "2026-02-27T16:23:03+00:00", out_dir, itertools.count())

    assert paths == []
    assert not out_dir.exists()


def test_extract_attachments_skips_invalid_base64(tmp_path):
    mms = make_mms(image_parts=[("image/jpeg", "not-valid-base64!!!")])
    out_dir = tmp_path / "attach"

    paths = _extract_attachments(mms, "2026-02-27T16:23:03+00:00", out_dir, itertools.count())

    assert paths == []
    assert not out_dir.exists()


def test_extract_attachments_skips_non_image_parts(tmp_path):
    mms = make_mms(parts=[("text/plain", "Hello")])
    out_dir_marker = tmp_path / "should-not-be-created"
    paths = _extract_attachments(
        mms, "2026-02-27T16:23:03+00:00", out_dir_marker, itertools.count()
    )

    assert paths == []
    assert not out_dir_marker.exists()


# --- _parse_records attachments ---


def test_parse_records_no_attachments_dir_returns_empty_list():
    encoded = base64.b64encode(b"x").decode()
    mms = make_mms(image_parts=[("image/jpeg", encoded)])

    records = _parse_records(make_root(mms), {})

    assert records[0]["attachments"] == []


def test_parse_records_with_attachments_dir_populates_attachments(tmp_path):
    encoded = base64.b64encode(b"img-bytes").decode()
    mms = make_mms(image_parts=[("image/jpeg", encoded)])
    out_dir = tmp_path / "attachments"

    records = _parse_records(make_root(mms), {}, out_dir)

    assert len(records[0]["attachments"]) == 1
    assert (tmp_path / records[0]["attachments"][0]).read_bytes() == b"img-bytes"


def test_parse_records_no_images_does_not_create_dir(tmp_path):
    mms = make_mms(parts=[("text/plain", "hello")])
    out_dir = tmp_path / "attachments"

    _parse_records(make_root(mms), {}, out_dir)

    assert not out_dir.exists()
