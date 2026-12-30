"""Recurrence: the examples of RFC 5545 section 3.8.5.3, the dates that do not exist, zones, text and refusals."""

from __future__ import annotations

import dataclasses
import datetime
import itertools
from zoneinfo import ZoneInfo

import pytest

from tkraft.recurrence import Rule

D = datetime.date
NEW_YORK = ZoneInfo("America/New_York")
BERLIN = ZoneInfo("Europe/Berlin")


def nine(year: int, month: int, day: int) -> datetime.datetime:
    return datetime.datetime(year, month, day, 9, tzinfo=NEW_YORK)


def days(rule: str, start: str, many: int = 200, exdate: tuple[str, ...] = ()) -> list[str]:
    """The first dates of a rule, as yymmdd text, from a 09:00 New York start."""
    begin = nine(*_parts(start))
    made = Rule.parse(rule, [nine(*_parts(one)) for one in exdate])
    found = list(itertools.islice(made.occurrences(begin), many))
    assert all((one.hour, one.minute) == (9, 0) for one in found)
    return [f"{one:%y%m%d}" for one in found]


def _parts(text: str) -> tuple[int, int, int]:
    return int(text[:4]), int(text[4:6]), int(text[6:])


def listed(text: str) -> list[str]:
    """"9709 02 09; 9710 07" -> dates as yymmdd."""
    return [month + day for month, *rest in (part.split() for part in text.split(";")) for day in rest]


FIRST_FRIDAYS = listed("9709 05; 9710 03; 9711 07; 9712 05; 9801 02; 9802 06; 9803 06; 9804 03; 9805 01; 9806 05")
EVERY_OTHER = listed("9709 02 16 30; 9710 14 28; 9711 11 25; 9712 09 23; 9801 06 20; 9802 03")


@pytest.mark.parametrize(("rule", "start", "expected"), [
    ("FREQ=DAILY;COUNT=10", "19970902", listed("9709 02 03 04 05 06 07 08 09 10 11")),
    ("FREQ=DAILY;INTERVAL=10;COUNT=5", "19970902", listed("9709 02 12 22; 9710 02 12")),
    ("FREQ=WEEKLY;COUNT=10", "19970902", listed("9709 02 09 16 23 30; 9710 07 14 21 28; 9711 04")),
    ("FREQ=WEEKLY;COUNT=10;WKST=SU;BYDAY=TU,TH", "19970902", listed("9709 02 04 09 11 16 18 23 25 30; 9710 02")),
    ("FREQ=WEEKLY;UNTIL=19971007T000000Z;WKST=SU;BYDAY=TU,TH", "19970902", listed("9709 02 04 09 11 16 18 23 25 30; 9710 02")),
    ("FREQ=WEEKLY;INTERVAL=2;UNTIL=19971224T000000Z;WKST=SU;BYDAY=MO,WE,FR", "19970901",
     listed("9709 01 03 05 15 17 19 29; 9710 01 03 13 15 17 27 29 31; 9711 10 12 14 24 26 28; 9712 08 10 12 22")),
    ("FREQ=WEEKLY;INTERVAL=2;COUNT=8;WKST=SU;BYDAY=TU,TH", "19970902", listed("9709 02 04 16 18 30; 9710 02 14 16")),
    ("FREQ=MONTHLY;COUNT=10;BYDAY=1FR", "19970905", FIRST_FRIDAYS),
    ("FREQ=MONTHLY;UNTIL=19971224T000000Z;BYDAY=1FR", "19970905", FIRST_FRIDAYS[:4]),
    ("FREQ=MONTHLY;INTERVAL=2;COUNT=10;BYDAY=1SU,-1SU", "19970907", listed("9709 07 28; 9711 02 30; 9801 04 25; 9803 01 29; 9805 03 31")),
    ("FREQ=MONTHLY;COUNT=6;BYDAY=-2MO", "19970922", listed("9709 22; 9710 20; 9711 17; 9712 22; 9801 19; 9802 16")),
    ("FREQ=MONTHLY;COUNT=10;BYMONTHDAY=2,15", "19970902", listed("9709 02 15; 9710 02 15; 9711 02 15; 9712 02 15; 9801 02 15")),
    ("FREQ=MONTHLY;COUNT=10;BYMONTHDAY=1,-1", "19970930", listed("9709 30; 9710 01 31; 9711 01 30; 9712 01 31; 9801 01 31; 9802 01")),
    ("FREQ=MONTHLY;INTERVAL=18;COUNT=10;BYMONTHDAY=10,11,12,13,14,15", "19970910", listed("9709 10 11 12 13 14 15; 9903 10 11 12 13")),
    ("FREQ=YEARLY;COUNT=10;BYMONTH=6,7", "19970610", listed("9706 10; 9707 10; 9806 10; 9807 10; 9906 10; 9907 10; 0006 10; 0007 10; 0106 10; 0107 10")),
    ("FREQ=YEARLY;INTERVAL=2;COUNT=10;BYMONTH=1,2,3", "19970310", listed("9703 10; 9901 10; 9902 10; 9903 10; 0101 10; 0102 10; 0103 10; 0301 10; 0302 10; 0303 10")),
    ("FREQ=MONTHLY;COUNT=10;BYDAY=SA;BYMONTHDAY=7,8,9,10,11,12,13", "19970913",
     listed("9709 13; 9710 11; 9711 08; 9712 13; 9801 10; 9802 07; 9803 07; 9804 11; 9805 09; 9806 13")),
    ("FREQ=WEEKLY;INTERVAL=2;COUNT=4;BYDAY=TU,SU;WKST=MO", "19970805", listed("9708 05 10 19 24")),
    ("FREQ=WEEKLY;INTERVAL=2;COUNT=4;BYDAY=TU,SU;WKST=SU", "19970805", listed("9708 05 17 19 31")),
    ("FREQ=MONTHLY;BYMONTHDAY=15,30;COUNT=5", "20070115", listed("0701 15 30; 0702 15; 0703 15 30")),
])
def test_the_examples_of_the_rfc_with_an_end(rule: str, start: str, expected: list[str]) -> None:
    assert days(rule, start) == expected


@pytest.mark.parametrize(("rule", "start", "expected", "exdate"), [
    ("FREQ=DAILY;INTERVAL=2", "19970902", listed("9709 02 04 06 08 10 12"), ()),
    ("FREQ=WEEKLY;INTERVAL=2;WKST=SU", "19970902", EVERY_OTHER, ()),
    ("FREQ=MONTHLY;BYMONTHDAY=-3", "19970928", listed("9709 28; 9710 29; 9711 28; 9712 29; 9801 29; 9802 26"), ()),
    ("FREQ=MONTHLY;INTERVAL=2;BYDAY=TU", "19970902", listed("9709 02 09 16 23 30; 9711 04 11 18 25; 9801 06 13 20 27; 9803 03 10 17 24 31"), ()),
    ("FREQ=YEARLY;BYDAY=20MO", "19970519", listed("9705 19; 9805 18; 9905 17"), ()),
    ("FREQ=YEARLY;BYMONTH=3;BYDAY=TH", "19970313", listed("9703 13 20 27; 9803 05 12 19 26; 9903 04 11 18 25"), ()),
    ("FREQ=YEARLY;BYDAY=TH;BYMONTH=6,7,8", "19970605", listed("9706 05 12 19 26; 9707 03 10 17 24 31; 9708 07 14 21 28; 9806 04"), ()),
    ("FREQ=MONTHLY;BYDAY=FR;BYMONTHDAY=13", "19970902", listed("9802 13; 9803 13; 9811 13; 9908 13; 0010 13"), ("19970902",)),
    ("FREQ=YEARLY;INTERVAL=4;BYMONTH=11;BYDAY=TU;BYMONTHDAY=2,3,4,5,6,7,8", "19961105", listed("9611 05; 0011 07; 0411 02"), ()),
])
def test_the_examples_of_the_rfc_without_an_end(rule: str, start: str, expected: list[str], exdate: tuple[str, ...]) -> None:
    assert days(rule, start, len(expected), exdate) == expected


def test_the_long_examples_of_the_rfc() -> None:
    until = days("FREQ=DAILY;UNTIL=19971224T000000Z", "19970902")
    assert (len(until), until[0], until[-1]) == (113, "970902", "971223")
    weekly = days("FREQ=WEEKLY;UNTIL=19971224T000000Z", "19970902")
    assert (len(weekly), weekly[-1]) == (17, "971223")
    yearly = days("FREQ=YEARLY;UNTIL=20000131T140000Z;BYMONTH=1;BYDAY=SU,MO,TU,WE,TH,FR,SA", "19980101")
    daily = days("FREQ=DAILY;UNTIL=20000131T140000Z;BYMONTH=1", "19980101")
    assert yearly == daily and len(daily) == 93 and daily[30:32] == ["980131", "990101"] and daily[-1] == "000131"


@pytest.mark.parametrize(("text", "part"), [
    ("FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1", "BYSETPOS"), ("FREQ=YEARLY;BYYEARDAY=1,100", "BYYEARDAY"), ("FREQ=YEARLY;BYWEEKNO=20;BYDAY=MO", "BYWEEKNO"),
    ("FREQ=DAILY;BYHOUR=9", "BYHOUR"), ("FREQ=HOURLY;INTERVAL=3", "FREQ=HOURLY"), ("FREQ=MINUTELY", "MINUTELY"), ("FREQ=DAILY;X-OWN=1", "X-OWN"),
    ("INTERVAL=2", "FREQ"), ("FREQ=DAILY;COUNT=1;UNTIL=19990101", "not both"), ("FREQ=DAILY;COUNT=0", "count"), ("FREQ=DAILY;COUNT=-1", "count"),
    ("FREQ=DAILY;COUNT=1000000", "count"), ("FREQ=DAILY;INTERVAL=0", "interval"), ("FREQ=DAILY;FREQ=WEEKLY", "twice"), ("FREQ=DAILY;;COUNT=2", "NAME=value"),
    ("FREQ=DAILY;COUNT=two", "numbers"), ("FREQ=DAILY;UNTIL=19971301", "UNTIL"), ("FREQ=DAILY;UNTIL=1997-12-01", "UNTIL"), ("FREQ=WEEKLY;BYDAY=1MO", "nth"),
    ("FREQ=WEEKLY;BYMONTHDAY=1", "WEEKLY"), ("FREQ=MONTHLY;BYDAY=6MO", "five"), ("FREQ=MONTHLY;BYDAY=0MO", "by_day"), ("FREQ=MONTHLY;BYDAY=XX", "by_day"),
    ("FREQ=MONTHLY;BYMONTHDAY=0", "0"), ("FREQ=MONTHLY;BYMONTHDAY=32", "by_month_day"), ("FREQ=YEARLY;BYMONTH=13", "by_month"), ("", "NAME=value"),
    ("FREQ=DAILY;WKST=XX", "WKST"), ("FREQ=DAILY;BYMONTH=" + "1," * 2000, "at most"),
])
def test_what_is_not_supported_or_wrong_is_refused(text: str, part: str) -> None:
    with pytest.raises(ValueError, match=part):
        Rule.parse(text)


def test_bad_values_are_refused() -> None:
    for bad in (lambda: Rule(None), lambda: Rule("DAILY", interval=True), lambda: Rule("DAILY", until="2026"), lambda: Rule("WEEKLY", by_day=(7,)),
                lambda: Rule("DAILY", exceptions=("x",)), lambda: Rule.parse(None), lambda: Rule("DAILY").occurrences("2026-01-01")):
        with pytest.raises(ValueError):
            bad()
    start = datetime.datetime(2026, 1, 1, 9)
    with pytest.raises(ValueError, match="timezone"):
        Rule("DAILY", until=nine(2026, 1, 5)).check(start)
    with pytest.raises(ValueError, match="date"):
        Rule("DAILY", until=start).check(start.date())
    with pytest.raises(ValueError, match="timezone"):
        Rule("DAILY").occurrences(start, after=nine(2026, 1, 1))


def test_the_text_is_read_back() -> None:
    for text in ("FREQ=DAILY", "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,FR;WKST=SU", "FREQ=MONTHLY;COUNT=3;BYDAY=-1FR", "FREQ=MONTHLY;BYMONTHDAY=-1,15",
                 "FREQ=YEARLY;UNTIL=20301231T230000Z;BYMONTH=2;BYMONTHDAY=29", "FREQ=DAILY;UNTIL=20300101", "FREQ=DAILY;UNTIL=20300101T120000"):
        assert Rule.parse(text).text == text
        assert Rule.parse("rrule:" + text.lower()) == Rule.parse(text)
    berlin = Rule("DAILY", until=datetime.datetime(2026, 7, 1, 2, 0, tzinfo=BERLIN))
    assert berlin.text == "FREQ=DAILY;UNTIL=20260701T000000Z"


def test_dates_that_do_not_exist_are_passed_over_and_do_not_count() -> None:
    assert list(Rule("MONTHLY", count=4).occurrences(D(2026, 1, 31))) == [D(2026, 1, 31), D(2026, 3, 31), D(2026, 5, 31), D(2026, 7, 31)]
    assert list(Rule("YEARLY", count=3).occurrences(D(2024, 2, 29))) == [D(2024, 2, 29), D(2028, 2, 29), D(2032, 2, 29)]
    assert list(Rule("YEARLY", count=3).occurrences(D(2096, 2, 29))) == [D(2096, 2, 29), D(2104, 2, 29), D(2108, 2, 29)]
    # a rule that can never match ends, and so does one at the end of the calendar
    assert list(Rule("YEARLY", by_month=(2,), by_month_day=(30,)).occurrences(D(2026, 1, 1))) == [D(2026, 1, 1)]
    assert list(Rule("DAILY", by_month=(2,), by_month_day=(30,)).occurrences(D(2026, 1, 1))) == [D(2026, 1, 1)]
    assert len(list(Rule("DAILY").occurrences(D(9999, 12, 25)))) == 7
    assert len(list(Rule("WEEKLY").occurrences(D(9999, 12, 25)))) == 1
    assert list(Rule("YEARLY", interval=100_000).occurrences(D(2026, 1, 1))) == [D(2026, 1, 1)]


def test_a_start_outside_the_rule_is_the_first_occurrence() -> None:
    assert list(Rule("WEEKLY", by_day="FR", count=3).occurrences(D(2026, 3, 2))) == [D(2026, 3, 2), D(2026, 3, 6), D(2026, 3, 13)]


def test_a_range_is_found_without_the_years_before_it() -> None:
    rule, start = Rule("DAILY"), D(1, 1, 1)
    walked: list[int] = []

    class Counting(Rule):
        def _dates(self, first: datetime.date, ahead: int) -> list[datetime.date]:
            walked.append(ahead)
            return super()._dates(first, ahead)

    found = list(Counting("DAILY").occurrences(start, after=D(9000, 1, 1), before=D(9000, 1, 4)))
    assert found == [D(9000, 1, 1), D(9000, 1, 2), D(9000, 1, 3)] and len(walked) < 10
    for freq in ("WEEKLY", "MONTHLY", "YEARLY"):
        stepped = Rule(freq, interval=3)
        whole = [one for one in stepped.occurrences(D(2000, 1, 5), before=D(2060, 1, 1)) if one >= D(2041, 3, 7)]
        assert list(stepped.occurrences(D(2000, 1, 5), after=D(2041, 3, 7), before=D(2060, 1, 1))) == whole and whole
    assert next(rule.occurrences(D(2026, 1, 1), after=D(2030, 5, 5))) == D(2030, 5, 5)  # endless, worked out one at a time


@pytest.mark.parametrize("zone", [BERLIN, NEW_YORK, ZoneInfo("Australia/Lord_Howe")])
def test_nine_stays_nine_through_a_change_of_the_clocks(zone: ZoneInfo) -> None:
    start = datetime.datetime(2026, 1, 5, 9, tzinfo=zone)
    found = list(Rule("WEEKLY", count=52).occurrences(start))
    assert {(one.hour, one.weekday()) for one in found} == {(9, 0)}
    assert len({one.utcoffset() for one in found}) == 2  # the offset did change on the way


def test_a_time_the_clocks_skip_or_repeat() -> None:
    spring = list(Rule("DAILY", count=3).occurrences(datetime.datetime(2026, 3, 28, 2, 30, tzinfo=BERLIN)))
    assert [(one.day, one.hour, one.minute) for one in spring] == [(28, 2, 30), (29, 3, 30), (30, 2, 30)]
    autumn = list(Rule("DAILY", count=2).occurrences(datetime.datetime(2026, 10, 24, 2, 30, tzinfo=BERLIN)))
    assert autumn[1].utcoffset() == datetime.timedelta(hours=2)  # the first of the two


def test_exceptions_count_and_until() -> None:
    start = datetime.datetime(2026, 3, 2, 9, tzinfo=BERLIN)
    rule = Rule("DAILY", count=5, exceptions=(D(2026, 3, 3), datetime.datetime(2026, 3, 5, 8, tzinfo=datetime.UTC)))
    assert [one.day for one in rule.occurrences(start)] == [2, 4, 6]  # five are counted, two left out; 08:00 UTC is 09:00 here
    assert [one.day for one in rule.excluding(start).occurrences(start)] == [4, 6]
    assert [one.day for one in Rule("DAILY", until=D(2026, 3, 4)).occurrences(start)] == [2, 3, 4]
    assert [one.day for one in Rule("DAILY", until=datetime.datetime(2026, 3, 4, 7, 59, tzinfo=datetime.UTC)).occurrences(start)] == [2, 3]
    assert rule.includes(start, start) and not rule.includes(start, datetime.datetime(2026, 3, 3, 9, tzinfo=BERLIN))
    assert rule.number_before(start, datetime.datetime(2026, 3, 5, 9, tzinfo=BERLIN)) == 3
    cut = rule.ending_before(datetime.datetime(2026, 3, 6, 9, tzinfo=BERLIN))
    assert cut.count is None and [one.day for one in cut.occurrences(start)] == [2, 4]
    assert list(Rule("DAILY").ending_before(D(2026, 3, 4)).occurrences(D(2026, 3, 2))) == [D(2026, 3, 2), D(2026, 3, 3)]
    assert dataclasses.replace(rule, exceptions=()) != rule and hash(rule)


def test_the_nth_weekday_with_a_day_of_the_month_but_no_month_is_that_of_the_year() -> None:
    # the first Wednesday of the year that is also the second day of its month
    rule = Rule("YEARLY", by_day="1WE", by_month_day=(2,), count=3)
    assert list(rule.occurrences(D(2013, 1, 2))) == [D(2013, 1, 2), D(2019, 1, 2), D(2030, 1, 2)]


def test_a_rule_without_dates_is_not_tried_past_the_end_of_the_range(monkeypatch):
    tried = []
    dates = Rule._dates
    monkeypatch.setattr(Rule, "_dates", lambda self, *args: (tried.append(None), dates(self, *args))[1])
    rule = Rule("DAILY", by_month=(2,), by_month_day=(30,))
    assert list(rule.occurrences(datetime.date(2026, 3, 3), before=datetime.date(2026, 4, 1))) == [datetime.date(2026, 3, 3)]
    assert len(tried) < 40
